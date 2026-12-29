import { NoticeBox, Tag } from '@dhis2/ui'
import { useMutation, useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { api, ApiError, unwrap } from '../../api/client'
import { useDatasets } from '../../api/queries'
import { Actions, useMayOperate } from '../../components/Actions'
import { Code } from '../../components/Page'
import { datasetKind, dateTime } from '../../format'
import { datasetPath, scheduleDescription, useSchedules, type Dataset, type Template } from './dataset'
import { isPrimary } from './dataSource'
import { FetchForm } from './FetchForm'
import { Ingest } from './IngestForm'
import { useJobControl } from './job'
import { RunRecipe } from './RecipeSection'
import { scheduleState } from './ScheduleControls'
import { ScheduleModal } from './ScheduleModal'
import page from './DatasetPage.module.css'
import styles from './Updates.module.css'

type Props = {
    dataset: Dataset
    template: Template | null
    /** What the dataset's latest job is doing, or how it ended: always under "Last updated". */
    job: ReactNode
}

/** How this dataset is kept current, and how to fetch or compute it again. */
export function Updates({ dataset, template, job }: Props) {
    const kind = datasetKind(dataset.itemType)
    if (kind === 'vector') {
        return <Refresh dataset={dataset} template={template} job={job} />
    }
    if (kind === 'table' && !template) {
        return <ComputedTable dataset={dataset} job={job} />
    }
    if (!template || !isPrimary(template)) {
        return <Recompute dataset={dataset} template={template} job={job} />
    }
    return <Sync dataset={dataset} template={template} job={job} />
}

/** A dataset fetched from a provider: its schedule, syncing it now, and ingesting a range again. */
function Sync({ dataset, template, job }: Props & { template: Template }) {
    const table = datasetKind(dataset.itemType) === 'table'
    // A static dataset has nothing to sync, and a table is synced but not on a schedule.
    const syncs = table || ['temporal', 'release'].includes(template.sync?.kind ?? '')
    const scheduled = syncs && !table
    const { start, end } = dataset.extent.temporal ?? {}
    const held = { published: dataset.publication.status === 'published', start, end }
    const { sync, busy } = useSync(dataset)
    const mayOperate = useMayOperate()
    return (
        <>
            <dl className={`${page.facts} ${styles.facts}`}>
                {scheduled && <Schedule dataset={dataset} />}
                <LastUpdated dataset={dataset}>
                    {syncs && mayOperate && (
                        <Action disabled={busy || sync.isPending} onClick={() => sync.mutate()}>
                            Sync now
                        </Action>
                    )}
                </LastUpdated>
            </dl>
            {job}
            {sync.isError && (
                <NoticeBox error title="The sync could not start">
                    {sync.error.message}
                </NoticeBox>
            )}
            {scheduled && <ReloadError />}
            {!syncs && (
                <p className={styles.note}>This dataset does not update from a source, so there is nothing to sync.</p>
            )}
            <Actions action="update this dataset">
                <details className={styles.again}>
                    <summary>Ingest a range again</summary>
                    {/* Filled in again when the range it holds changes. */}
                    <Ingest key={`${start}/${end}`} source={template} held={held} />
                </details>
            </Actions>
        </>
    )
}

/** What can be done about a fact, as a link at the end of its value. */
function Action({ disabled, onClick, children }: { disabled?: boolean; onClick: () => void; children: ReactNode }) {
    return (
        <>
            {' '}
            <span className={styles.end}>
                {'· '}
                <button type="button" className={styles.action} disabled={disabled} onClick={onClick}>
                    {children}
                </button>
            </span>
        </>
    )
}

/** When the dataset last changed, then what can be done about it. */
function LastUpdated({ dataset, children }: { dataset: Dataset; children?: ReactNode }) {
    return (
        <div>
            <dt>Last updated</dt>
            <dd>
                {dateTime(dataset.last_updated)}
                {children}
            </dd>
        </div>
    )
}

/** "Last updated" alone, for a dataset that nothing syncs, with its latest job under it. */
function Latest({ dataset, job }: Pick<Props, 'dataset' | 'job'>) {
    return (
        <>
            <dl className={`${page.facts} ${styles.facts}`}>
                <LastUpdated dataset={dataset} />
            </dl>
            {job}
        </>
    )
}

/** Syncs everything the source has published since, leaving the dataset as published as it is. */
function useSync(dataset: Dataset) {
    const id = dataset.dataset_id
    const { busy, follow } = useJobControl(id)
    const sync = useMutation({
        mutationFn: async () => {
            const { response, error } = await api.POST('/sync/{dataset_id}', {
                params: { path: { dataset_id: id }, header: { prefer: 'respond-async' } },
                body: { end: null, publish: dataset.publication.status === 'published' },
            })
            if (response.status !== 202) {
                throw new ApiError(response.status, error)
            }
        },
        onSuccess: follow,
    })
    return { sync, busy }
}

/** Says that the scheduler still runs the schedules from before the last save. */
function ReloadError() {
    const error = useSchedules().data?.reload_error
    return error ? (
        <NoticeBox error title="The latest schedules are not applied">
            The scheduler could not apply the latest saved schedules; the previous schedule remains in force. {error}
        </NoticeBox>
    ) : null
}

/**
 * When the dataset is checked for new data. Its editor is open at #schedule, where the Schedules
 * page's Edit leads.
 */
function Schedule({ dataset }: { dataset: Dataset }) {
    const mayOperate = useMayOperate()
    const schedules = useSchedules()
    const navigate = useNavigate()
    const editing = useLocation().hash === '#schedule'
    if (!schedules.data) {
        return schedules.isError ? (
            <div>
                <dt>Schedule</dt>
                <dd>Could not be loaded: {schedules.error.message}</dd>
            </div>
        ) : null
    }
    const status = schedules.data
    const schedule = status.schedules?.find((item) => item.dataset_id === dataset.dataset_id)
    const off = !status.enabled && !status.clock
    const state = schedule && scheduleState(schedule)
    return (
        <div>
            <dt>Schedule</dt>
            <dd>
                {schedule
                    ? (scheduleDescription(schedule) ?? (
                          <>
                              <Code>{schedule.cron}</Code> ({schedule.timezone})
                          </>
                      ))
                    : 'None'}
                {schedule && !schedule.enabled && (
                    <>
                        {' '}
                        <Tag>paused</Tag>
                    </>
                )}
                {mayOperate && (
                    <Action onClick={() => navigate({ hash: 'schedule' })}>{schedule ? 'Edit' : 'Set up'}</Action>
                )}
                {state?.note && <div className={styles.note}>Cannot run: {state.note}</div>}
                {schedule && off && (
                    <div className={styles.note}>The scheduler is off on this instance, so it does not run.</div>
                )}
                {editing && mayOperate && (
                    <ScheduleModal
                        dataset={dataset}
                        schedule={schedule}
                        timezone={status.timezone || 'UTC'}
                        off={off}
                        onClose={() => navigate({ hash: '' }, { replace: true })}
                    />
                )}
            </dd>
        </div>
    )
}

/** A derived dataset: whether an update of its input computes it again, and running its recipe by hand. */
function Recompute({ dataset, template, job }: Props) {
    const datasets = useDatasets().data?.items
    const recipe = template?.recipe
    const input = recipe?.input
    return (
        <>
            <Latest dataset={dataset} job={job} />
            <p className={styles.note}>
                {!recipe?.parameters ? (
                    recipe?.workflow && !recipe.registered ? (
                        'Its workflow is not on this instance, so nothing updates it.'
                    ) : dataset.provenance || template?.generated ? (
                        'Made by a single workflow run, so nothing updates it.'
                    ) : (
                        'Nothing on this instance updates it.'
                    )
                ) : input ? (
                    <>
                        Computed again each time{' '}
                        <Link to={datasetPath(input)}>
                            {datasets?.find((item) => item.dataset_id === input)?.dataset_name || input}
                        </Link>{' '}
                        updates.
                    </>
                ) : (
                    'Covers a fixed range, so nothing updates it.'
                )}
            </p>
            {recipe?.parameters && <RunRecipe sourceId={dataset.dataset_id} recipe={recipe} held />}
        </>
    )
}

function ComputedTable({ dataset, job }: Pick<Props, 'dataset' | 'job'>) {
    return (
        <>
            <Latest dataset={dataset} job={job} />
            <p className={styles.note}>
                {dataset.provenance?.producer_kind === 'workflow_run'
                    ? "Saved once from a workflow run, so nothing updates it on its own: run and save it to this table again from the workflow's page. A save with dates replaces the periods wholly inside them and updates those it covers in part; a save without dates, or to a table with no period, replaces the whole table."
                    : 'The pipeline that computes this table writes its rows. A value written again replaces the one before, so the table holds current values only.'}
            </p>
        </>
    )
}

function Refresh({ dataset, template, job }: Props) {
    const id = dataset.dataset_id
    const collection = useQuery({
        queryKey: ['feature-collection', id],
        queryFn: () => unwrap(api.GET('/features/{collection_id}', { params: { path: { collection_id: id } } })),
    })
    const blocked = template ? collection.data?.refresh_blocked : 'no provider on this instance fetches it'
    return (
        <>
            <Latest dataset={dataset} job={job} />
            {collection.isPending ? null : template && !blocked && !collection.isError ? (
                // Only where a provider this instance has can fetch it.
                <Actions action="refresh this collection">
                    <FetchForm sourceId={id} held={{ published: dataset.publication.status === 'published' }} />
                </Actions>
            ) : (
                <p className={styles.note}>
                    This collection cannot be refreshed here: {blocked || 'no provider on this instance fetches it'}.
                </p>
            )}
        </>
    )
}
