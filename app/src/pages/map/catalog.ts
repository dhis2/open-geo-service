import { ApiError } from '../../api/client'
import { instanceUrl } from '../../app/config'
import { columnMeanings, isMappable } from './tables'

// The members of a STAC document the map reads. The catalog is published as files, which the
// OpenAPI document does not describe.

export type StacLink = { rel: string; href?: string; title?: string; type?: string }

export type ClassEntry = { value: number; title?: string; name?: string; description?: string; color_hint?: string }

export type StacAsset = {
    href: string
    type?: string
    roles?: string[]
    'classification:classes'?: ClassEntry[]
}

export type Dimension = {
    type?: string
    values?: (string | number)[]
    extent?: (string | number | null)[]
    step?: string | number | null
    unit?: string
    'ogs:control'?: string
}

export type Render = {
    colormap?: Record<string, string>
    rescale?: [number, number][]
    nodata?: number
    'ogs:variable'?: string
}

export type Collection = {
    id?: string
    title?: string
    description?: string
    license?: string
    keywords?: string[]
    providers?: { name?: string; roles?: string[] }[]
    assets?: Record<string, StacAsset>
    links?: StacLink[]
    renders?: { default?: Render }
    'cube:dimensions'?: Record<string, Dimension>
    'cube:variables'?: Record<string, { unit?: string }>
    'proj:code'?: string
    'table:row_count'?: number
    /** What each column of a table or feature collection holds; `ogs:represents` says what it means. */
    'table:columns'?: {
        name: string
        type?: string
        unit?: string
        'ogs:represents'?: string
        'ogs:key'?: boolean
        /** On the column of each period's first day: the dataset's period type. */
        'ogs:period_type'?: string
    }[]
}

export type Kind = 'raster' | 'vector' | 'table'

/** One dataset the map can show: its id, its title in the catalog, its collection's address and its kind. */
export type CatalogEntry = { id: string; title: string; href: string; kind: Kind }

// The root links one catalog per kind, and a collection's kind is the catalog that lists it.
const CATALOG_KINDS: Record<string, Kind> = { rasters: 'raster', vectors: 'vector', tables: 'table' }

export async function fetchJson<T>(url: string): Promise<T> {
    const response = await fetch(url, { headers: { Accept: 'application/json' } })
    if (!response.ok) {
        throw new ApiError(response.status, undefined)
    }
    return (await response.json()) as T
}

// Every href is resolved against the document it is in: a written catalog names its children
// and files relative to itself.
function childLinks(document: { links?: StacLink[] }, url: string): { href: string; title?: string }[] {
    return (document.links ?? [])
        .filter((link) => link.rel === 'child' && link.href)
        .map((link) => ({ href: new URL(link.href ?? '', url).href, title: link.title }))
}

/**
 * The dataset id of a collection, from its address `.../<id>/collection.json`: the folder a
 * collection is written in. A collection's own `id` also names its kind (`rasters/<id>`).
 */
export function collectionIdFromHref(href: string): string {
    const segments = new URL(href).pathname.split('/').filter(Boolean)
    if (segments.at(-1) === 'collection.json') {
        segments.pop()
    }
    return decodeURIComponent(segments.at(-1) ?? '')
}

/**
 * Every dataset the map can show, from the STAC catalog GeoService writes (CLIM-2129): the one
 * any other client reads, so the map works from a copy of the catalog too. A table is listed
 * only when its rows can be drawn: each names a feature of a collection, a period and a value.
 */
export async function fetchCatalog(): Promise<CatalogEntry[]> {
    const root = new URL(instanceUrl('/stac/catalog.json'), window.location.href).href
    const catalogs = await Promise.all(
        childLinks(await fetchJson(root), root).map(async (link) => {
            const catalog = await fetchJson<{ id?: string; links?: StacLink[] }>(link.href)
            const kind = CATALOG_KINDS[catalog.id ?? '']
            if (!kind) {
                return []
            }
            return childLinks(catalog, link.href).map((child) => {
                const id = collectionIdFromHref(child.href)
                return { id, title: child.title ?? id, href: child.href, kind }
            })
        }),
    )
    const entries = catalogs.flat().filter((entry) => entry.id)
    const drawable = await Promise.all(
        entries.map(async (entry) => entry.kind !== 'table' || (await isMappableTable(entry.href))),
    )
    return entries.filter((_, i) => drawable[i])
}

async function isMappableTable(href: string): Promise<boolean> {
    try {
        return isMappable(columnMeanings(await fetchJson<Collection>(href)))
    } catch (error) {
        // A restricted table is listed, as a restricted raster is, and says so when chosen.
        return error instanceof ApiError && (error.status === 401 || error.status === 403)
    }
}

/** A collection with its assets' and links' hrefs made absolute, against the URL it was read from. */
function withAbsoluteHrefs(collection: Collection, url: string): Collection {
    const absolute = <T extends { href?: string }>(item: T): T =>
        item.href ? { ...item, href: new URL(item.href, url).href } : item
    const assets = Object.fromEntries(
        Object.entries(collection.assets ?? {}).map(([name, asset]) => [name, absolute(asset)]),
    )
    return { ...collection, assets, links: (collection.links ?? []).map(absolute) }
}

/**
 * Where to read a collection: from the bucket while anyone may read the dataset there
 * (`storage.public_url`), so its files, linked relative to it, are read from there too; else
 * from GeoService, at `href`. The dataset's `stac` link says which: it is absolute only when it
 * names the bucket.
 */
async function collectionUrl(datasetId: string, href: string): Promise<string> {
    try {
        const record = await fetchJson<{ links?: StacLink[] }>(
            instanceUrl(`/datasets/${encodeURIComponent(datasetId)}`),
        )
        const link = (record.links ?? []).find((item) => item.rel === 'stac')
        return link?.href && URL.canParse(link.href) ? link.href : href
    } catch {
        return href
    }
}

/**
 * The collection with absolute hrefs, read from the bucket when the dataset is public there,
 * else from GeoService. A bucket that refuses falls back to GeoService: on AWS a new public
 * grant takes about five minutes to apply (instance guide).
 */
export async function fetchCollection(datasetId: string, href: string): Promise<Collection> {
    const url = await collectionUrl(datasetId, href)
    if (url !== href) {
        try {
            return withAbsoluteHrefs(await fetchJson<Collection>(url), url)
        } catch {
            // Read from GeoService below.
        }
    }
    return fetchInstanceCollection(href)
}

/** The collection as GeoService serves it at `href`, never the bucket's copy. */
export async function fetchInstanceCollection(href: string): Promise<Collection> {
    return withAbsoluteHrefs(await fetchJson<Collection>(href), href)
}

/**
 * Whether `fileHref` is a file of the collection GeoService serves at `href`, rather than of a
 * copy elsewhere. Decided by path, not origin: a proxy can serve the bucket on GeoService's origin.
 */
export function isInstanceFile(fileHref: string, href: string): boolean {
    return fileHref.startsWith(new URL('.', href).href)
}

/**
 * Why a dataset a link names is not in the catalog: the dataset's own record tells an
 * unpublished one, which has no `stac` link, from one that does not exist.
 */
export async function missingDatasetMessage(requested: string): Promise<string> {
    let response: Response
    try {
        response = await fetch(instanceUrl(`/datasets/${encodeURIComponent(requested)}`), {
            headers: { Accept: 'application/json' },
        })
    } catch {
        return `Could not check dataset "${requested}"; it is not on the map.`
    }
    if (response.status === 404) {
        return `Dataset "${requested}" was not found.`
    }
    let record: { links?: StacLink[] }
    try {
        if (!response.ok) {
            throw new Error()
        }
        record = (await response.json()) as { links?: StacLink[] }
    } catch {
        return `Could not check dataset "${requested}"; it is not on the map.`
    }
    // A dataset's STAC collection serves its latest published version, and the record offers a
    // `stac` link exactly when there is one, so the link is the test of whether it is published.
    if (!(record.links ?? []).some((link) => link.rel === 'stac')) {
        return `Dataset "${requested}" is not published, so it cannot be shown on the map.`
    }
    return `Dataset "${requested}" cannot be shown on the map.`
}
