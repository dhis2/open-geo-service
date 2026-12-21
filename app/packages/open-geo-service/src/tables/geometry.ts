import type { Row } from './columns.js'

/** A GeoJSON geometry, as hyparquet decodes a GeoParquet one. */
export type Geometry = { type: string; coordinates?: unknown; geometries?: unknown }

/** A row's geometry and the column it is in, with its bounding box and that column where the row has one. */
export type Placed = { column: string; geometry: Geometry; bbox?: { column: string; box: number[] } }

/** A row's first geometry, and its GeoParquet bounding box where it has one; undefined without a geometry. */
export function geometryOf(row: Row): Placed | undefined {
    let placed: Placed | undefined
    let box: Placed['bbox']
    for (const [column, value] of Object.entries(row)) {
        if (!placed && isGeometry(value)) {
            placed = { column, geometry: value }
        } else if (!box && isBox(value)) {
            box = { column, box: [value.xmin, value.ymin, value.xmax, value.ymax] }
        }
    }
    return placed && box ? { ...placed, bbox: box } : placed
}

export function isGeometry(value: unknown): value is Geometry {
    return (
        typeof value === 'object' &&
        value !== null &&
        typeof (value as { type?: unknown }).type === 'string' &&
        ('coordinates' in value || 'geometries' in value)
    )
}

// A GeoParquet 1.1 bounding box covering: a struct of these four numbers, whatever its column is called.
function isBox(value: unknown): value is Record<'xmin' | 'ymin' | 'xmax' | 'ymax', number> {
    return (
        typeof value === 'object' &&
        value !== null &&
        ['xmin', 'ymin', 'xmax', 'ymax'].every((key) => typeof (value as Record<string, unknown>)[key] === 'number')
    )
}
