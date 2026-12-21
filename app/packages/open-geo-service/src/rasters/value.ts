import { HttpStorage, IcechunkStore } from 'icechunk-js'
import * as zarr from 'zarrita'
import { headersFor, type ReadOptions } from '../catalog.js'
import type { Collection } from '../stac.js'
import type { DimensionState } from './dimensions.js'
import { rasterSource, stepIndices } from './source.js'
import { rasterStyle } from './style.js'

/** A raster's full-resolution array, opened once, and the affine placing its cells. */
export type OpenedRaster = {
    array: zarr.Array<zarr.NumberDataType | zarr.BigintDataType, zarr.Readable>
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
    if (!array.is('number') && !array.is('bigint')) {
        throw new Error(`A value can be read only from a numeric raster; this one holds ${array.dtype}.`)
    }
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
 * The value of the cell holding each `[lon, lat]` at `steps` (as `stepsIn` gives them), in the
 * points' order; null outside the grid, and for a cell without a value (NaN, or the array's fill
 * value). Points in the same chunk share one read of it, so each chunk holding a point is read once.
 */
export async function valuesIn(
    { array, transform }: OpenedRaster,
    points: [number, number][],
    steps: number[],
): Promise<(number | null)[]> {
    const [stepX = 0, , originX = 0, , stepY = 0, originY = 0] = transform
    const [height = 0, width = 0] = array.shape.slice(-2)
    const [chunkRows = height, chunkColumns = width] = array.chunks.slice(-2)
    // The cells to read, grouped by the chunk holding them.
    const byChunk = new Map<string, { row: number; column: number; point: number }[]>()
    points.forEach(([lon, lat], point) => {
        // A point on a cell's edge belongs to the cell after it, whatever the float error in the affine.
        const column = Math.floor((lon - originX) / stepX + 1e-9)
        const row = Math.floor((lat - originY) / stepY + 1e-9)
        if (
            Number.isFinite(column) &&
            Number.isFinite(row) &&
            column >= 0 &&
            row >= 0 &&
            column < width &&
            row < height
        ) {
            const key = `${Math.floor(row / chunkRows)}/${Math.floor(column / chunkColumns)}`
            const cells = byChunk.get(key)
            if (cells) cells.push({ row, column, point })
            else byChunk.set(key, [{ row, column, point }])
        }
    })
    const values: (number | null)[] = points.map(() => null)
    await Promise.all(
        [...byChunk.values()].map(async (cells) => {
            // The box around a chunk's cells lies inside that chunk, so reading it reads the chunk once.
            let top = Infinity
            let left = Infinity
            let bottom = -Infinity
            let right = -Infinity
            for (const { row, column } of cells) {
                top = Math.min(top, row)
                left = Math.min(left, column)
                bottom = Math.max(bottom, row)
                right = Math.max(right, column)
            }
            const box = await zarr.get(array, [...steps, zarr.slice(top, bottom + 1), zarr.slice(left, right + 1)])
            const [rowStride = 0, columnStride = 0] = box.stride.slice(-2)
            for (const { row, column, point } of cells) {
                const value = Number(box.data[(row - top) * rowStride + (column - left) * columnStride])
                values[point] = Number.isNaN(value) || value === Number(array.fillValue) ? null : value
            }
        }),
    )
    return values
}
