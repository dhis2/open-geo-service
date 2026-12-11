import { useQuery } from '@tanstack/react-query'
import { api, unwrap, type Schemas } from './client'

export type OpenEOJob = Schemas['OpenEOJobRecord']

const ENDED: OpenEOJob['status'][] = ['finished', 'error', 'canceled']

export function hasEnded(job: OpenEOJob | undefined): boolean {
    return job !== undefined && ENDED.includes(job.status)
}

/**
 * An openEO job (`GET /jobs/{id}`), such as the run of a derived data source's recipe, asked for
 * every second until it ends or cannot be read. Pass null before there is one.
 */
export function useOpenEOJob(jobId: string | null) {
    return useQuery({
        queryKey: ['openeo-job', jobId],
        queryFn: () => unwrap(api.GET('/jobs/{job_id}', { params: { path: { job_id: jobId! } } })),
        enabled: jobId !== null,
        refetchInterval: (query) => (query.state.status === 'error' || hasEnded(query.state.data) ? false : 1000),
    })
}

/** Why a failed openEO job failed: the job record leaves the error to its logs. */
export function useOpenEOJobError(jobId: string, failed: boolean) {
    return useQuery({
        queryKey: ['openeo-job-error', jobId],
        queryFn: async () => {
            const logs = await unwrap(
                api.GET('/jobs/{job_id}/logs', { params: { path: { job_id: jobId }, query: { level: 'error' } } }),
            )
            return logs.logs.at(-1)?.message ?? null
        },
        enabled: failed,
    })
}
