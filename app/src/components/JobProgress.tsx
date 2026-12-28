import { LinearLoader, NoticeBox } from '@dhis2/ui'
import { useEffect } from 'react'
import { isFinished, useJob, type Job } from '../api/jobs'

/** @dhis2/ui draws the bar 300px wide with a margin on every side; it spans its panel instead. */
function Bar({ amount }: { amount: number }) {
    return <LinearLoader amount={amount} width="100%" margin="0" />
}

/**
 * A running job's progress, then how it ended. `onFinished` is called once when it ends, for
 * the page to reload what the job changed.
 */
export function JobProgress({ jobId, onFinished }: { jobId: string; onFinished?: (job: Job) => void }) {
    const { data: job, error } = useJob(jobId)
    const finished = isFinished(job)
    useEffect(() => {
        if (finished && job) {
            onFinished?.(job)
        }
        // Only the change to finished matters, not each poll.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [finished])
    if (error) {
        return (
            <NoticeBox error title="The job could not be followed">
                {error.message}
            </NoticeBox>
        )
    }
    if (!job) {
        return <Bar amount={0} />
    }
    return <JobState status={job.status} progress={job.progress} error={job.error?.message} />
}

/** A job's state: its progress, or how it ended. `failed` is the heading of a failure. */
export function JobState({
    status,
    progress,
    error,
    failed = 'Failed',
}: {
    status: Job['status']
    progress: Job['progress']
    error?: string | null
    failed?: string
}) {
    if (status === 'successful') {
        return (
            <NoticeBox valid title="Done">
                {progress?.message ?? 'The job finished.'}
            </NoticeBox>
        )
    }
    if (status === 'failed') {
        return (
            <NoticeBox error title={failed}>
                {error ?? 'The job failed.'}
            </NoticeBox>
        )
    }
    if (status === 'cancelled') {
        return (
            <NoticeBox warning title="Cancelled">
                The job was cancelled.
            </NoticeBox>
        )
    }
    return (
        <div>
            <Bar amount={progress?.percent ?? 0} />
            <p>{progress?.message ?? (status === 'accepted' ? 'Queued' : 'Running')}</p>
        </div>
    )
}
