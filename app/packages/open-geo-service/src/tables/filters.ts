import { represented, type Columns, type Row } from './columns'

/** The feature id and period name a reader narrows the rows to; empty for all. */
export type Filter = { feature: string; period: string }

/** What a reader can narrow the rows to: feature ids in the rows' order, period names oldest first. */
export type FilterChoices = { collection: string | null; features: string[]; periods: string[] }

/**
 * The features and periods the rows hold. A feature collection lists one feature per row, so
 * only a table (`byFeature`) is narrowed by feature; a table without a period column has no periods.
 */
export function filterChoices(rows: Row[], columns: Columns, byFeature: boolean): FilterChoices {
    const feature = byFeature ? represented(columns, 'feature_id') : undefined
    const collection = represented(columns, 'collection_id')
    const start = represented(columns, 'period_start')
    const features = feature ? [...new Set(rows.map((row) => String(row[feature] ?? '')))].filter(Boolean) : []
    const periods = new Map<string, string>()
    if (start) {
        for (const row of rows) {
            if (row.period != null && row[start] != null) {
                periods.set(String(row.period), String(row[start]))
            }
        }
    }
    return {
        collection: collection && rows[0]?.[collection] != null ? String(rows[0][collection]) : null,
        features,
        periods: [...periods].sort(([, a], [, b]) => (a < b ? -1 : a > b ? 1 : 0)).map(([label]) => label),
    }
}

/** The rows of the feature and period chosen; every row where none is. */
export function applyFilter(rows: Row[], columns: Columns, filter: Filter): Row[] {
    const feature = represented(columns, 'feature_id')
    if (!filter.feature && !filter.period) {
        return rows
    }
    return rows.filter(
        (row) =>
            (!filter.feature || (feature !== undefined && String(row[feature]) === filter.feature)) &&
            (!filter.period || String(row.period) === filter.period),
    )
}
