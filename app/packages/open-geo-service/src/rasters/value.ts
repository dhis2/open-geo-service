import { HttpStorage, IcechunkStore } from 'icechunk-js'
import * as zarr from 'zarrita'
import { headersFor, type ReadOptions } from '../catalog.js'
import type { Collection } from '../stac.js'
import type { DimensionState } from './dimensions.js'
import { rasterSource, stepIndices } from './source.js'
import { rasterStyle } from './style.js'

/** A raster's full-resolution array, opened once, and the affine placing its cells. */
export type OpenedRaster = {
    array: zarr.Array<zarr.DataType, zarr.Readable>
    transform: number[]
}

/**
 * Opens a raster's full-resolution array: the variable itself in a flat store, level `0` of a
 * pyramid. Its GeoZarr `spatial:transform` places the cells.
 */
export async function openRaster(collection: Collection, options?: ReadOptions): Promise<OpenedRaster> {
    const { crs, variable } = rasterStyle(collection)
    if (crs !== 'EPSG:4326') {
        throw new Error(
            `A value can be read only from a raster stored in longitude and latitude; this one is in ${crs}.`,
        )
    }
    const { repository, branch } = rasterSource(collection)
    const storage = new HttpStorage(repository, { headers: headersFor(repository, options) })
    const store = await IcechunkStore.open(storage, { branch })
    const root = await zarr.open(zarr.root(store), { kind: 'group' })
    const level = root.attrs.multiscales ? await zarr.open(root.resolve('0'), { kind: 'group' }) : root
    const transform = level.attrs['spatial:transform']
    if (!Array.isArray(transform)) {
        throw new Error('This raster has no spatial:transform to place its cells.')
    }
    const array = await zarr.open(level.resolve(variable), { kind: 'array' })
    return { array, transform: transform as number[] }
}

/**
 * The index on each axis before the two spatial ones, from the steps chosen in `dimensions`; the
 * last step of an axis none is chosen on. Null when a step lies beyond the array, as one added
 * since it was opened does.
 */
export function stepsIn({ array }: OpenedRaster, dimensions: DimensionState[]): number[] | null {
    const chosen = stepIndices(dimensions)
    const names = array.dimensionNames ?? []
    const steps = array.shape.slice(0, -2).map((size, axis) => chosen[names[axis] ?? ''] ?? size - 1)
    return steps.every((step, axis) => step < (array.shape[axis] ?? 0)) ? steps : null
}

/**
 * The value of the cell holding `[lon, lat]` at `steps` (as `stepsIn` gives them); null outside
 * the grid, and for a cell without a value (NaN, or the array's fill value). Reads one chunk.
 */
export async function valueIn(
    { array, transform }: OpenedRaster,
    [lon, lat]: [number, number],
    steps: number[],
): Promise<number | null> {
    const [stepX = 0, , originX = 0, , stepY = 0, originY = 0] = transform
    // A point on a cell's edge belongs to the cell after it, whatever the float error in the affine.
    const column = Math.floor((lon - originX) / stepX + 1e-9)
    const row = Math.floor((lat - originY) / stepY + 1e-9)
    const [height = 0, width = 0] = array.shape.slice(-2)
    if (
        !Number.isFinite(column) ||
        !Number.isFinite(row) ||
        column < 0 ||
        row < 0 ||
        column >= width ||
        row >= height
    ) {
        return null
    }
    const value = Number(await zarr.get(array, [...steps, row, column]))
    return Number.isNaN(value) || value === Number(array.fillValue) ? null : value
}
