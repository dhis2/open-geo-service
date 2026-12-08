import { useQuery } from '@tanstack/react-query'
import { api, unwrap, type Schemas } from './client'

export type Job = Schemas['JobRecord']

const FINISHED: Job['status'][] = ['successful', 'failed', 'cancelled']

export function isFinished(job: Job | undefined): boolean {
    return job !== undefined && FINISHED.includes(job.status)
}

/** Whether a form that started a job waits for it: not once it finished or cannot be read. */
export function isRunning(job: { data?: Job; isError: boolean }): boolean {
    return !job.isError && !isFinished(job.data)
}

/**
 * A background job (an ingestion or a sync), asked for every second until it finishes or cannot
 * be read. Pass null before there is one.
 */
export function useJob(jobId: string | null) {
    return useQuery({
        queryKey: ['job', jobId],
        queryFn: () => unwrap(api.GET('/ingestions/jobs/{job_id}', { params: { path: { job_id: jobId! } } })),
        enabled: jobId !== null,
        refetchInterval: (query) => (query.state.status === 'error' || isFinished(query.state.data) ? false : 1000),
    })
}

/** The job id in a 202 answer's `Location: .../ingestions/jobs/{id}`. */
export function jobIdFrom(response: Response): string {
    const location = response.headers.get('Location') ?? ''
    const id = location.split('/').pop()
    if (!id) {
        throw new Error('The server queued the job but did not say where to follow it')
    }
    return id
}
