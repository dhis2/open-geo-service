import { expect, test } from 'vitest'
import { periodLabel } from './periods'

test('periods are named as GeoService names them', () => {
    // The labels `tables/periods.py`'s period_label gives for the same days.
    const cases: [string, string | undefined, string][] = [
        ['2026-01-01', 'weekly', '2026-W01'],
        ['2024-12-30', 'weekly', '2025-W01'],
        ['2027-01-01', 'weekly', '2026-W53'],
        ['2026-03-02', 'weekly', '2026-W10'],
        ['2026-05-01', 'monthly', '2026-05'],
        ['2026-07-01', 'quarterly', '2026-Q3'],
        ['2026-01-01', 'yearly', '2026'],
        ['2026-01-11', 'dekadal', '2026-01-11'],
        ['2026-01-05', 'daily', '2026-01-05'],
        ['2026-01-05', undefined, '2026-01-05'],
    ]
    for (const [day, periodType, label] of cases) {
        expect(periodLabel(day, periodType), `${day} ${periodType}`).toBe(label)
    }
})
