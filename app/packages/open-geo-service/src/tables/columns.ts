// A table has no fixed schema, so nothing here reads a column by name: each column of a table's
// STAC collection says what it represents (`ogs:represents`) and whether it is a key column
// (`ogs:key`), and a feature collection marks its identifier column as representing `feature_id`.

/** One column of a table or feature collection, as its STAC collection's `table:columns` lists it. */
export type TableColumn = {
    name: string
    type?: string
    description?: string
    unit?: string
    /** What the column means, such as `feature_id`, `period_start` or `value`. */
    'ogs:represents'?: string
    'ogs:key'?: boolean
    /** How a viewer shows the column by default, where its schema says. */
    'ogs:display'?: 'hidden' | 'shown'
    /** On the column of each period's first day: the dataset's period type. */
    'ogs:period_type'?: string
}

/** Anything that lists its columns as a STAC collection does, such as a table's collection. */
export type WithColumns = { 'table:columns'?: TableColumn[] }

/** One row, by column name. */
export type Row = Record<string, Cell | undefined>

/**
 * One value of a row: a number, text, a boolean or null; a GeoJSON geometry for a geometry column;
 * or a struct or list, such as a GeoParquet bounding box, as an object or array.
 */
export type Cell = string | number | boolean | null | object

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

// Key columns that place a row rather than tell its values apart: one feature of one collection
// in one period. Every other key column with more than one value is a choice, such as a class.
const PLACING = new Set(['collection_id', 'collection_version', 'feature_id', 'period_start', 'dataset_id'])
const NAMED = new Set(['feature_id', 'collection_id', 'period_start', 'unit'])

/** What a table's columns represent, from its STAC collection. */
export function columnMeanings(collection: WithColumns): Meanings {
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
 * Whether a table can be drawn over the features it reports on: its rows name a feature of a
 * collection and a value, in a period where it has a period column, else as one period
 * (elevation per station, say).
 */
export function isMappableTable(collection: WithColumns): boolean {
    const meanings = columnMeanings(collection)
    return Boolean(meanings.feature_id && meanings.collection_id && meanings.values.length)
}
