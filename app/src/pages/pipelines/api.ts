import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError, unwrap, type Schemas } from '../../api/client'

export type Run = Schemas['PipelineRunView']
export type DryRun = Schemas['DryRunResult']
export type Validation = Schemas['ValidationResult']
export type FormChoices = Schemas['PipelineFormChoices']
export type ParameterField = Schemas['ParameterField']
export type SettingField = Schemas['SettingField']

// Under one prefix, so a change to a pipeline can invalidate everything about it at once.
export const keys = {
    list: ['pipelines'] as const,
    one: (id: string) => ['pipelines', id] as const,
    runs: (id: string) => ['pipelines', id, 'runs'] as const,
    diagram: (id: string) => ['pipelines', id, 'diagram'] as const,
    choices: ['pipeline-form-choices'] as const,
}

const MOVING: Run['status'][] = ['submitting', 'queued', 'running', 'delivering']

export function usePipelines() {
    return useQuery({ queryKey: keys.list, queryFn: () => unwrap(api.GET('/pipelines')) })
}

export function usePipeline(id: string) {
    return useQuery({
        queryKey: keys.one(id),
        queryFn: () => unwrap(api.GET('/pipelines/{pipeline_id}', { params: { path: { pipeline_id: id } } })),
    })
}

/** The runs, asked for again every few seconds while one is still moving on by itself. */
export function useRuns(id: string) {
    return useQuery({
        queryKey: keys.runs(id),
        queryFn: () => unwrap(api.GET('/pipelines/{pipeline_id}/runs', { params: { path: { pipeline_id: id } } })),
        refetchInterval: (query) => (query.state.data?.items.some((run) => MOVING.includes(run.status)) ? 3000 : false),
    })
}

export function useFormChoices() {
    return useQuery({ queryKey: keys.choices, queryFn: () => unwrap(api.GET('/pipelines/form/choices')) })
}

/** The pipeline's automation diagram as SVG markup; empty when there is nothing to draw. */
export function useDiagram(id: string) {
    return useQuery({
        queryKey: keys.diagram(id),
        queryFn: async () => {
            const { data, error, response } = await api.GET('/automation/pipelines/{pipeline_id}/diagram', {
                params: { path: { pipeline_id: id } },
                parseAs: 'text',
            })
            if (!response.ok) {
                throw new ApiError(response.status, error)
            }
            return (data as string | undefined) ?? ''
        },
    })
}

/**
 * Reloads what a change to a pipeline may have changed: the list and every pipeline with its runs
 * and diagram, which all sit under the list's key.
 */
export function useInvalidatePipelines() {
    const client = useQueryClient()
    return () => client.invalidateQueries({ queryKey: keys.list })
}

/** A pipeline as GET /pipelines/{id} returns it (openapi-fetch reads its tuples as arrays). */
export type Pipeline = NonNullable<ReturnType<typeof usePipeline>['data']>
