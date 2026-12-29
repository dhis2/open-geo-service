import { useQuery } from '@tanstack/react-query'
import { api, ApiError, unwrap, type Schemas } from '../../api/client'
import { fetchDataSource, type DataSource, type Licence } from '../dataSources/dataSource'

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

/** The licence and what it requires: the template's, else the record's, which does not say what it requires. */
export function licenceOf(dataset: Dataset, template: Template | null): Licence {
    const declared = template?.license
    const url = declared?.url ?? dataset.license_url ?? null
    if (declared?.label) {
        return { ...declared, url }
    }
    // "other" is what a record says when the licence has no SPDX id, including when none was
    // declared at all; shown bare it reads like a licence called "other".
    if (dataset.license === 'other' && !url) {
        return { label: 'Not specified', url, obligations: [] }
    }
    return { label: dataset.license === 'other' ? 'See licence' : dataset.license, url, obligations: null }
}

/** The address of a dataset's page in the app. */
export function datasetPath(id: string): string {
    return `/datasets/${encodeURIComponent(id)}`
}
