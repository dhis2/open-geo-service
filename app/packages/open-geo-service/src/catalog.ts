import { kindOf } from './assets.js'
import type { CatalogEntry, Collection, Kind, StacLink } from './stac.js'

// Reading the STAC catalog GeoService publishes, and finding a collection's files.

/**
 * How to read a restricted dataset: `headers` go with every request to `origin` (to every request
 * when no origin is given), such as the `Authorization: Bearer <token>` an app signed in to
 * GeoService holds, and never to the other hosts a catalog names, such as a bucket holding its
 * public files. Without them, a request
 * carries what the browser sends on its own, such as GeoService's session cookie on its own pages.
 */
export type ReadOptions = { headers?: HeadersInit; origin?: string }

/** The headers to send with a request to `url`: none when it is not on `origin`. */
export function headersFor(url: string, { headers, origin }: ReadOptions = {}): Record<string, string> {
    if (!headers || (origin !== undefined && new URL(url).origin !== origin)) {
        return {}
    }
    return Object.fromEntries(new Headers(headers))
}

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
export async function readJson<T>(url: string, options?: ReadOptions): Promise<T> {
    const response = await fetch(url, { headers: { Accept: 'application/json', ...headersFor(url, options) } })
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

// A catalog that names a kind, as Open Geo Service's `rasters`, `vectors` and `tables` catalogs do,
// gives it to every collection it lists, so they need not be read to be listed.
const CATALOG_KINDS: Record<string, Kind> = { rasters: 'raster', vectors: 'vector', tables: 'table' }

// Every href is resolved against the document it is in: a written catalog names its children
// and files relative to itself.
function childLinks(document: { links?: StacLink[] }, url: string): { href: string; title?: string }[] {
    return (document.links ?? [])
        .filter((link) => link.rel === 'child' && link.href)
        .map((link) => ({ href: new URL(link.href ?? '', url).href, title: link.title }))
}

type CatalogDocument = { type?: string; id?: string; links?: StacLink[] }

/**
 * The dataset id of a collection, from its address `.../<id>/collection.json`, absolute or
 * relative: the folder a collection is written in. An Open Geo Service collection's own `id` also
 * names its kind (`rasters/<id>`).
 */
export function collectionIdFromHref(href: string): string {
    const segments = new URL(href, 'file:///').pathname.split('/').filter(Boolean)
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
 * Every dataset in the catalog at `address` (as `catalogUrl` finds it) and the catalogs under it:
 * an Open Geo Service instance's, or any Portolan or STAC catalog, such as a copy in a bucket.
 * A collection's kind is the one its catalog names, else read from its files (`kindOf`); one that
 * cannot be read, or holds nothing these functions read, is left out. ReadError when a catalog
 * refuses.
 */
export async function readCatalog(address: string, options?: ReadOptions): Promise<CatalogEntry[]> {
    const seen = new Set<string>()
    const entry = (href: string, title: string | undefined, kind: Kind): CatalogEntry => {
        const id = collectionIdFromHref(href)
        return { id, title: title ?? id, href, kind }
    }
    const walk = async (url: string, document: CatalogDocument, named?: Kind): Promise<CatalogEntry[]> => {
        const kind = CATALOG_KINDS[document.id ?? ''] ?? named
        const children = await Promise.all(
            childLinks(document, url).map(async (child): Promise<CatalogEntry[]> => {
                if (seen.has(child.href)) {
                    return []
                }
                seen.add(child.href)
                // A collection is named collection.json, so one in a kind's catalog is listed unread.
                if (kind && child.href.endsWith('/collection.json')) {
                    return [entry(child.href, child.title, kind)]
                }
                const read = await readJson<CatalogDocument & Collection>(child.href, options).catch(
                    (error: unknown) => {
                        if (child.href.endsWith('/collection.json')) {
                            return null
                        }
                        throw error
                    },
                )
                if (!read) {
                    return []
                }
                if (read.type !== 'Collection') {
                    return walk(child.href, read, kind)
                }
                const found = kind ?? kindOf(read)
                return found ? [entry(child.href, child.title ?? read.title, found)] : []
            }),
        )
        return children.flat()
    }
    const root = catalogUrl(address)
    seen.add(root)
    return (await walk(root, await readJson<CatalogDocument>(root, options))).filter((item) => item.id)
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

// A linked collection the server refuses: one the reader may not open, or that is gone.
const REFUSED = new Set([401, 403, 404])

/**
 * The collections of one kind a collection links to by `rel`, such as the tables computed from a
 * raster (`source_for`) or the rasters a table was computed from (`derived_from`). One the server
 * refuses, such as a restricted dataset the reader may not open, is left out; any other failure
 * throws.
 */
export async function readLinked(
    collection: Collection,
    rel: string,
    kind: Kind,
    options?: ReadOptions,
): Promise<Collection[]> {
    const links = (collection.links ?? []).filter((link) => link.rel === rel && link.href)
    const read = await Promise.all(
        links.map((link) =>
            readCollection<Collection>(link.href ?? '', options).catch((error: unknown) => {
                if (error instanceof ReadError && REFUSED.has(error.status)) {
                    return null
                }
                throw error
            }),
        ),
    )
    return read.filter((linked): linked is Collection => linked !== null && kindOf(linked) === kind)
}
