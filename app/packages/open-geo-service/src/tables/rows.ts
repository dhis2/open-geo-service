import { parquetReadObjects } from 'hyparquet'
import { compressors } from 'hyparquet-compressors'
import { parquetAsset } from '../assets.js'
import { headersFor, ReadError, type ReadOptions } from '../catalog.js'
import type { Collection } from '../stac.js'
import { columnMeanings, type Cell, type Row, type WithColumns } from './columns.js'
import { featureCollection, type FeatureCollection } from './export.js'
import { isGeometry } from './geometry.js'
import { periodLabel } from './periods.js'

/**
 * The rows of a table's or feature collection's Parquet file, read whole.
 * Dates read as ISO days and times as ISO instants, a geometry as GeoJSON, and big integers as
 * numbers. Where the collection names a period type, each row gets its period's name as `period`
 * (`2026-01`, `2026-W01`), as Open Geo Service names it. The collection's hrefs are absolute, as
 * `readDataset` and `readCollection` give them.
 */
export async function readRows(collection: Collection, options?: ReadOptions): Promise<Row[]> {
    const href = parquetAsset(collection)?.href
    if (!href) {
        throw new Error('No Parquet file found in this collection.')
    }
    const response = await fetch(href, { headers: headersFor(href, options) })
    if (!response.ok) {
        throw new ReadError(response.status)
    }
    return parquetRows(await response.arrayBuffer(), collection)
}

/**
 * A feature collection's features as GeoJSON, read as `readRows` reads them: each feature's
 * geometry, its bounding box as `bbox`, and every other column as a property.
 */
export async function readFeatures(collection: Collection, options?: ReadOptions): Promise<FeatureCollection> {
    const rows = await readRows(collection, options)
    return featureCollection(rows, Object.keys(rows[0] ?? {}))
}

async function parquetRows(file: ArrayBuffer, collection: WithColumns): Promise<Row[]> {
    const columns = collection['table:columns'] ?? []
    const types = new Map(columns.map((column) => [column.name, column.type ?? '']))
    const { period_start: period, period_type: periodType } = columnMeanings(collection)
    const read = await parquetReadObjects({ file, compressors })
    return read.map((stored) => {
        const row: Row = {}
        for (const [name, value] of Object.entries(stored)) {
            row[name] = cell(value, types.get(name) ?? '')
        }
        const start = period ? row[period] : null
        if (typeof start === 'string') {
            row.period = periodLabel(start, periodType)
        }
        return row
    })
}

function cell(value: unknown, type: string): Cell {
    if (value === null || value === undefined) {
        return null
    }
    if (value instanceof Date) {
        return type.startsWith('date') ? value.toISOString().slice(0, 10) : value.toISOString()
    }
    return numbers(value) as Cell
}

// Big integers as numbers, inside structs and lists too, so a row is plain JSON. A geometry is
// GeoJSON already, and copying its coordinates would cost more than the read.
function numbers(value: unknown): unknown {
    if (typeof value === 'bigint') {
        return Number(value)
    }
    if (isGeometry(value)) {
        return value
    }
    if (Array.isArray(value)) {
        return value.map(numbers)
    }
    if (typeof value === 'object' && value !== null && !(value instanceof Date)) {
        return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, numbers(item)]))
    }
    return value
}
