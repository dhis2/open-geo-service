import type { Row } from './columns'

/** A GeoJSON geometry, as hyparquet decodes a GeoParquet one. */
export type Geometry = { type: string; coordinates?: unknown; geometries?: unknown }

/** A row's geometry and the column it is in, with its bounding box and that column where the file has one. */
export type Placed = { column: string; geometry: Geometry; bbox?: { column: string; box: number[] } }

// Each row's geometry, for a download as GeoJSON: the row itself names the geometry by its type
// only, and writes its bounding box as JSON.
export const geometries = new WeakMap<Row, Placed>()

/** The geometry *row* was read with; undefined for a row without one. */
export function geometryOf(row: Row): Placed | undefined {
    return geometries.get(row)
}
