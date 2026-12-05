import { useQuery } from '@tanstack/react-query'
import { api, ApiError, unwrap, type Schemas } from '../../api/client'

// The queries the dataset and schedules pages share, and how they read what the API returns.

// As the route answers it: its versions' bbox reads as a list, where the schema's model has a tuple.
export type Dataset = Awaited<ReturnType<typeof fetchDataset>>
export type Schedule = Schemas['ScheduleView']
export type ScheduleList = Schemas['ScheduleListView']
export type Timing = Schemas['ScheduleTiming']

/**
 * The fields of a dataset template (GET /data-sources/{id}) the dataset page reads. The route
 * answers the template as written, so the schema types it as an open object.
 */
export type Template = {
    id: string
    itemType: Schemas['DatasetItemType']
    name?: string
    ingestable?: boolean
    license?: string | { name?: string; url?: string }
    standard_name?: string
    cell_methods?: string
    temporal_direction?: string
    sync?: { kind?: string; version?: string | { authority?: string; value?: string } }
    display?: { colormap?: unknown; range?: unknown; midpoint?: unknown }
    classes?: { value: number; label: string; color?: string }[]
    produced_by?: string | { workflow?: string }
    provider?: string
    ingest?: { format_hint?: string }
}

function fetchDataset(id: string) {
    return unwrap(api.GET('/datasets/{dataset_id}', { params: { path: { dataset_id: id } } }))
}

export function useDataset(id: string) {
    return useQuery({ queryKey: ['dataset', id], queryFn: () => fetchDataset(id) })
}

/**
 * The template a dataset was made from, or null when it has none: a table a pipeline computes,
 * or a template since removed. A template of another kind under the same id is not this
 * dataset's (a raster data source takes an id a vector one also declares).
 */
export function useTemplate(dataset: Dataset) {
    const id = dataset.source_dataset_id || dataset.dataset_id
    return useQuery({
        queryKey: ['data-source', id],
        queryFn: async () => {
            try {
                return (await unwrap(
                    api.GET('/data-sources/{dataset_id}', { params: { path: { dataset_id: id } } }),
                )) as unknown as Template
            } catch (error) {
                if (error instanceof ApiError && error.status === 404) {
                    return null
                }
                throw error
            }
        },
        select: (template) => (template && template.itemType === dataset.itemType ? template : null),
    })
}

/**
 * A table dataset's size, and whether the map viewer draws it (GET /tables/{id}/summary); null
 * for a table with no rows written yet, and not asked for another kind of dataset.
 */
export function useTableSummary(dataset: Dataset) {
    const id = dataset.dataset_id
    return useQuery({
        queryKey: ['table-summary', id],
        enabled: dataset.itemType === 'table',
        queryFn: async () => {
            try {
                return await unwrap(api.GET('/tables/{dataset_id}/summary', { params: { path: { dataset_id: id } } }))
            } catch (error) {
                if (error instanceof ApiError && error.status === 404) {
                    return null
                }
                throw error
            }
        },
    })
}

export function useSchedules() {
    return useQuery({ queryKey: ['schedules'], queryFn: () => unwrap(api.GET('/schedules')) })
}

/** The licence as a short label: the template's SPDX id or licence name, else the record's. */
export function licenceLabel(dataset: Dataset, template: Template | null): string {
    const declared = template?.license
    const named = typeof declared === 'string' ? declared : declared?.name
    if (named) {
        return named
    }
    // "other" is what a record says when the licence has no SPDX id, including when none was
    // declared at all; shown bare it reads like a licence called "other".
    if (dataset.license === 'other') {
        return dataset.license_url ? 'See licence' : 'Not specified'
    }
    return dataset.license
}

/** The workflow a template says produces it, whichever form `produced_by` takes. */
export function producingWorkflow(template: Template): string | null {
    const produced = template.produced_by
    if (typeof produced === 'string') {
        return produced
    }
    return produced?.workflow ?? null
}

/** `sync.version` as `authority:value`, or as written. */
export function releaseLabel(template: Template | null): string {
    const version = template?.sync?.version
    if (typeof version === 'object' && version?.value) {
        return `${version.authority}:${version.value}`
    }
    return typeof version === 'string' ? version : ''
}

/** The address of a dataset's page in the app. */
export function datasetPath(id: string): string {
    return `/datasets/${encodeURIComponent(id)}`
}
