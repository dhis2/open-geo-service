import type { CatalogEntry, Collection, Kind, StacLink } from './stac'

// Reading the STAC catalog GeoService publishes, and finding a collection's files.

/**
 * How to read a restricted dataset: `headers` go with every request, such as the
 * `Authorization: Bearer <token>` an app signed in to GeoService holds. Without them, a request
 * carries what the browser sends on its own, such as GeoService's session cookie on its own pages.
 */
export type ReadOptions = { headers?: HeadersInit }

/** What a collection needs for its files to be found: its assets and links, by href. */
export type WithFiles = {
    assets?: Record<string, { href?: string }>
    links?: { href?: string }[]
}

/** A file or document that could not be read: `status` is the HTTP status the server answered. */
export class ReadError extends Error {
    readonly status: number

    constructor(status: number) {
        super(`The server answered ${status}`)
        this.status = status
    }
}

/** A collection with its assets' and links' hrefs made absolute, against the URL it was read from. */
function withAbsoluteHrefs<T extends WithFiles>(collection: T, url: string): T {
    const absolute = <I extends { href?: string }>(item: I): I =>
        item.href ? { ...item, href: new URL(item.href, url).href } : item
    const assets = Object.fromEntries(
        Object.entries(collection.assets ?? {}).map(([name, asset]) => [name, absolute(asset)]),
    )
    return { ...collection, assets, links: (collection.links ?? []).map(absolute) }
}

/** The JSON document at `url`; ReadError when the server refuses. */
export async function readJson<T>(url: string, { headers }: ReadOptions = {}): Promise<T> {
    const response = await fetch(url, {
        headers: { Accept: 'application/json', ...Object.fromEntries(new Headers(headers)) },
    })
    if (!response.ok) {
        throw new ReadError(response.status)
    }
    return (await response.json()) as T
}

/**
 * The STAC collection at `url`, such as a catalog entry's `href`, with its assets' and links'
 * hrefs made absolute; ReadError when the server refuses.
 */
export async function readCollection<T extends WithFiles>(url: string, options?: ReadOptions): Promise<T> {
    return withAbsoluteHrefs(await readJson<T>(url, options), url)
}

// The root links one catalog per kind, and a collection's kind is the catalog that lists it.
const CATALOG_KINDS: Record<string, Kind> = { rasters: 'raster', vectors: 'vector', tables: 'table' }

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
function collectionIdFromHref(href: string): string {
    const segments = new URL(href).pathname.split('/').filter(Boolean)
    if (segments.at(-1) === 'collection.json') {
        segments.pop()
    }
    return decodeURIComponent(segments.at(-1) ?? '')
}

/**
 * Where an instance's catalog is: `address` itself when it names a JSON document (a catalog, or a
 * copy of one in a bucket), else `stac/catalog.json` under it, an instance's address.
 */
function catalogUrl(address: string): string {
    const url = new URL(address, globalThis.location?.href)
    if (url.pathname.endsWith('.json')) {
        return url.href
    }
    return new URL('stac/catalog.json', url.href.endsWith('/') ? url.href : `${url.href}/`).href
}

/**
 * Every published dataset, from the catalog of the instance at `address`
 * (`https://example.org/geoservice`), or from the catalog `address` names, such as a copy in a
 * bucket; ReadError when the root or a kind's catalog refuses.
 */
export async function readCatalog(address: string, options?: ReadOptions): Promise<CatalogEntry[]> {
    const root = catalogUrl(address)
    const catalogs = await Promise.all(
        childLinks(await readJson(root, options), root).map(async (link) => {
            const catalog = await readJson<{ id?: string; links?: StacLink[] }>(link.href, options)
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
    return catalogs.flat().filter((entry) => entry.id)
}

/**
 * One published dataset's STAC collection, with absolute hrefs, found by its id in the catalog at
 * `address` (as `readCatalog` takes it); an Error when the catalog does not list it.
 */
export async function readDataset(address: string, id: string, options?: ReadOptions): Promise<Collection> {
    const entry = (await readCatalog(address, options)).find((item) => item.id === id)
    if (!entry) {
        throw new Error(`The catalog lists no published dataset "${id}".`)
    }
    return readCollection<Collection>(entry.href, options)
}
