import { Button, CircularLoader, NoticeBox } from '@dhis2/ui'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError, type Schemas } from '../../api/client'
import { jobIdFrom } from '../../api/jobs'
import { hasEnded, useOpenEOJob, useOpenEOJobError } from '../../api/openeoJobs'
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
    const workflow = <Link to={workflowPath(recipe.workflow)}>{recipe.workflow}</Link>
    if (!recipe.registered) {
        return (
            <p className={styles.note}>
                This dataset is derived by the <strong>{recipe.workflow}</strong> workflow, which this instance does not
                have, so it cannot be created here.
            </p>
        )
    }
    if (!recipe.parameters || !recipe.missing) {
        return (
            <p className={styles.note}>
                This dataset is derived by the {workflow} workflow. Its template holds no recipe yet, so it cannot be
                created from this page: run the workflow to create it.
            </p>
        )
    }
    const created = ingestedFrom(datasets, source.id)
    const { absent, drafts } = recipe.missing
    return (
        <>
            <p className={styles.note}>
                Computed by the {workflow} workflow from a recipe predefined in this data source&apos;s template.
                Creating its dataset is optional.
            </p>
            <Facts
                rows={recipe.parameters.map((parameter) => [
                    parameter.name,
                    <ParameterValue key={parameter.name} parameter={parameter} recipe={recipe} datasets={datasets} />,
                ])}
            />
            <p className={styles.note}>
                {recipe.input
                    ? `Once created, it is computed again each time ${recipe.input} is updated.`
                    : 'Its range is fixed, so it is computed only when it is run from here.'}
            </p>
            {absent.length > 0 || drafts.length > 0 ? (
                <p className={styles.note}>
                    It cannot be created yet. It is computed from{' '}
                    {absent.length > 0 && (
                        <>
                            <Sources ids={absent} />, which this instance does not hold yet: ingest or create{' '}
                            {absent.length === 1 ? 'it' : 'them'} first
                        </>
                    )}
                    {absent.length > 0 && drafts.length > 0 && '; and from '}
                    {drafts.length > 0 && (
                        <>
                            <Sources ids={drafts} />, held only as a draft, which the workflow cannot read: publish{' '}
                            {drafts.length === 1 ? 'it' : 'them'} first
                        </>
                    )}
                    .
                </p>
            ) : (
                <Actions action="create datasets here">
                    <DeriveForm sourceId={source.id} created={Boolean(created)} />
                </Actions>
            )}
        </>
    )
}

function Sources({ ids }: { ids: string[] }) {
    return (
        <>
            {ids.map((id, index) => (
                <span key={id}>
                    {index > 0 && ', '}
                    <Link to={sourcePath(id)}>{id}</Link>
                </span>
            ))}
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
    const shown =
        typeof value === 'string' && recipe.reads?.includes(value) ? (
            <Link to={sourcePath(value)}>{value}</Link>
        ) : Array.isArray(value) && value.length === 2 && value.every((end) => typeof end === 'string') ? (
            `${value[0]} – ${value[1]}`
        ) : typeof value === 'string' ? (
            value
        ) : (
            JSON.stringify(value)
        )
    return parameter.source === 'default' ? <>{shown} (default)</> : shown
}

/** Runs the recipe as an openEO job and follows it until it ends. */
function DeriveForm({ sourceId, created }: { sourceId: string; created: boolean }) {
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
                <Button primary type="submit" disabled={running}>
                    {created ? 'Rerun' : 'Create dataset'}
                </Button>
                <span className={styles.note}>
                    Computed over its whole range, replacing what it held, and published. This may take several minutes.
                </span>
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
