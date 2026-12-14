import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap, type Schemas } from '../../api/client'

export type Run = Schemas['PipelineRunView']
export type DryRun = Schemas['DryRunResult']
export type Validation = Schemas['ValidationResult']
export type Workflows = Schemas['PipelineWorkflows']
export type Destinations = Schemas['PipelineDestinations']
export type ParameterField = Schemas['ParameterField']
export type SettingField = Schemas['SettingField']

// Under one prefix, so a change to a pipeline can invalidate everything about it at once.
export const keys = {
    list: ['pipelines'] as const,
    one: (id: string) => ['pipelines', id] as const,
    runs: (id: string) => ['pipelines', id, 'runs'] as const,
    // Under the list's key too: a change to a pipeline changes the graph.
    // An object, so it cannot equal `one(id)` for any id.
    graph: ['pipelines', { view: 'automation-graph' }] as const,
    workflows: ['pipeline-workflows'] as const,
    destinations: ['pipeline-destinations'] as const,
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

/** The workflows a pipeline can run, each parameter described as a field; asked for only when `enabled`. */
export function useWorkflows(enabled = true) {
    return useQuery({ queryKey: keys.workflows, queryFn: () => unwrap(api.GET('/pipelines/workflows')), enabled })
}

/** The destinations a pipeline can deliver to, each with its settings form. */
export function useDestinations() {
    return useQuery({ queryKey: keys.destinations, queryFn: () => unwrap(api.GET('/pipelines/destinations')) })
}

/** The automation graph every pipeline's diagram is drawn from, asked for once for the page. */
export function useAutomationGraph() {
    return useQuery({ queryKey: keys.graph, queryFn: () => unwrap(api.GET('/automation/graph')) })
}

/**
 * Reloads what a change to a pipeline may have changed: the list, every pipeline with its runs,
 * and the automation graph, which all sit under the list's key.
 */
export function useInvalidatePipelines() {
    const client = useQueryClient()
    return () => client.invalidateQueries({ queryKey: keys.list })
}

/** A pipeline as GET /pipelines/{id} returns it (openapi-fetch reads its tuples as arrays). */
export type Pipeline = NonNullable<ReturnType<typeof usePipeline>['data']>
