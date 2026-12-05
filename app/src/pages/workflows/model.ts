import { useQuery } from '@tanstack/react-query'
import { api, unwrap, type Schemas } from '../../api/client'

// The area's queries and how it words what they return.

export type Workflow = Schemas['WorkflowRecord']

/** An openEO process description, as GET /processes lists it (the route is untyped). */
export type Process = {
    id: string
    summary?: string
    description?: string
    categories?: string[]
    parameters?: Parameter[]
    returns?: { description?: string; schema?: unknown }
    links?: { href?: string; title?: string; rel?: string }[]
    experimental?: boolean
    deprecated?: boolean
    'ogs:origin'?: Origin
}

export type Parameter = {
    name?: string
    description?: string
    optional?: boolean
    default?: unknown
    schema?: unknown
}

export type Origin = 'geoservice' | 'xclim' | 'earthkit' | 'core'

/** The origins in the order the catalogue lists them: what is specific to GeoService first. */
export const ORIGINS: Record<Origin, string> = {
    geoservice: 'Open Geo Service',
    xclim: 'Climate indicators (xclim)',
    earthkit: 'Meteorology (earthkit)',
    core: 'openEO core',
}

export function originOf(process: Process): Origin {
    return process['ogs:origin'] ?? 'core'
}

export function useWorkflows() {
    return useQuery({ queryKey: ['process_graphs'], queryFn: () => unwrap(api.GET('/process_graphs')) })
}

export function useWorkflow(id: string) {
    return useQuery({
        queryKey: ['process_graphs', id],
        queryFn: () =>
            unwrap(api.GET('/process_graphs/{process_graph_id}', { params: { path: { process_graph_id: id } } })),
    })
}

/** A derived dataset's recipe: what runs to compute it, and the dataset whose updates run it again. */
export type Recipe = { output: string; workflow: string; arguments: Record<string, unknown>; input: string | null }

/**
 * The recipes the data sources declare: a `produced_by` with arguments, read as the server reads
 * it (`data_registry/recipes.py`). `refresh_on` names the argument that holds the input.
 */
export function recipesOf(sources: Record<string, unknown>[]): Recipe[] {
    return sources.flatMap((source) => {
        const produced = source.produced_by
        if (typeof produced !== 'object' || produced === null || !('workflow' in produced)) {
            return []
        }
        const {
            workflow,
            arguments: given,
            refresh_on,
        } = produced as {
            workflow: string
            arguments?: Record<string, unknown>
            refresh_on?: string | null
        }
        const args = given ?? {}
        const input = refresh_on ? String(args[refresh_on]) : null
        return [{ output: String(source.id), workflow, arguments: args, input }]
    })
}

export function useProcesses() {
    return useQuery({
        queryKey: ['processes'],
        queryFn: async () => (await unwrap(api.GET('/processes'))) as { processes: Process[] },
        staleTime: Infinity,
    })
}

export function useProcess(id: string) {
    return useQuery({
        queryKey: ['processes', id],
        queryFn: async () =>
            (await unwrap(api.GET('/processes/{process_id}', { params: { path: { process_id: id } } }))) as Process,
        staleTime: Infinity,
    })
}

const TITLE_WORDS: Record<string, string> = { chap: 'CHAP', csv: 'CSV', dhis2: 'DHIS2', json: 'JSON' }

/** `aggregate_to_chap_csv` as "Aggregate to CHAP CSV": workflows declare no title of their own. */
export function workflowTitle(id: string): string {
    const [first = '', ...rest] = id.split('_').map((word) => TITLE_WORDS[word] ?? word)
    return [first.charAt(0).toUpperCase() + first.slice(1), ...rest].join(' ')
}

export type Result = { kind: 'publish' | 'export' | 'other'; label: string }

const RESULT_FORMATS: Record<string, Result> = {
    zarr: { kind: 'publish', label: 'Publishes a dataset' },
    geozarr: { kind: 'publish', label: 'Publishes a dataset' },
    chapcsv: { kind: 'export', label: 'Exports CHAP CSV' },
    dhis2json: { kind: 'export', label: 'Exports DHIS2 JSON' },
}

/** What the workflow's `save_result` nodes produce. */
export function workflowResults(workflow: Workflow): Result[] {
    const results = new Map<string, Result>()
    for (const node of Object.values(workflow.process_graph ?? {})) {
        if (!isObject(node) || node.process_id !== 'save_result') {
            continue
        }
        const args = isObject(node.arguments) ? node.arguments : {}
        const format = typeof args.format === 'string' ? args.format : ''
        const result = RESULT_FORMATS[format.toLowerCase()] ?? {
            kind: 'other',
            label: format ? `Returns ${format}` : 'Returns a result',
        }
        results.set(result.label, result)
    }
    return [...results.values()]
}

/** Whether a process graph calls `processId`, including inside callbacks. */
export function usesProcess(graph: unknown, processId: string): boolean {
    if (Array.isArray(graph)) {
        return graph.some((value) => usesProcess(value, processId))
    }
    if (isObject(graph)) {
        return graph.process_id === processId || Object.values(graph).some((value) => usesProcess(value, processId))
    }
    return false
}

/** A raster data source a workflow produces rather than one fetched from upstream. */
export type Output = { id: string; name: string; workflow: string | null }

/**
 * The workflow outputs among the data sources: rasters with no ingestion plugin. A plugin that
 * cannot be loaded leaves `ingestable` false with a reason; that one is still fetched, not produced.
 */
export function workflowOutputs(sources: Record<string, unknown>[]): Output[] {
    return sources
        .filter((s) => s.itemType === 'coverage' && !s.ingestable && !s.ingestion_error)
        .map((s) => ({
            id: String(s.id),
            name: typeof s.name === 'string' && s.name ? s.name : String(s.id),
            workflow: producingWorkflow(s.produced_by),
        }))
        .sort((a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase()))
}

/** A template's `produced_by`: a workflow id, or a recipe naming one. */
function producingWorkflow(producedBy: unknown): string | null {
    if (typeof producedBy === 'string') {
        return producedBy
    }
    if (isObject(producedBy) && typeof producedBy.workflow === 'string') {
        return producedBy.workflow
    }
    return null
}

/** A short label for a parameter's schema: its type or subtype, or its allowed values. */
export function parameterType(schema: unknown): string {
    const labels = (Array.isArray(schema) ? schema : [schema]).map((item) => {
        const s = isObject(item) ? item : {}
        if (Array.isArray(s.enum)) {
            return s.enum.map(String).join(' | ')
        }
        const type = s.subtype ?? s.type ?? ''
        return Array.isArray(type) ? type.join(' or ') : String(type)
    })
    return [...new Set(labels.filter(Boolean))].join(' or ')
}

function isObject(value: unknown): value is Record<string, unknown> {
    return typeof value === 'object' && value !== null && !Array.isArray(value)
}
