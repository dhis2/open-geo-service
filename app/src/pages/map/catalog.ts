import { ApiError } from '../../api/client'
import { instanceUrl } from '../../app/config'
import { GeoService, isMappableTable, ReadError, type CatalogEntry, type Collection } from 'open-geo-service'

type StacLink = { rel?: string; href?: string }

export async function fetchJson<T>(url: string): Promise<T> {
    const response = await fetch(url, { headers: { Accept: 'application/json' } })
    if (!response.ok) {
        throw new ApiError(response.status, undefined)
    }
    return (await response.json()) as T
}

/**
 * This instance, read through its published catalog, as any other app reads it. The browser's
 * session goes with each request on the instance's own pages, so no headers are needed.
 */
export function geoService(): GeoService {
    return new GeoService(new URL(instanceUrl('/stac/catalog.json'), window.location.href).href)
}

/**
 * Every dataset the map can show, from the STAC catalog GeoService writes (CLIM-2129): the one
 * any other client reads, so the map works from a copy of the catalog too. A table is listed
 * only when its rows can be drawn (`isMappableTable`).
 */
export async function fetchCatalog(): Promise<CatalogEntry[]> {
    const entries = await geoService().datasets()
    const drawable = await Promise.all(entries.map((entry) => entry.kind !== 'table' || drawableTable(entry.href)))
    return entries.filter((_, i) => drawable[i])
}

/**
 * Whether the table at `href` can be drawn. A restricted table counts, as a restricted raster is
 * listed and says so when chosen.
 */
async function drawableTable(href: string): Promise<boolean> {
    try {
        return isMappableTable(await geoService().collection(href))
    } catch (error) {
        return error instanceof ReadError && (error.status === 401 || error.status === 403)
    }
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
            return await geoService().collection(url)
        } catch {
            // Read from GeoService below.
        }
    }
    return fetchInstanceCollection(href)
}

/** The collection as GeoService serves it at `href`, never the bucket's copy. */
export function fetchInstanceCollection(href: string): Promise<Collection> {
    return geoService().collection(href)
}

/**
 * Whether `fileHref` is a file of the collection Open Geo Service serves at `href`, rather than of
 * a copy elsewhere, such as a bucket. Decided by path, not origin: a proxy can serve the bucket on
 * the instance's origin.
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
