import type { ExpressionSpecification } from 'maplibre-gl'
import { readCollection, type ReadOptions } from '../catalog'
import type { ClassEntry, Collection } from '../stac'
import type { Cell, Meanings, Row } from './columns'

// Drawing a table dataset's values over the feature collection it reports on (CLIM-2126), from
// what its columns mean (`columnMeanings`).

/** One choice a reader has: a column, and its values in the order the rows hold them. */
export type Choice = { column: string; values: Cell[] }

/** Picks one row per feature: the period and value column chosen, and a value of each choice. */
export type Selection = { period?: Cell; value: string; choices: Record<string, Cell> }

/**
 * The periods in a table's rows, oldest first: `label` is the `period` named from the dataset's
 * period type (`2026-01`, `parquetRows`), else the stored first day.
 */
export function periodsOf(rows: Row[], meanings: Meanings): { start: Cell; label: string }[] {
    const labels = new Map<Cell, string>()
    for (const row of rows) {
        const start = row[meanings.period_start ?? ''] ?? null
        if (start !== null && !labels.has(start)) {
            labels.set(start, String(row.period ?? start))
        }
    }
    return [...labels]
        .sort(([a], [b]) => (String(a) < String(b) ? -1 : String(a) > String(b) ? 1 : 0))
        .map(([start, label]) => ({ start, label }))
}

/**
 * Each choice column holding more than one value, with its values in order of first appearance.
 * An empty value (a row without a class) is offered as null.
 */
export function choicesOf(rows: Row[], meanings: Meanings): Choice[] {
    return meanings.choices
        .map((column) => ({ column, values: [...new Set(rows.map((row) => row[column] ?? null))] }))
        .filter((choice) => choice.values.length > 1)
}

/**
 * The collection a table reports on, the first its rows name, and the rows about it. A template
 * names one collection; rows naming another are left from before it changed, and are not drawn.
 */
export function onFirstCollection(rows: Row[], meanings: Meanings): { collection: Cell; rows: Row[] } {
    const column = meanings.collection_id ?? ''
    const collection = rows.find((row) => row[column] != null)?.[column] ?? null
    return { collection, rows: rows.filter((row) => row[column] === collection) }
}

function selected(row: Row, selection: Selection): boolean {
    return (
        row[selection.value] != null &&
        Object.entries(selection.choices).every(([column, value]) => (row[column] ?? null) === value)
    )
}

/** The values of the period and choices selected, by feature id; every row's in a table with no period. */
export function valuesByFeature(rows: Row[], meanings: Meanings, selection: Selection): Map<string, number> {
    const values = new Map<string, number>()
    const inPeriod = (row: Row) => !meanings.period_start || row[meanings.period_start] === selection.period
    for (const row of rows) {
        if (inPeriod(row) && selected(row, selection)) {
            values.set(String(row[meanings.feature_id ?? '']), Number(row[selection.value]))
        }
    }
    return values
}

/**
 * The lowest and highest value over every period of the choices selected, so a
 * colour means the same value while the reader moves through the periods. Null without values.
 */
export function valueRange(rows: Row[], selection: Selection): [number, number] | null {
    let lo = Infinity
    let hi = -Infinity
    for (const row of rows) {
        if (selected(row, selection)) {
            const value = Number(row[selection.value])
            lo = Math.min(lo, value)
            hi = Math.max(hi, value)
        }
    }
    return lo <= hi ? [lo, hi] : null
}

/**
 * A MapLibre expression giving each feature the colour of its value, matched on the tiles'
 * identifier property, and `fallback` to a feature without one.
 */
export function colorExpression(
    idProperty: string,
    values: Map<string, number>,
    color: (value: number) => string,
    fallback: string,
): ExpressionSpecification | string {
    if (values.size === 0) {
        return fallback
    }
    const pairs = [...values].flatMap(([id, value]) => [id, color(value)])
    return ['match', ['to-string', ['get', idProperty]], ...pairs, fallback] as ExpressionSpecification
}

/** The value column's unit: declared on the column, else the unit column of its rows. */
export function valueUnit(collection: Collection, rows: Row[], meanings: Meanings, value: string): string {
    const declared = collection['table:columns']?.find((column) => column.name === value)?.unit
    if (declared) {
        return declared
    }
    const row = meanings.unit ? rows.find((r) => r[meanings.unit ?? ''] != null && r[value] != null) : undefined
    return row ? String(row[meanings.unit ?? '']) : ''
}

/**
 * The names of the classes of the categorical rasters a table was computed from, by code as the
 * table stores it: a per-class table names a class by its code.
 */
export function classNames(rasters: Collection[]): Map<string, string> {
    const names = new Map<string, string>()
    for (const raster of rasters) {
        for (const asset of Object.values(raster.assets ?? {})) {
            for (const entry of asset['classification:classes'] ?? ([] as ClassEntry[])) {
                names.set(String(entry.value), entry.title ?? entry.description ?? entry.name ?? String(entry.value))
            }
        }
    }
    return names
}

/** The rasters a table was computed from, its `derived_from` links that lead to a datacube; one that cannot be read is left out. */
export async function sourceRasters(collection: Collection, options?: ReadOptions): Promise<Collection[]> {
    const links = (collection.links ?? []).filter((link) => link.rel === 'derived_from' && link.href)
    const read = await Promise.all(
        links.map((link) => readCollection<Collection>(link.href ?? '', options).catch(() => null)),
    )
    return read.filter((raster): raster is Collection =>
        Boolean(raster?.['cube:dimensions'] && raster['cube:variables']),
    )
}
