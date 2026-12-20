import { readJson, type ReadOptions } from './catalog'
import type { Collection } from './stac'

/** A feature collection's MapLibre style: its sources, with its tiles' address, and its layers. */
export type FeatureStyle = { sources: Record<string, unknown>; layers: unknown[] }

/** The tile property a feature collection's features are identified by: its key `feature_id` column. */
export function featureIdProperty(features: Collection): string | undefined {
    return (features['table:columns'] ?? []).find(
        (column) => column['ogs:represents'] === 'feature_id' && column['ogs:key'],
    )?.name
}

/**
 * A feature collection's published style, with the attribution its licence requires, drawn from
 * its PMTiles archive: a `pmtiles://` source is pointed at the collection's `tiles` asset, so the
 * tiles are read from where the collection was. The map needs the `pmtiles` protocol registered.
 * `styleHref` names the style when the collection has no `style` asset.
 */
export async function readFeatureStyle(
    collection: Collection,
    { styleHref, headers }: ReadOptions & { styleHref?: string } = {},
): Promise<FeatureStyle> {
    const tiles = collection.assets?.tiles?.href
    if (!tiles) {
        throw new Error('This vector dataset has no vector tiles. Refresh it to build them.')
    }
    const href = collection.assets?.style?.href ?? styleHref
    if (!href) {
        throw new Error('This vector dataset has no style.')
    }
    let style: FeatureStyle
    try {
        style = await readJson<FeatureStyle>(href, { headers })
    } catch (error) {
        throw new Error(`Failed to load the style: ${(error as Error).message}`, { cause: error })
    }
    const sources = Object.fromEntries(
        Object.entries(style.sources).map(([id, source]) => {
            const spec = source as { type?: string; url?: string }
            const own = spec.type === 'vector' && spec.url?.startsWith('pmtiles://')
            return [id, own ? { ...spec, url: `pmtiles://${tiles}` } : spec]
        }),
    )
    return { sources, layers: style.layers }
}
