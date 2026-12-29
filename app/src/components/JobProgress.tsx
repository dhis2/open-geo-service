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
    if (job.status === 'successful') {
        return (
            <NoticeBox valid title="Done">
                {job.progress?.message ?? 'The job finished.'}
            </NoticeBox>
        )
    }
    if (job.status === 'failed') {
        return (
            <NoticeBox error title="Failed">
                {job.error?.message ?? 'The job failed.'}
            </NoticeBox>
        )
    }
    if (job.status === 'cancelled') {
        return (
            <NoticeBox warning title="Cancelled">
                The job was cancelled.
            </NoticeBox>
        )
    }
    const percent = job.progress?.percent ?? 0
    return (
        <div>
            <Bar amount={percent} />
            <p>{job.progress?.message ?? (job.status === 'accepted' ? 'Queued' : 'Running')}</p>
        </div>
    )
}
