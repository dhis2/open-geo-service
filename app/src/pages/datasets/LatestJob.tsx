import { CircularLoader, NoticeBox } from '@dhis2/ui'
import { dateTime } from '../../format'
import { isActive, type DatasetJob, type FollowedJob } from './job'
import styles from './LatestJob.module.css'

/** What each job does to a dataset, by its `process`: while it runs, and completing "The last ... failed". */
const WHAT: Record<string, { doing: string; name: string }> = {
    ingestion: { doing: 'Ingesting', name: 'ingestion' },
    sync: { doing: 'Syncing', name: 'sync' },
    'scheduled-sync': { doing: 'Syncing', name: 'scheduled sync' },
    'feature refresh': { doing: 'Fetching the collection', name: 'refresh' },
    derivation: { doing: 'Computing the dataset', name: 'run' },
}

/**
 * The dataset's latest job, whoever started it: its progress while it runs, that it failed until a
 * later one succeeds, with why for operators, and what it fetched when it ended while the page was open.
 */
export function LatestJob({ job, ended }: Pick<FollowedJob, 'job' | 'ended'>) {
    if (!job || (!ended && !isActive(job) && job.status !== 'failed')) {
        return null
    }
    const derivation = job.process === 'derivation'
    return (
        <div className={styles.job} role="status">
            {job.status === 'failed' ? (
                <NoticeBox
                    error
                    title={`The last ${WHAT[job.process]?.name ?? 'job'} failed (started ${dateTime(job.created_at)})`}
                >
                    {job.error ?? 'Contact an administrator for details.'}
                </NoticeBox>
            ) : job.status === 'successful' ? (
                <NoticeBox valid title="Done">
                    {job.changes && fetched(job.changes)}
                </NoticeBox>
            ) : !isActive(job) ? (
                <span className={styles.note}>Cancelled.</span>
            ) : derivation ? (
                // A recipe's run reports no progress to draw.
                <div className={styles.computing}>
                    <CircularLoader small />
                    <span>{job.status === 'accepted' ? 'Waiting to start' : doing(job)}…</span>
                </div>
            ) : (
                <Progress job={job} />
            )}
        </div>
    )
}

function Progress({ job }: { job: DatasetJob }) {
    const { done, total, percent, message } = job.progress
    const amount = percent ?? 0
    const step = message ?? (job.status === 'accepted' ? 'Waiting to start' : 'Running')
    return (
        <>
            <div>{doing(job)}</div>
            <div
                className={styles.bar}
                role="progressbar"
                aria-label={doing(job)}
                aria-valuenow={Math.round(amount)}
                aria-valuemin={0}
                aria-valuemax={100}
            >
                <div style={{ width: `${amount}%` }} />
            </div>
            <div className={styles.note}>{done && total ? `${step} · ${done} of ${total}` : step}</div>
        </>
    )
}

/** "Fetched 2026-04 to 2026-05." */
function fetched(changes: NonNullable<DatasetJob['changes']>): string {
    const ranges = changes.map(({ start, end }) => (start === end ? start : `${start} to ${end}`))
    return ranges.length > 0 ? `Fetched ${ranges.join(' and ')}.` : 'No new data was added.'
}

/** What the job does, over the range it was asked for: "Ingesting 2026-01 to latest". */
function doing({ process, start, end }: DatasetJob): string {
    const what = WHAT[process]?.doing ?? 'Updating the dataset'
    if (start) {
        return `${what} ${start} to ${end || 'latest'}`
    }
    return end ? `${what} up to ${end}` : what
}
