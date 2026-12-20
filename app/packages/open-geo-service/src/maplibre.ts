// What drawing with MapLibre GL takes: its expressions, its style, and the options of
// `@carbonplan/zarr-layer`, a MapLibre custom layer. Everything else in the package is the same
// for any map library.
import type { ExpressionSpecification } from 'maplibre-gl'
import { styleAsset } from './assets.js'
import { readJson } from './catalog.js'
import type { GeoService } from './client.js'
import { featureTiles } from './features.js'
import type { DimensionState } from './rasters/dimensions.js'
import { rasterStyle } from './rasters/style.js'
import type { Collection } from './stac.js'

/**
 * A MapLibre expression giving each feature the colour of its value, matched on the tiles'
 * identifier property (`featureIdProperty`), and `fallback` to a feature without one.
 */
export function colorExpression(
    idProperty: string,
    values: Map<string, number>,
    color: (value: number) => string,
    fallback: string,
): ExpressionSpecification | string {
    if (values.size === 0) {
        return fallback
    }
    const pairs = [...values].flatMap(([id, value]) => [id, color(value)])
    return ['match', ['to-string', ['get', idProperty]], ...pairs, fallback] as ExpressionSpecification
}

/** A feature collection's MapLibre style: its sources, with its tiles' address, and its layers. */
export type FeatureStyle = { sources: Record<string, unknown>; layers: unknown[] }

/**
 * A feature collection's published style, with the attribution its licence requires, drawn from
 * its PMTiles archive: a `pmtiles://` source is pointed at the collection's `tiles` asset, so the
 * tiles are read from where the collection was. The map needs the `pmtiles` protocol registered.
 * `styleHref` names the style when the collection has no `style` asset. Read with the headers `service` sends to `href`.
 */
export async function readFeatureStyle(
    service: GeoService,
    collection: Collection,
    { styleHref }: { styleHref?: string } = {},
): Promise<FeatureStyle> {
    const tiles = featureTiles(collection)
    if (!tiles) {
        throw new Error('This vector dataset has no vector tiles. Refresh it to build them.')
    }
    const href = styleAsset(collection)?.href ?? styleHref
    if (!href) {
        throw new Error('This vector dataset has no style.')
    }
    let style: FeatureStyle
    try {
        style = await readJson<FeatureStyle>(href, { headers: service.headersFor(href) })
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

/**
 * The selector that pins every axis to its chosen step, by index, as zarr-layer takes it. It
 * resolves a bare value against the axis's coordinates first, and a CF time axis holds raw
 * offsets that never match a step (CLIM-1003), so the index is given outright.
 */
export function selectorOf(states: DimensionState[]): Record<string, { selected: number; type: 'index' }> {
    return Object.fromEntries(states.map((state) => [state.key, { selected: state.index, type: 'index' as const }]))
}

/**
 * `@carbonplan/zarr-layer`'s options for a raster at the steps chosen; open the store with
 * `rasterSource`. No bounds: the store carries its own placement in the GeoZarr `spatial:*`
 * attributes, which zarr-layer reads.
 */
export function zarrLayerOptions(collection: Collection, states: DimensionState[]) {
    const style = rasterStyle(collection)
    return {
        variable: style.variable,
        clim: style.clim,
        colormap: style.colormap,
        selector: selectorOf(states),
        zarrVersion: 3 as const,
        ...(style.fillValue !== null && { fillValue: style.fillValue }),
        crs: style.crs,
    }
}
