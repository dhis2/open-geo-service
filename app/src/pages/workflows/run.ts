import { useQuery } from '@tanstack/react-query'
import { api, ApiError, unwrap } from '../../api/client'
import { type ParameterField } from '../pipelines/api'

/**
 * Whether a pipeline keeping this workflow's values in a table makes sense: a pipeline can run it
 * (GET /pipelines/workflows lists it), and it does not read a table, which holds its values already.
 */
export function keepsInTable(workflow: { fields: ParameterField[] }): boolean {
    return !workflow.fields.some((f) => f.kind === 'dataset' && f.item_type === 'table')
}

/** The pipeline form, set to keep this workflow's values in a table dataset. */
export function keepPath(workflowId: string): string {
    return `/new-pipeline?workflow=${encodeURIComponent(workflowId)}&destination=table`
}

/**
 * The graph a run of `workflowId` posts to `POST /result`: the workflow node and a `save_result`
 * as CSV. A feature collection bound as `{"from_features": id}`, as a pipeline binds it, is
 * loaded by a `load_features` node, as the server does for a pipeline (`features/bindings.py`).
 */
export function runGraph(workflowId: string, args: Record<string, unknown>): Record<string, unknown> {
    const graph: Record<string, unknown> = {}
    const bound: Record<string, unknown> = {}
    for (const [name, value] of Object.entries(args)) {
        const collection = featureReference(value)
        if (collection === null) {
            bound[name] = value
            continue
        }
        const node = `features_${collection}`
        graph[node] = { process_id: 'load_features', arguments: { id: collection } }
        bound[name] = { from_node: node }
    }
    graph.run = { process_id: workflowId, arguments: bound }
    graph.save = { process_id: 'save_result', arguments: { data: { from_node: 'run' }, format: 'CSV' }, result: true }
    return graph
}

function featureReference(value: unknown): string | null {
    if (typeof value === 'object' && value !== null && 'from_features' in value) {
        return String((value as { from_features: unknown }).from_features)
    }
    return null
}

/** Runs the graph and waits for its CSV; a refusal or a failure is an ApiError with the server's reason. */
export async function runForCsv(graph: Record<string, unknown>): Promise<string> {
    const { data, error, response } = await api.POST('/result', {
        body: { process: { process_graph: graph } },
        parseAs: 'text',
    })
    if (!response.ok) {
        throw new ApiError(response.status, typeof error === 'string' ? parseError(error) : error)
    }
    return data as unknown as string
}

function parseError(text: string): unknown {
    try {
        return JSON.parse(text)
    } catch {
        return { message: text }
    }
}

/** A CSV as its header and rows (RFC 4180: quoted fields may hold commas, quotes and line breaks). */
export function parseCsv(text: string): { columns: string[]; rows: string[][] } {
    const records: string[][] = []
    let record: string[] = []
    let field = ''
    let quoted = false
    for (let i = 0; i < text.length; i++) {
        const c = text[i]
        if (quoted) {
            if (c === '"' && text[i + 1] === '"') {
                field += '"'
                i++
            } else if (c === '"') {
                quoted = false
            } else {
                field += c
            }
        } else if (c === '"') {
            quoted = true
        } else if (c === ',') {
            record.push(field)
            field = ''
        } else if (c === '\n' || c === '\r') {
            if (c === '\r' && text[i + 1] === '\n') i++
            record.push(field)
            records.push(record)
            record = []
            field = ''
        } else {
            field += c
        }
    }
    if (field || record.length) {
        record.push(field)
        records.push(record)
    }
    const [columns = [], ...rows] = records
    return { columns, rows }
}

/** Each feature's display name by its id (GET /features/{id}/names); none until read, or without a collection. */
export function useFeatureNames(collectionId: string | null): Record<string, string> {
    return (
        useQuery({
            queryKey: ['feature-names', collectionId],
            queryFn: () =>
                unwrap(
                    api.GET('/features/{collection_id}/names', {
                        params: { path: { collection_id: collectionId ?? '' } },
                    }),
                ),
            enabled: collectionId !== null,
        }).data?.names ?? {}
    )
}
