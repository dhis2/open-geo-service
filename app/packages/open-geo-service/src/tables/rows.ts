import { parquetReadObjects } from 'hyparquet'
import { compressors } from 'hyparquet-compressors'
import { isInstanceFile, readCollection, ReadError, type ReadOptions, type WithFiles } from '../catalog'
import type { Row, WithColumns } from './columns'
import { featureCollection, type FeatureCollection } from './export'
import { geometries, type Geometry, type Placed } from './geometry'
import { periodLabel } from './periods'

/**
 * The rows of a table's or feature collection's `data` asset, read from its Parquet file. The
 * collection's hrefs are absolute, as `readCollection` gives them. When it was read from a copy
 * elsewhere, such as a bucket, and that copy refuses, the rows are read from GeoService's own
 * copy of the collection at `instanceHref`: a new public grant on a bucket can take minutes to apply.
 */
export async function readRows(
    collection: WithColumns & WithFiles,
    { instanceHref, headers }: ReadOptions & { instanceHref?: string } = {},
): Promise<Row[]> {
    const href = collection.assets?.data?.href
    if (!href) {
        throw new Error('No Parquet file found in this collection.')
    }
    try {
        const response = await fetch(href, { headers })
        if (!response.ok) {
            throw new ReadError(response.status)
        }
        return await parquetRows(await response.arrayBuffer(), collection)
    } catch (error) {
        if (!instanceHref || isInstanceFile(href, instanceHref)) {
            throw error
        }
        return readRows(await readCollection<WithColumns & WithFiles>(instanceHref, { headers }), { headers })
    }
}

/**
 * A feature collection's features as GeoJSON, read from its GeoParquet file as `readRows` reads
 * it: each feature's geometry, its bounding box as `bbox`, and every other column as a property.
 */
export async function readFeatures(
    collection: WithColumns & WithFiles,
    options?: ReadOptions & { instanceHref?: string },
): Promise<FeatureCollection> {
    const rows = await readRows(collection, options)
    return featureCollection(rows, Object.keys(rows[0] ?? {}))
}

/**
 * A table's rows read from its Parquet file, as the rows route gives them: dates as ISO days,
 * times as ISO instants, and each row's `period` named from the period type its collection gives,
 * so a table draws from its catalog files alone, as rasters and feature collections do.
 */
export async function parquetRows(file: ArrayBuffer, collection: WithColumns): Promise<Row[]> {
    const columns = collection['table:columns'] ?? []
    const types = new Map(columns.map((column) => [column.name, column.type ?? '']))
    const period = columns.find((column) => column['ogs:represents'] === 'period_start')
    const read = await parquetReadObjects({ file, compressors })
    return read.map((stored) => {
        const row: Row = {}
        let box: Placed['bbox']
        for (const [name, value] of Object.entries(stored)) {
            row[name] = cell(value, types.get(name) ?? '')
            if (isGeometry(value) && !geometries.has(row)) {
                geometries.set(row, { column: name, geometry: value })
            } else if (!box && isBox(value)) {
                box = { column: name, box: [value.xmin, value.ymin, value.xmax, value.ymax].map(Number) }
            }
        }
        const placed = geometries.get(row)
        if (placed && box) {
            placed.bbox = box
        }
        const start = period ? row[period.name] : null
        if (typeof start === 'string') {
            row.period = periodLabel(start, period?.['ogs:period_type'])
        }
        return row
    })
}

function cell(value: unknown, type: string): string | number | null {
    if (value === null || value === undefined) {
        return null
    }
    if (typeof value === 'bigint') {
        return Number(value)
    }
    if (value instanceof Date) {
        return type.startsWith('date') ? value.toISOString().slice(0, 10) : value.toISOString()
    }
    // hyparquet decodes a GeoParquet geometry to GeoJSON; a row names it by its type.
    if (isGeometry(value)) {
        return value.type
    }
    if (typeof value === 'number' || typeof value === 'string') {
        return value
    }
    // A struct or list, such as a GeoParquet bounding box, as JSON rather than "[object Object]".
    return typeof value === 'object'
        ? JSON.stringify(value, (_, item: unknown) => (typeof item === 'bigint' ? Number(item) : item))
        : String(value)
}

// A GeoParquet 1.1 bounding box covering: a struct of these four numbers, whatever its column is called.
function isBox(value: unknown): value is Record<'xmin' | 'ymin' | 'xmax' | 'ymax', number | bigint> {
    return (
        typeof value === 'object' &&
        value !== null &&
        ['xmin', 'ymin', 'xmax', 'ymax'].every((key) => {
            const part = (value as Record<string, unknown>)[key]
            return typeof part === 'number' || typeof part === 'bigint'
        })
    )
}

function isGeometry(value: unknown): value is Geometry {
    return (
        typeof value === 'object' &&
        value !== null &&
        typeof (value as { type?: unknown }).type === 'string' &&
        ('coordinates' in value || 'geometries' in value)
    )
}
