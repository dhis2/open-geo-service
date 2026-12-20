import { GeoService } from 'open-geo-service'
import { useQueries, useQuery } from '@tanstack/react-query'
import { instanceUrl } from '../app/config'
import { ApiError } from './client'

// The STAC catalog is published as files, which the OpenAPI document does not describe; these
// types name only the members the app reads.

export type StacCatalog = { title?: string }

export type StacAsset = { href: string; roles?: string[] }

export type StacLink = { rel: string; href: string }

/** A provider, with the processing extension's fields this instance writes on its `processor` entry. */
export type StacProvider = {
    roles?: string[]
    'processing:lineage'?: string
    'processing:expression'?: { format: string; expression: unknown }
}

/**
 * This instance, read through its published catalog as any other app reads it. On the
 * instance's own pages the browser's session goes with each request, so no headers are needed.
 */
export function geoService(): GeoService {
    return new GeoService(new URL(instanceUrl('/stac/catalog.json'), window.location.href).href)
}

export type StacCollection = {
    assets?: Record<string, StacAsset>
    links?: StacLink[]
    providers?: StacProvider[]
    renders?: Record<string, unknown>
    'table:row_count'?: number
}

/**
 * This instance, read through its published catalog as any other app reads it. On the
 * instance's own pages the browser's session goes with each request, so no headers are needed.
 */
export function geoService(): GeoService {
    return new GeoService(new URL(instanceUrl('/stac/catalog.json'), window.location.href).href)
}

/** A STAC document by its address on the instance (`/stac/catalog.json`), and that address. */
async function stacDocument<T>(path: string): Promise<{ url: string; document: T }> {
    const url = new URL(instanceUrl(path), window.location.origin).href
    const response = await fetch(url, { headers: { Accept: 'application/json' } })
    if (!response.ok) {
        throw new ApiError(response.status, null)
    }
    return { url, document: (await response.json()) as T }
}

/** The root catalog, whose title is the instance's name. */
export function useCatalog() {
    return useQuery({
        queryKey: ['stac', '/stac/catalog.json'],
        queryFn: async () => (await stacDocument<StacCatalog>('/stac/catalog.json')).document,
        staleTime: Infinity,
    })
}

/** A published dataset's STAC collection, by the dataset's `stac` link, with its address. */
function collectionQuery(path: string | undefined) {
    return {
        queryKey: ['stac', path],
        enabled: path !== undefined,
        queryFn: () => stacDocument<StacCollection>(path ?? ''),
    }
}

/** A published dataset's STAC collection (`path`, the dataset's `stac` link). */
export function useStacCollection(path: string | undefined) {
    return useQuery({ ...collectionQuery(path), select: ({ document }) => document })
}

/**
 * A published dataset's STAC collection with its assets' and links' hrefs absolute, so its files
 * can be read where the collection names them.
 */
export function useStacCollectionFiles(path: string | undefined) {
    return useQuery({
        queryKey: ['stac-files', path],
        enabled: path !== undefined,
        queryFn: () => geoService().collection(new URL(instanceUrl(path ?? ''), window.location.origin).href),
    })
}

/**
 * The address of a published dataset's thumbnail, from its STAC collection. The asset's href is
 * relative to the collection, so it is resolved against the collection's address.
 */
export function useStacThumbnail(path: string | undefined) {
    return useQuery({
        ...collectionQuery(path),
        select: ({ url, document }) => {
            const asset = Object.values(document.assets ?? {}).find((a) => a.roles?.includes('thumbnail'))
            return asset ? new URL(asset.href, url).href : null
        },
    })
}

/**
 * How a published dataset was computed, from its STAC collection's `processor` provider: the
 * lineage sentence and the openEO process the job ran. Each is null when the collection has none.
 */
export function useStacProcessing(path: string | undefined) {
    return useQuery({
        ...collectionQuery(path),
        select: ({ document }) => {
            const processor = document.providers?.find((provider) => provider.roles?.includes('processor'))
            const expression = processor?.['processing:expression']
            return {
                lineage: processor?.['processing:lineage'] ?? null,
                process: expression?.format === 'openeo' ? expression.expression : null,
            }
        },
    })
}

/**
 * Which of the collections at `paths` are derived from the one at `path`: their `derived_from`
 * links, resolved against their own address, name it. One flag per path, in order.
 */
export function useDerivedFrom(path: string | undefined, paths: string[]): boolean[] {
    const source = path && collectionKey(new URL(instanceUrl(path), window.location.origin).href)
    return useQueries({
        queries: paths.map((candidate) => ({
            ...collectionQuery(source ? candidate : undefined),
            select: ({ url, document }: { url: string; document: StacCollection }) =>
                (document.links ?? []).some(
                    (link) => link.rel === 'derived_from' && collectionKey(new URL(link.href, url).href) === source,
                ),
        })),
        combine: (results) => results.map((result) => result.data === true),
    })
}

/**
 * A collection's `{kind}/{id}`, from the end of its address. The same collection is at
 * `/stac/{kind}/{id}/collection.json` on the instance and `{kind}/{id}/collection.json` in the
 * bucket, and a dataset's link and another's `derived_from` can each name either.
 */
function collectionKey(url: string): string {
    return new URL(url).pathname.split('/').slice(-3, -1).map(decodeURIComponent).join('/')
}
