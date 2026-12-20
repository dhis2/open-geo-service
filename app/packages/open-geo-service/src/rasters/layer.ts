import type { Collection } from '../stac'
import { selectorOf, type DimensionState } from './dimensions'
import { rasterStyle, type RasterStyle } from './style'

/** What drawing a raster takes: the Icechunk repository and branch to open, and zarr-layer's options. */
export type RasterLayer = {
    repository: string
    /** `main` is what GeoService serves; `ingest` can hold a sync in progress. */
    branch: string
    options: {
        variable: string
        clim: [number, number]
        colormap: string[]
        selector: ReturnType<typeof selectorOf>
        zarrVersion: 3
        fillValue?: number
        crs: string
    }
    style: RasterStyle
}

/**
 * How to draw a raster collection at the steps chosen, as `@carbonplan/zarr-layer` takes it. No
 * bounds: the store carries its own placement in the GeoZarr `spatial:*` attributes, which
 * zarr-layer reads. Throws when the collection has no Icechunk repository.
 */
export function rasterLayer(collection: Collection, states: DimensionState[]): RasterLayer {
    const repository = collection.assets?.icechunk?.href
    if (!repository) {
        throw new Error('No Icechunk asset found in this collection.')
    }
    const style = rasterStyle(collection)
    return {
        repository,
        branch: 'main',
        options: {
            variable: style.variable,
            clim: style.clim,
            colormap: style.colormap,
            selector: selectorOf(states),
            zarrVersion: 3,
            ...(style.fillValue !== null && { fillValue: style.fillValue }),
            crs: style.crs,
        },
        style,
    }
}
