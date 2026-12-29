import { useQuery } from '@tanstack/react-query'
import { api, ApiError, unwrap, type Schemas } from '../../api/client'
import type { StacCollection, StacLink } from '../../api/stac'

// The queries the dataset and schedules pages share, and how they read what the API returns.

// As the route answers it: its versions' bbox reads as a list, where the schema's model has a tuple.
export type Dataset = Awaited<ReturnType<typeof fetchDataset>>
export type Schedule = Schemas['ScheduleView']
export type ScheduleList = Schemas['ScheduleListView']
export type Timing = Schemas['ScheduleTiming']

export const WEEKDAYS: [Timing['weekday'], string][] = [
    ['mon', 'Monday'],
    ['tue', 'Tuesday'],
    ['wed', 'Wednesday'],
    ['thu', 'Thursday'],
    ['fri', 'Friday'],
    ['sat', 'Saturday'],
    ['sun', 'Sunday'],
]

/** When a schedule checks, in words, such as "Every Monday at 06:00 (UTC)"; null for a custom cron. */
export function scheduleDescription({ timing, timezone }: Pick<Schedule, 'timing' | 'timezone'>): string | null {
    if (!timing) {
        return null
    }
    const at = `at ${timing.check_time} (${timezone})`
    if (timing.frequency === 'weekly') {
        const day = WEEKDAYS.find(([value]) => value === timing.weekday)?.[1] ?? timing.weekday
        return `Every ${day} ${at}`
    }
    return timing.frequency === 'monthly' ? `Day ${timing.month_day} of every month ${at}` : `Every day ${at}`
}

/**
 * The fields of a dataset template (GET /data-sources/{id}) the dataset page reads. The route
 * answers the template as written, so the schema types it as an open object.
 */
export type Template = {
    id: string
    itemType: Schemas['DatasetItemType']
    name?: string
    short_name?: string
    description?: string
    ingestable?: boolean
    license?: { label?: string | null; url?: string | null }
    source?: string
    source_url?: string
    providers?: { name?: string }[]
    units?: string
    resolution?: string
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
        // Its own entry under the data source's key: it caches a missing template as null, which
        // the data source page must not read, and invalidating the data source still refreshes it.
        queryKey: ['data-source', id, 'or-none'],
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

/** A published dataset's STAC collection, by its record's `stac` link; none for an unpublished one. */
export function stacPath(dataset: { links?: { rel: string; href: string }[] | null }): string | undefined {
    return dataset.links?.find((link) => link.rel === 'stac')?.href
}

export function useSchedules() {
    return useQuery({ queryKey: ['schedules'], queryFn: () => unwrap(api.GET('/schedules')) })
}

/** What a dataset is, as its page shows it. */
export type Described = {
    description: string | null
    units: string | null
    shortName: string | null
    resolution: string | null
    release: string | null
    licence: string
    licenceUrl: string | null
    providers: string[]
    source: string | null
    sourceUrl: string | null
}

/**
 * What a dataset is, from one place: a published dataset's STAC collection (`collection`, undefined
 * while it loads), else its template. A computed table that is not published has neither.
 */
export function describe(
    dataset: Dataset,
    template: Template | null,
    collection: StacCollection | undefined,
): Described {
    if (stacPath(dataset)) {
        const licences = (collection?.links ?? []).filter((link) => link.rel === 'license')
        const via = collection?.links?.find((link) => link.rel === 'via')
        const variables = collection?.['cube:variables'] ?? {}
        const variable = dataset.variable ? variables[dataset.variable] : Object.values(variables).find((v) => v.unit)
        return {
            description: collection?.description ?? null,
            units: variable?.unit ?? null,
            shortName: variable?.attrs?.short_name ?? null,
            resolution: variable?.attrs?.resolution ?? null,
            release: collection?.version ?? null,
            licence: collection ? stacLicence(collection.license, licences) : '',
            licenceUrl: licences.length === 1 ? (licences[0]?.href ?? null) : null,
            providers: (collection?.providers ?? []).map((provider) => provider.name),
            source: via?.title ?? null,
            sourceUrl: via?.href ?? null,
        }
    }
    const version = template?.sync?.version
    return {
        description: template?.description ?? null,
        units: template?.units ?? null,
        shortName: template?.short_name ?? null,
        resolution: template?.resolution ?? null,
        release: (typeof version === 'object' ? version.value : version) ?? null,
        licence: template ? template.license?.label || 'Not specified' : '',
        licenceUrl: template?.license?.url ?? null,
        providers: (template?.providers ?? []).flatMap((provider) => (provider.name ? [provider.name] : [])),
        source: template?.source ?? (template?.source_url ? (template.providers?.[0]?.name ?? 'Source') : null),
        sourceUrl: template?.source_url ?? null,
    }
}

/**
 * A STAC licence as a short label. STAC takes one SPDX id or `other`, which, shown bare, reads like
 * a licence called "other": then the licences its links name, as a table computed from several
 * sources has.
 */
function stacLicence(license: string | undefined, links: StacLink[]): string {
    if (license && license !== 'other') {
        return license
    }
    const titles = links.flatMap((link) => (link.title ? [link.title] : []))
    if (titles.length) {
        return titles.join(', ')
    }
    return links.length ? 'See licence' : 'Not specified'
}

/** The address of a dataset's page in the app. */
export function datasetPath(id: string): string {
    return `/datasets/${encodeURIComponent(id)}`
}
