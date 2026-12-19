import type { ExpressionSpecification } from 'maplibre-gl'
import type { ClassEntry, Collection } from './catalog'

// Drawing a table dataset's values over the feature collection it reports on (CLIM-2126).
//
// A table has no fixed schema, so nothing here reads a column by name: each column of a table's
// STAC collection says what it represents (`ogs:represents`) and whether it is a key column
// (`ogs:key`), and a feature collection marks its identifier column as representing `feature_id`.

export type Row = Record<string, string | number | null | undefined>
type Cell = string | number | null

/** The columns a table's rows are read by: those that place a row, its values and its choices. */
export type Meanings = {
    feature_id?: string
    collection_id?: string
    period_start?: string
    unit?: string
    /** The value columns. */
    values: string[]
    /** The key columns a reader picks one value of, such as a class. */
    choices: string[]
}

/** One choice a reader has: a column, and its values in the order the rows hold them. */
export type Choice = { column: string; values: Cell[] }

/** Picks one row per feature: the period and value column chosen, and a value of each choice. */
export type Selection = { period?: Cell; value: string; choices: Record<string, Cell> }

// Key columns that place a row rather than tell its values apart: one feature of one collection
// in one period. Every other key column with more than one value is a choice, such as a class.
const PLACING = new Set(['collection_id', 'collection_version', 'feature_id', 'period_start', 'dataset_id'])
const NAMED = new Set(['feature_id', 'collection_id', 'period_start', 'unit'])

/** What a table's columns represent, from its STAC collection. */
export function columnMeanings(collection: Collection): Meanings {
    const meanings: Meanings = { values: [], choices: [] }
    for (const column of collection['table:columns'] ?? []) {
        const meaning = column['ogs:represents']
        if (meaning === 'value') {
            meanings.values.push(column.name)
        } else if (meaning && NAMED.has(meaning)) {
            const key = meaning as 'feature_id' | 'collection_id' | 'period_start' | 'unit'
            meanings[key] ??= column.name
        }
        if (column['ogs:key'] && !PLACING.has(meaning ?? '')) {
            meanings.choices.push(column.name)
        }
    }
    return meanings
}

/**
 * A table can be drawn when its rows name a feature of a collection and a value: in a period
 * where it has a period column, else as one period (elevation per station, say).
 */
export function isMappable(meanings: Meanings): boolean {
    return Boolean(meanings.feature_id && meanings.collection_id && meanings.values.length)
}

/**
 * The periods in a table's rows, oldest first: `label` is the `period` named from the dataset's
 * period type (`2026-01`, `parquet.ts`), else the stored first day.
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
