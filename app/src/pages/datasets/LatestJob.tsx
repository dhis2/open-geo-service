import { CircularLoader } from '@dhis2/ui'
import { JobState } from '../../components/JobProgress'
import { dateTime } from '../../format'
import { isActive, type FollowedJob } from './job'
import styles from './LatestJob.module.css'

/** What each job does to a dataset, by its `process`, completing "The last ... failed". */
const WHAT: Record<string, string> = {
    ingestion: 'ingestion',
    sync: 'sync',
    'scheduled-sync': 'scheduled sync',
    'feature refresh': 'refresh',
    derivation: 'run',
}

/**
 * The dataset's latest job, whoever started it: its progress while it runs, why it failed until a
 * later one succeeds, and that it is done when it ended while the page was open.
 */
export function LatestJob({ job, ended }: Pick<FollowedJob, 'job' | 'ended'>) {
    if (!job || (!ended && !isActive(job) && job.status !== 'failed')) {
        return null
    }
    const derivation = job.process === 'derivation'
    return (
        <div className={styles.job} role="status">
            {derivation && isActive(job) ? (
                // A recipe's run reports no progress to draw.
                <div className={styles.computing}>
                    <CircularLoader small />
                    <span>{job.status === 'accepted' ? 'Waiting to start' : 'Computing the dataset'}…</span>
                </div>
            ) : (
                <JobState
                    status={job.status}
                    progress={job.progress}
                    error={job.error ?? (derivation ? 'Only an operator can see why.' : null)}
                    failed={`The last ${WHAT[job.process] ?? 'job'} failed (started ${dateTime(job.created_at)})`}
                />
            )}
        </div>
    )
}
