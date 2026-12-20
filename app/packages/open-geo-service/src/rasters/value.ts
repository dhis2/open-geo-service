import { HttpStorage, IcechunkStore } from 'icechunk-js'
import * as zarr from 'zarrita'
import type { ReadOptions } from '../catalog'
import type { Collection } from '../stac'
import type { DimensionState } from './dimensions'
import { rasterSource, stepIndices } from './source'
import { rasterStyle } from './style'

/** A raster's full-resolution array, opened once, and the affine placing its cells. */
export type OpenedRaster = {
    array: zarr.Array<zarr.DataType, zarr.Readable>
    transform: number[]
    fillValue: number | null
}

/**
 * Opens a raster's full-resolution array: the variable itself in a flat store, level `0` of a
 * pyramid. Its GeoZarr `spatial:transform` places the cells.
 */
export async function openRaster(collection: Collection, { headers }: ReadOptions = {}): Promise<OpenedRaster> {
    const { crs, variable, fillValue } = rasterStyle(collection)
    if (crs !== 'EPSG:4326') {
        throw new Error(
            `A value can be read only from a raster stored in longitude and latitude; this one is in ${crs}.`,
        )
    }
    const { repository, branch } = rasterSource(collection)
    const storage = new HttpStorage(repository, { headers: Object.fromEntries(new Headers(headers)) })
    const store = await IcechunkStore.open(storage, { branch })
    const root = await zarr.open(zarr.root(store), { kind: 'group' })
    const level = root.attrs.multiscales ? await zarr.open(root.resolve('0'), { kind: 'group' }) : root
    const transform = level.attrs['spatial:transform']
    if (!Array.isArray(transform)) {
        throw new Error('This raster has no spatial:transform to place its cells.')
    }
    const array = await zarr.open(level.resolve(variable), { kind: 'array' })
    return { array, transform: transform as number[], fillValue }
}

/**
 * The value of the cell holding `[lon, lat]` at the steps chosen on each other axis; null outside
 * the grid, and for a cell without a value (NaN, or the raster's nodata value). Reads one chunk.
 */
export async function valueIn(
    { array, transform, fillValue }: OpenedRaster,
    [lon, lat]: [number, number],
    dimensions: DimensionState[],
): Promise<number | null> {
    const [stepX = 0, , originX = 0, , stepY = 0, originY = 0] = transform
    // A point on a cell's edge belongs to the cell after it, whatever the float error in the affine.
    const column = Math.floor((lon - originX) / stepX + 1e-9)
    const row = Math.floor((lat - originY) / stepY + 1e-9)
    const [height = 0, width = 0] = array.shape.slice(-2)
    if (column < 0 || row < 0 || column >= width || row >= height) {
        return null
    }
    const steps = stepIndices(dimensions)
    const names = array.dimensionNames ?? []
    const others = array.shape.slice(0, -2).map((_, axis) => steps[names[axis] ?? ''] ?? 0)
    const value = Number(await zarr.get(array, [...others, row, column]))
    return Number.isNaN(value) || value === fillValue ? null : value
}
