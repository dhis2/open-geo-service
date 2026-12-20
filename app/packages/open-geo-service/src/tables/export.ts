import type { Cell, Row } from './columns'
import { geometryOf, type Geometry } from './geometry'

/**
 * The rows as CSV, one column per name headed by its `label`, each value as the table shows it:
 * a missing one empty.
 */
export function toCsv(rows: Row[], names: string[], label: (name: string) => string): string {
    const lines = [names.map((name) => field(label(name)))]
    for (const row of rows) {
        lines.push(names.map((name) => field(row[name])))
    }
    return lines.map((line) => line.join(',')).join('\r\n') + '\r\n'
}

function field(value: unknown): string {
    if (value === null || value === undefined) {
        return ''
    }
    const text = String(value)
    return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text
}

/** A GeoJSON Feature (RFC 7946), with the bounding box GeoParquet gives it, if any. */
export type Feature = {
    type: 'Feature'
    bbox?: number[]
    geometry: Geometry | null
    properties: Record<string, Cell>
}

export type FeatureCollection = { type: 'FeatureCollection'; features: Feature[] }

/**
 * The rows as a GeoJSON FeatureCollection: each row's geometry as read from the file, its
 * bounding box as the feature's `bbox` where the file has one, and the columns `names` gives as
 * properties.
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

/** `featureCollection` as a GeoJSON file's text. */
export function toGeoJson(rows: Row[], names: string[]): string {
    return JSON.stringify(featureCollection(rows, names))
}
