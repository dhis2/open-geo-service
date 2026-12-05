import { Button, InputField, NoticeBox, Tab, TabBar } from '@dhis2/ui'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { api, ApiError, unwrap } from '../../api/client'
import { isFinished, jobIdFrom, useJob } from '../../api/jobs'
import { instanceUrl } from '../../app/config'
import { JobProgress } from '../../components/JobProgress'
import { Code } from '../../components/Page'
import { dateTime } from '../../format'
import { useSchedules, type Dataset, type Template } from './dataset'
import { ScheduleControls } from './ScheduleControls'
import { ScheduleForm } from './ScheduleForm'
import styles from './Schedules.module.css'

/** Sync a dataset now, or set up its sync schedule: the two tabs of the Sync card. */
export function SyncPanel({ dataset, template }: { dataset: Dataset; template: Template }) {
    const schedules = useSchedules()
    // The Schedules page's Edit leads to #schedule. A schedule that cannot be applied is the
    // more pressing news, so its tab opens first too.
    const fromEdit = useLocation().hash === '#schedule'
    const [tab, setTab] = useState<'sync' | 'schedule' | null>(fromEdit ? 'schedule' : null)
    const shown = tab ?? (schedules.data?.reload_error ? 'schedule' : 'sync')
    return (
        <>
            <TabBar>
                <Tab selected={shown === 'sync'} onClick={() => setTab('sync')}>
                    Sync now
                </Tab>
                <Tab selected={shown === 'schedule'} onClick={() => setTab('schedule')}>
                    Schedule
                </Tab>
            </TabBar>
            <div className={styles.tabPanel}>
                {shown === 'sync' ? (
                    <SyncNow dataset={dataset} template={template} />
                ) : (
                    <ScheduleTab dataset={dataset} />
                )}
            </div>
        </>
    )
}

function SyncNow({ dataset, template }: { dataset: Dataset; template: Template }) {
    const queryClient = useQueryClient()
    const id = dataset.dataset_id
    const published = dataset.publication.status === 'published'
    const [end, setEnd] = useState('')
    const [jobId, setJobId] = useState<string | null>(null)
    const job = useJob(jobId).data
    // The plan asks the provider what it has published, which can be slow, so the card shows
    // while it is on its way.
    const plan = useQuery({
        queryKey: ['sync-plan', id],
        queryFn: () => unwrap(api.GET('/sync/{dataset_id}/plan', { params: { path: { dataset_id: id } } })),
        retry: false,
    })
    const sync = useMutation({
        mutationFn: async () => {
            const { response, error } = await api.POST('/sync/{dataset_id}', {
                params: { path: { dataset_id: id }, header: { prefer: 'respond-async' } },
                body: { end: end.trim() || null, publish: published },
            })
            if (response.status !== 202) {
                throw new ApiError(response.status, error)
            }
            return jobIdFrom(response)
        },
        onSuccess: setJobId,
    })
    const running = sync.isPending || (jobId !== null && !isFinished(job))
    return (
        <form
            onSubmit={(event) => {
                event.preventDefault()
                sync.mutate()
            }}
        >
            <p className={styles.note} aria-live="polite">
                {plan.isPending
                    ? 'Checking the source for new data…'
                    : plan.isError
                      ? 'Could not check the source for new data.'
                      : plan.data.message}
            </p>
            <InputField
                label="Sync through (optional)"
                name="end"
                value={end}
                onChange={({ value }) => setEnd(value ?? '')}
                placeholder={template.ingest?.format_hint || undefined}
                helpText="Leave blank to sync through the latest available period."
            />
            <div className={styles.actions}>
                <Button primary type="submit" disabled={running}>
                    Start sync
                </Button>
                <span className={styles.note}>
                    {published ? 'The dataset stays published.' : 'The dataset stays unpublished.'}
                </span>
            </div>
            {sync.isError && (
                <NoticeBox error title="The sync could not start">
                    {sync.error.message}
                </NoticeBox>
            )}
            {jobId && (
                <JobProgress
                    key={jobId}
                    jobId={jobId}
                    onFinished={() => {
                        // So the coverage and the versions show what the sync added.
                        for (const key of [['dataset', id], ['datasets'], ['sync-plan', id]]) {
                            void queryClient.invalidateQueries({ queryKey: key })
                        }
                    }}
                />
            )}
        </form>
    )
}

function ScheduleTab({ dataset }: { dataset: Dataset }) {
    const schedules = useSchedules()
    const [editing, setEditing] = useState(useLocation().hash === '#schedule')
    if (!schedules.data) {
        return schedules.isError ? (
            <NoticeBox error title="The schedule could not be loaded">
                {schedules.error.message}
            </NoticeBox>
        ) : null
    }
    const status = schedules.data
    const stored = status.schedules?.find((item) => item.dataset_id === dataset.dataset_id)
    const timezone = status.timezone || 'UTC'
    return (
        <div>
            {status.reload_error && (
                <NoticeBox error title="The latest schedules are not applied">
                    The scheduler could not apply the latest saved schedules; the previous schedule remains in force.{' '}
                    {status.reload_error}
                </NoticeBox>
            )}
            <p className={styles.status}>
                {!stored ? (
                    'Not synced on a schedule. Set one up to check the source for new data automatically.'
                ) : !stored.enabled ? (
                    <>
                        Checks on <Code>{stored.cron}</Code> ({timezone}) are paused.
                    </>
                ) : (
                    <>
                        Checked on <Code>{stored.cron}</Code> ({timezone})
                        {stored.next_check && `, next ${dateTime(stored.next_check)}`}.
                        {stored.last_check && (
                            <>
                                {' '}
                                Last check {dateTime(stored.last_check)}: {stored.last_outcome}
                                {stored.last_job_id && (
                                    <>
                                        , <a href={instanceUrl(`/ingestions/jobs/${stored.last_job_id}`)}>view job</a>
                                    </>
                                )}
                                .
                            </>
                        )}
                    </>
                )}
            </p>
            {!status.enabled && !status.clock && (
                <p className={styles.hint}>
                    The scheduler is off on this instance, so no schedule fires until an operator enables it in
                    geoservice.yaml and restarts the geoservice.
                </p>
            )}
            {!stored ? (
                <details className={styles.disclosure} open>
                    <summary>Schedule automatic sync</summary>
                    <ScheduleForm key="new" dataset={dataset} stored={undefined} timezone={timezone} />
                </details>
            ) : editing ? (
                <ScheduleForm
                    key={`${stored.cron}-${stored.enabled}-${stored.max_attempts}`}
                    dataset={dataset}
                    stored={stored}
                    timezone={timezone}
                    onDone={() => setEditing(false)}
                />
            ) : (
                <div className={styles.actions}>
                    <Button small onClick={() => setEditing(true)}>
                        Edit schedule
                    </Button>
                </div>
            )}
            {stored && <ScheduleControls schedule={stored} name={dataset.dataset_name || dataset.dataset_id} />}
            <p className={styles.allSchedules}>
                <Link to="/schedules">All schedules</Link>
            </p>
        </div>
    )
}
