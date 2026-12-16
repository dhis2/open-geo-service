import { Button, CircularLoader, IconWarning16, NoticeBox, Tag } from '@dhis2/ui'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError, type Schemas } from '../../api/client'
import { jobIdFrom } from '../../api/jobs'
import { useDataSources } from '../../api/queries'
import { hasEnded, useOpenEOJob, useOpenEOJobError } from '../../api/openeoJobs'
import { instanceUrl } from '../../app/config'
import { Actions } from '../../components/Actions'
import { Facts } from '../../components/Page'
import { periodRange } from '../../format'
import { datasetPath } from '../datasets/dataset'
import { ingestedFrom, type DataSource, type Recipe, type RecipeParameter } from './dataSource'
import styles from './DataSourcePage.module.css'

type Datasets = Schemas['DatasetRecord'][] | undefined

const sourcePath = (id: string) => `/data-sources/${encodeURIComponent(id)}`
const workflowPath = (id: string) => `/workflows/${encodeURIComponent(id)}`

/**
 * A derived data source's recipe: the workflow and the values it is run with, and the button that
 * runs it over its whole range with `POST /ingestions`, once every data source it reads is published.
 */
export function RecipeSection({
    source,
    recipe,
    datasets,
}: {
    source: DataSource
    recipe: Recipe
    datasets: Datasets
}) {
    // Inputs by name, which the recipe holds by id; an id stands in until the list loads.
    const sources = useDataSources()
    const names = new Map(((sources.data ?? []) as unknown as DataSource[]).map((s) => [s.id, s.name ?? ''] as const))
    if (recipe.workflow === null) {
        return (
            <NoticeBox title="Saved by an openEO job">
                It was saved by an openEO job, so it does not have a recipe and cannot be recreated here.
            </NoticeBox>
        )
    }
    const workflow = <Link to={workflowPath(recipe.workflow)}>{recipe.workflow}</Link>
    if (!recipe.registered) {
        return (
            <NoticeBox warning title="Workflow not available">
                This dataset is derived by the <strong>{recipe.workflow}</strong> workflow, which this instance does not
                have, so it cannot be created here.
            </NoticeBox>
        )
    }
    if (!recipe.parameters || !recipe.missing) {
        return (
            <NoticeBox warning title="No recipe">
                Its template holds no recipe, so it cannot be created here. Run the {workflow} workflow directly through
                the API or the <a href={instanceUrl('/openeo/')}>openEO editor</a> instead.
            </NoticeBox>
        )
    }
    const created = ingestedFrom(datasets, source.id)
    const { absent, drafts } = recipe.missing
    // A workflow to fix is a fault; inputs to create or publish are the normal way there.
    const blocked: Blocked | null = recipe.problem
        ? { text: 'Its workflow must be fixed first.', fault: true }
        : absent.length > 0 || drafts.length > 0
          ? { text: 'Create and publish the inputs above first.', fault: false }
          : null
    const name = (id: string) => names.get(id) || id
    const reads = recipe.reads ?? []
    const isInput = (parameter: RecipeParameter) =>
        typeof parameter.value === 'string' && reads.includes(parameter.value)
    // The datasets it reads, each under the parameter that names it; one the workflow loads by
    // itself, named by no parameter, is listed under its own id.
    const named = new Set(recipe.parameters.filter(isInput).map((p) => p.value as string))
    const inputs: [string, string][] = [
        ...recipe.parameters.filter(isInput).map((p): [string, string] => [p.name, p.value as string]),
        ...reads.filter((id) => !named.has(id)).map((id): [string, string] => [id, id]),
    ]
    const settings = recipe.parameters.filter((p) => !isInput(p))
    return (
        <>
            {recipe.problem && (
                <NoticeBox warning title="Workflow cannot run" className={styles.notice}>
                    The {workflow} workflow cannot run this recipe as it stands: {recipe.problem}.
                </NoticeBox>
            )}
            <p className={styles.note}>
                Computed by the {workflow} workflow.{' '}
                {recipe.input ? `Recomputed each time ${name(recipe.input)} updates.` : 'Fixed range.'}
            </p>
            <div className={styles.recipe}>
                {inputs.length > 0 && (
                    <>
                        <h3 className={styles.subhead}>Inputs</h3>
                        <Facts
                            rows={inputs.map(([label, id]) => [
                                label,
                                <InputDataset
                                    key={label}
                                    id={id}
                                    name={name(id)}
                                    state={absent.includes(id) ? 'absent' : drafts.includes(id) ? 'draft' : 'published'}
                                />,
                            ])}
                        />
                    </>
                )}
                {settings.length > 0 && (
                    <>
                        <h3 className={styles.subhead}>Settings</h3>
                        <Facts
                            rows={settings.map((parameter) => [
                                parameter.name,
                                <ParameterValue
                                    key={parameter.name}
                                    parameter={parameter}
                                    input={recipe.input ? name(recipe.input) : ''}
                                    coverage={inputCoverage(datasets, recipe.input)}
                                />,
                            ])}
                        />
                    </>
                )}
            </div>
            <Actions action="create datasets here">
                <DeriveForm sourceId={source.id} created={Boolean(created)} blocked={blocked} />
            </Actions>
        </>
    )
}

/** The published range of the input whose updates rerun the recipe, if it has one. */
function inputCoverage(datasets: Datasets, input: string | null | undefined): string | null {
    const published = input ? ingestedFrom(datasets, input) : undefined
    return published?.publication.status === 'published' ? periodRange(published.extent) : null
}

/** A setting the recipe runs with: a fixed value, the workflow's default, or the input's whole range. */
function ParameterValue({
    parameter,
    input,
    coverage,
}: {
    parameter: RecipeParameter
    input: string
    coverage: string | null
}): ReactNode {
    if (parameter.source === 'input') {
        return `All of ${input}${coverage ? `, ${coverage}` : ''}`
    }
    const value = parameter.value
    const shown =
        Array.isArray(value) && value.length === 2 && value.every((end) => typeof end === 'string')
            ? `${value[0]} – ${value[1]}`
            : typeof value === 'string'
              ? value
              : JSON.stringify(value)
    return parameter.source === 'default' ? <>{shown} (default)</> : shown
}

/**
 * A dataset the recipe reads: its name, linked to its data source page, where it is created or
 * published and which links to the dataset, and its state, tagged as the Datasets page tags it.
 */
function InputDataset({ id, name, state }: { id: string; name: string; state: 'absent' | 'draft' | 'published' }) {
    return (
        <span className={styles.input}>
            <Link to={sourcePath(id)} title={id}>
                {name}
            </Link>
            {state === 'published' ? (
                <Tag positive>published</Tag>
            ) : state === 'draft' ? (
                <Tag neutral>unpublished</Tag>
            ) : (
                <Tag>not created</Tag>
            )}
        </span>
    )
}

/** Why the recipe cannot run now, and whether that is a fault to fix. */
type Blocked = { text: string; fault: boolean }

/** Runs the recipe as an openEO job and follows it until it ends. ``blocked`` disables the button. */
function DeriveForm({ sourceId, created, blocked }: { sourceId: string; created: boolean; blocked: Blocked | null }) {
    const queryClient = useQueryClient()
    const [jobId, setJobId] = useState<string | null>(null)
    const job = useOpenEOJob(jobId)
    const run = useMutation({
        mutationFn: async () => {
            const { response, error } = await api.POST('/ingestions', {
                headers: { Prefer: 'respond-async' },
                // The whole range, replaced and published: anything else is refused for a derived data source.
                body: { dataset_id: sourceId, publish: true, overwrite: false },
            })
            if (response.status !== 202) {
                throw new ApiError(response.status, error)
            }
            return jobIdFrom(response)
        },
        onSuccess: setJobId,
    })
    const running = run.isPending || (jobId !== null && !job.isError && !hasEnded(job.data))

    return (
        <form
            onSubmit={(event) => {
                event.preventDefault()
                run.mutate()
            }}
        >
            <div className={styles.formActions}>
                <Button primary type="submit" disabled={blocked !== null || running}>
                    {created ? 'Rerun' : 'Create dataset'}
                </Button>
                {blocked?.fault ? (
                    <span className={`${styles.note} ${styles.waiting}`}>
                        <IconWarning16 /> {blocked.text}
                    </span>
                ) : blocked ? (
                    <span className={styles.note}>{blocked.text}</span>
                ) : (
                    <span className={styles.note}>
                        Replaces the dataset and publishes it. May take several minutes.
                    </span>
                )}
            </div>
            {run.isError && (
                <NoticeBox error title="The dataset could not be computed">
                    {run.error.message}
                </NoticeBox>
            )}
            {jobId && (
                <div className={styles.progress}>
                    <RunProgress
                        key={jobId}
                        jobId={jobId}
                        onEnded={() => {
                            void queryClient.invalidateQueries({ queryKey: ['datasets'] })
                            void queryClient.invalidateQueries({ queryKey: ['data-source', sourceId] })
                        }}
                    />
                    {job.data?.status === 'finished' && (
                        <p>
                            <Link to={datasetPath(sourceId)}>View the dataset</Link>
                        </p>
                    )}
                </div>
            )}
        </form>
    )
}

const WAITING: Partial<Record<Schemas['OpenEOJobStatus'], string>> = {
    created: 'Waiting for an earlier run of this dataset to finish',
    queued: 'Queued',
    running: 'Computing',
}

function RunProgress({ jobId, onEnded }: { jobId: string; onEnded: () => void }) {
    const { data: job, error } = useOpenEOJob(jobId)
    const ended = hasEnded(job)
    const reason = useOpenEOJobError(jobId, job?.status === 'error')
    useEffect(() => {
        if (ended) {
            onEnded()
        }
        // Only the change to ended matters, not each poll.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [ended])
    if (error) {
        return (
            <NoticeBox error title="The job could not be followed">
                {error.message}
            </NoticeBox>
        )
    }
    if (job?.status === 'finished') {
        return (
            <NoticeBox valid title="Done">
                The dataset was computed and published.
            </NoticeBox>
        )
    }
    if (job?.status === 'error') {
        return (
            <NoticeBox error title="Failed">
                {reason.data ?? 'The computation failed.'}
            </NoticeBox>
        )
    }
    if (job?.status === 'canceled') {
        return (
            <NoticeBox warning title="Cancelled">
                The job was cancelled.
            </NoticeBox>
        )
    }
    return (
        <div>
            <CircularLoader small />
            <p>{(job && WAITING[job.status]) ?? 'Starting'}…</p>
        </div>
    )
}
