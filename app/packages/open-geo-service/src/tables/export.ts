import type { Row } from './columns'
import { geometryOf } from './geometry'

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

/**
 * The rows as a GeoJSON FeatureCollection: each row's geometry as read from the file, its
 * bounding box as the feature's `bbox` where the file has one, and its other shown columns as
 * properties.
 */
export function toGeoJson(rows: Row[], names: string[]): string {
    const features = rows.map((row) => {
        const found = geometryOf(row)
        const placing = [found?.column, found?.bbox?.column]
        const properties = Object.fromEntries(
            names.filter((name) => !placing.includes(name)).map((name) => [name, row[name] ?? null]),
        )
        const bbox = found?.bbox ? { bbox: found.bbox.box } : {}
        return { type: 'Feature', ...bbox, geometry: found?.geometry ?? null, properties }
    })
    return JSON.stringify({ type: 'FeatureCollection', features })
}
