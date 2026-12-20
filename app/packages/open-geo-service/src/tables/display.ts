import { represented, type Columns, type Row } from './columns'

/**
 * The columns of `rows` hidden by default, in the columns' order, decided by what the collection
 * says of each column and by the rows, never by column names, since schemas come from plugins too.
 * A column its collection marks `hidden` is hidden, and one marked `shown` never is. Otherwise a
 * column holding one value in every row, or none, tells no row from another, unless there is a
 * single row; and a period's first day is named in `period`.
 */
export function hiddenColumns(rows: Row[], columns: Columns): string[] {
    const display = new Map((columns ?? []).map((column) => [column.name, column['ogs:display']]))
    const start = 'period' in (rows[0] ?? {}) ? represented(columns, 'period_start') : undefined
    return columnOrder(rows[0] ?? {}, columns).filter((name) => {
        const first = rows[0]?.[name] ?? null
        if (display.get(name) === 'shown') {
            return false
        }
        return (
            display.get(name) === 'hidden' ||
            name === start ||
            (rows.length > 1 && rows.every((row) => (row[name] ?? null) === first))
        )
    })
}

/**
 * The columns in the file's order, with the period's name (`2026-01`, added by `parquetRows`)
 * beside the stored first day it is named from.
 */
export function columnOrder(row: Row, columns: Columns): string[] {
    const names = Object.keys(row).filter((name) => name !== 'period')
    if (!('period' in row)) {
        return names
    }
    const start = represented(columns, 'period_start')
    const at = start ? names.indexOf(start) : -1
    names.splice(at + 1, 0, 'period')
    return names
}

/** A column's heading: its name, and its unit where the collection declares one. */
export function heading(name: string, columns: Columns): string {
    const unit = columns?.find((column) => column.name === name)?.unit
    return unit ? `${name} (${unit})` : name
}
