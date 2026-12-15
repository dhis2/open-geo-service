import { Button, CircularLoader, IconWarning16, NoticeBox } from '@dhis2/ui'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError, type Schemas } from '../../api/client'
import { jobIdFrom } from '../../api/jobs'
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
    if (recipe.workflow === null) {
        return (
            <NoticeBox warning title="Saved by an openEO job">
                It was saved by an openEO job, so it cannot be created here. Run it again through the API or the{' '}
                <a href={instanceUrl('/openeo/')}>openEO editor</a> instead.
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
    const blocked = recipe.problem
        ? 'Its workflow must be fixed first.'
        : absent.length > 0 || drafts.length > 0
          ? 'Waiting for the inputs marked above.'
          : null
    return (
        <>
            {recipe.problem && (
                <NoticeBox warning title="Workflow cannot run">
                    The {workflow} workflow cannot run this recipe as it stands: {recipe.problem}.
                </NoticeBox>
            )}
            <p className={styles.note}>
                Computed by the {workflow} workflow.{' '}
                {recipe.input ? `Recomputed each time ${recipe.input} updates.` : 'Fixed range.'}
            </p>
            <div className={styles.recipe}>
                <Facts
                    rows={recipe.parameters.map((parameter) => [
                        parameter.name,
                        <ParameterValue
                            key={parameter.name}
                            parameter={parameter}
                            recipe={recipe}
                            datasets={datasets}
                        />,
                    ])}
                />
            </div>
            <Actions action="create datasets here">
                <DeriveForm sourceId={source.id} created={Boolean(created)} blocked={blocked} />
            </Actions>
        </>
    )
}

function ParameterValue({
    parameter,
    recipe,
    datasets,
}: {
    parameter: RecipeParameter
    recipe: Recipe
    datasets: Datasets
}): ReactNode {
    if (parameter.source === 'input') {
        const input = recipe.input ?? ''
        const published = ingestedFrom(datasets, input)
        const coverage = published?.publication.status === 'published' ? periodRange(published.extent) : null
        return `All of ${input}${coverage ? `, ${coverage}` : ''}`
    }
    const value = parameter.value
    if (typeof value === 'string' && recipe.reads?.includes(value)) {
        return <InputDataset id={value} recipe={recipe} datasets={datasets} />
    }
    const shown =
        Array.isArray(value) && value.length === 2 && value.every((end) => typeof end === 'string')
            ? `${value[0]} – ${value[1]}`
            : typeof value === 'string'
              ? value
              : JSON.stringify(value)
    return parameter.source === 'default' ? <>{shown} (default)</> : shown
}

/**
 * A dataset the recipe reads, linked to the dataset itself, and marked when the workflow cannot read
 * it yet, with a link to its data source page, where it is ingested or created and published.
 */
function InputDataset({ id, recipe, datasets }: { id: string; recipe: Recipe; datasets: Datasets }) {
    const held = ingestedFrom(datasets, id)
    const name = held ? <Link to={datasetPath(held.dataset_id)}>{id}</Link> : id
    if (recipe.missing?.absent.includes(id)) {
        return (
            <>
                {name}
                <span className={styles.blocker}>
                    <IconWarning16 /> No dataset yet. <Link to={sourcePath(id)}>Create it</Link> first.
                </span>
            </>
        )
    }
    if (held && recipe.missing?.drafts.includes(id)) {
        return (
            <>
                {name}
                <span className={styles.blocker}>
                    <IconWarning16 /> Not published. <Link to={sourcePath(id)}>Publish it</Link> first.
                </span>
            </>
        )
    }
    return name
}

/** Runs the recipe as an openEO job and follows it until it ends. */
/** ``blocked`` says why the recipe cannot run now, which disables the button. */
function DeriveForm({ sourceId, created, blocked }: { sourceId: string; created: boolean; blocked: string | null }) {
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
                {blocked ? (
                    <span className={`${styles.note} ${styles.waiting}`}>
                        <IconWarning16 /> {blocked}
                    </span>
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
