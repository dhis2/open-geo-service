import { useMutation } from '@tanstack/react-query'
import { api, unwrap } from '../../api/client'
import { useInvalidatePipelines } from './api'

/** An operator action on a pipeline; on success everything shown about the pipelines is reloaded. */
export function usePipelineAction<A, R>(run: (argument: A) => Promise<R>) {
    const invalidate = useInvalidatePipelines()
    return useMutation({ mutationFn: run, onSuccess: () => invalidate() })
}

const path = (pipeline_id: string) => ({ params: { path: { pipeline_id } } })

export const validate = (id: string) => unwrap(api.POST('/pipelines/{pipeline_id}/validate', path(id)))

export const dryRun = (id: string, body: { start: string; end: string }) =>
    unwrap(api.POST('/pipelines/{pipeline_id}/dry-run', { ...path(id), body }))

export const setMode = (id: string, mode: 'dry_run' | 'live' | 'paused') =>
    unwrap(api.POST('/pipelines/{pipeline_id}/mode/{mode}', { params: { path: { pipeline_id: id, mode } } }))

export const runOnce = (id: string, body: { start: string; end: string; mode: 'dry_run' | 'live' }) =>
    unwrap(api.POST('/pipelines/{pipeline_id}/runs', { ...path(id), body }))

export const deletePipeline = (id: string) => unwrap(api.DELETE('/pipelines/{pipeline_id}', path(id)))

export type RunAction = 'retry' | 'deliver' | 'redeliver' | 'acknowledge'

/** An operator action on one run: run it again, deliver it, send it again, or record it as checked. */
export function runAction(pipeline_id: string, run_id: string, action: RunAction) {
    const options = { params: { path: { pipeline_id, run_id } } }
    switch (action) {
        case 'retry':
            return unwrap(api.POST('/pipelines/{pipeline_id}/runs/{run_id}/retry', options))
        case 'deliver':
            return unwrap(api.POST('/pipelines/{pipeline_id}/runs/{run_id}/deliver', options))
        case 'redeliver':
            return unwrap(api.POST('/pipelines/{pipeline_id}/runs/{run_id}/redeliver', options))
        case 'acknowledge':
            return unwrap(api.POST('/pipelines/{pipeline_id}/runs/{run_id}/acknowledge', options))
    }
}
