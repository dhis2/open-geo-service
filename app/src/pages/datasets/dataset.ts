import { useQuery } from '@tanstack/react-query'
import { api, ApiError, unwrap, type Schemas } from '../../api/client'
import type { StacCollection } from '../../api/stac'
import { fetchDataSource, releaseLabel, type DataSource, type Licence } from './dataSource'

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

/** A dataset template (GET /data-sources/{id}), as the pages read it. */
export type Template = DataSource

function fetchDataset(id: string) {
    return unwrap(api.GET('/datasets/{dataset_id}', { params: { path: { dataset_id: id } } }))
}

/** The dataset, or null when this instance does not hold it (yet), which its page then offers to add. */
export function useDataset(id: string) {
    return useQuery({ queryKey: ['dataset', id], queryFn: () => orNull(fetchDataset(id)) })
}

/** What the request answers, or null for a 404. */
async function orNull<T>(request: Promise<T>): Promise<T | null> {
    try {
        return await request
    } catch (error) {
        if (error instanceof ApiError && error.status === 404) {
            return null
        }
        throw error
    }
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
        // `useDataSource` must not read, and invalidating the data source still refreshes it.
        queryKey: ['data-source', id, 'or-none'],
        queryFn: () => orNull(fetchDataSource(id)),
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
    /** Null while the collection that says it loads, and when nothing says it. */
    licence: Licence | null
    /** The credit to give. */
    attribution: string | null
    providers: { name?: string; url?: string }[]
    source: string | null
    sourceUrl: string | null
}

/**
 * What a dataset is, from one place: a published dataset's STAC collection (`collection`, undefined
 * while it loads), else its template. A computed table that is not published has neither. Only what
 * the licence requires is always the template's, since STAC has no field for it, and the credit of a
 * table, whose collection has none.
 */
export function describe(
    dataset: Dataset,
    template: Template | null,
    collection: StacCollection | undefined,
): Described {
    if (stacPath(dataset)) {
        const via = collection?.links?.find((link) => link.rel === 'via')
        const variables = collection?.['cube:variables'] ?? {}
        const variable = dataset.variable ? variables[dataset.variable] : Object.values(variables).find((v) => v.unit)
        return {
            description: collection?.description ?? null,
            units: variable?.unit ?? null,
            shortName: variable?.attrs?.short_name ?? null,
            resolution: variable?.attrs?.resolution ?? null,
            release: collection?.version ?? null,
            licence: collection ? stacLicence(collection, template) : null,
            attribution: collection?.['sci:citation'] ?? template?.attribution ?? null,
            // The host is this instance, not where the data came from.
            providers: (collection?.providers ?? []).filter((provider) => !provider.roles?.includes('host')),
            source: via?.title ?? null,
            sourceUrl: via?.href ?? null,
        }
    }
    return {
        description: template?.description ?? null,
        units: template?.units ?? null,
        shortName: template?.short_name ?? null,
        resolution: template?.resolution ?? null,
        release: releaseLabel(template) || null,
        licence: template && (template.license?.label ? template.license : NO_LICENCE),
        attribution: template?.attribution ?? null,
        providers: template?.providers ?? [],
        source: template?.source ?? (template?.source_url ? (template.providers?.[0]?.name ?? 'Source') : null),
        sourceUrl: template?.source_url ?? null,
    }
}

const NO_LICENCE: Licence = { label: 'Not specified', url: null, obligations: [] }

/**
 * A STAC licence with a short label. STAC takes one SPDX id or `other`, which, shown bare, reads like
 * a licence called "other": then the licences its links name, as a table computed from several
 * sources has.
 */
function stacLicence({ license, links = [] }: StacCollection, template: Template | null): Licence {
    const named = links.filter((link) => link.rel === 'license')
    const titles = named.flatMap((link) => (link.title ? [link.title] : []))
    const label = license && license !== 'other' ? license : titles.join(', ')
    if (!label && named.length === 0) {
        return NO_LICENCE
    }
    return {
        label: label || 'See licence',
        url: named.length === 1 ? (named[0]?.href ?? null) : null,
        obligations: template?.license?.obligations ?? null,
    }
}

/** The address of a dataset's page in the app. */
export function datasetPath(id: string): string {
    return `/datasets/${encodeURIComponent(id)}`
}
