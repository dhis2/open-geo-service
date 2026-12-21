import type { Cell, Row } from './columns.js'
import { geometryOf, type Geometry } from './geometry.js'

/** A GeoJSON Feature (RFC 7946), with the bounding box GeoParquet gives it, if any. */
export type Feature = {
    type: 'Feature'
    bbox?: number[]
    geometry: Geometry | null
    properties: Record<string, Cell>
}

export type FeatureCollection = { type: 'FeatureCollection'; features: Feature[] }

/**
 * The rows as a GeoJSON FeatureCollection: each row's geometry, its bounding box as the feature's
 * `bbox` where the row has one, and the columns `names` gives as properties.
 */
export function featureCollection(rows: Row[], names: string[]): FeatureCollection {
    const features = rows.map((row) => {
        const found = geometryOf(row)
        const placing = [found?.column, found?.bbox?.column]
        const properties = Object.fromEntries(
            names.filter((name) => !placing.includes(name)).map((name) => [name, row[name] ?? null]),
        )
        const bbox = found?.bbox ? { bbox: found.bbox.box } : {}
        return { type: 'Feature' as const, ...bbox, geometry: found?.geometry ?? null, properties }
    })
    return { type: 'FeatureCollection', features }
}
