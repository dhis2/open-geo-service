import { useQuery } from '@tanstack/react-query'
import { instanceUrl } from '../app/config'
import { ApiError } from './client'

// The STAC catalog is published as files, which the OpenAPI document does not describe; these
// types name only the members the app reads.

export type StacCatalog = { title?: string }

export type StacAsset = { href: string; roles?: string[] }

export type StacCollection = { assets?: Record<string, StacAsset> }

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

/**
 * The address of a published dataset's thumbnail, from its STAC collection (`path`, the
 * dataset's `stac` link). The asset's href is relative to the collection, so it is resolved
 * against the collection's address.
 */
export function useStacThumbnail(path: string | undefined) {
    return useQuery({
        queryKey: ['stac', path, 'thumbnail'],
        enabled: path !== undefined,
        queryFn: async () => {
            const { url, document } = await stacDocument<StacCollection>(path ?? '')
            const asset = Object.values(document.assets ?? {}).find((a) => a.roles?.includes('thumbnail'))
            return asset ? new URL(asset.href, url).href : null
        },
    })
}
