import { parquetReadObjects } from 'hyparquet'
import { compressors } from 'hyparquet-compressors'
import type { Collection } from './catalog'
import type { Row } from './tables'

/**
 * A table's rows read from its Parquet file, as the rows route gives them: dates as ISO days,
 * times as ISO instants, and each row's `period` named from the period type its collection gives,
 * so a table draws from its catalog files alone, as rasters and feature collections do.
 */
export async function parquetRows(file: ArrayBuffer, collection: Collection): Promise<Row[]> {
    const columns = collection['table:columns'] ?? []
    const types = new Map(columns.map((column) => [column.name, column.type ?? '']))
    const period = columns.find((column) => column['ogs:represents'] === 'period_start')
    const read = await parquetReadObjects({ file, compressors })
    return read.map((stored) => {
        const row: Row = {}
        for (const [name, value] of Object.entries(stored)) {
            row[name] = cell(value, types.get(name) ?? '')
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
    return typeof value === 'number' || typeof value === 'string' ? value : String(value)
}

/**
 * The name of the period starting on *day*, an ISO date, as GeoService names it
 * (`tables/periods.py`, `period_label`): `2026-01`, `2026-W01`, `2026-Q1`, `2026`. A day, a dekad
 * and a period type without a name keep the date.
 */
export function periodLabel(day: string, periodType: string | undefined): string {
    const [year = 0, month = 1, date = 1] = day.split('-').map(Number)
    switch (periodType) {
        case 'weekly':
            return isoWeek(year, month, date)
        case 'monthly':
            return day.slice(0, 7)
        case 'quarterly':
            return `${day.slice(0, 4)}-Q${Math.floor((month - 1) / 3) + 1}`
        case 'yearly':
            return day.slice(0, 4)
        default:
            return day
    }
}

function isoWeek(year: number, month: number, date: number): string {
    // The week's Thursday decides its year, and the week number counts from that year's first.
    const day = new Date(Date.UTC(year, month - 1, date))
    day.setUTCDate(day.getUTCDate() + 4 - (day.getUTCDay() || 7))
    const weekYear = day.getUTCFullYear()
    const week = Math.ceil(((day.getTime() - Date.UTC(weekYear, 0, 1)) / 86_400_000 + 1) / 7)
    return `${weekYear}-W${String(week).padStart(2, '0')}`
}
