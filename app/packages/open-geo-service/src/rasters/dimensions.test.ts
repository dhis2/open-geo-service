import { expect, test } from 'vitest'
import { dimensionStates, stepLabel } from './dimensions'

const time = (step: string, end = '2024-01-05T00:00:00Z') => ({
    time: { type: 'temporal', extent: ['2024-01-01T00:00:00Z', end], step },
})

test('steps a time axis by any ISO 8601 duration, opening on its latest step', () => {
    // xstac writes a daily step in full, as an openEO result of unknown cadence keeps it.
    for (const step of ['P1D', 'P1DT0H0M0S', 'PT24H']) {
        const [state] = dimensionStates(time(step))
        expect([state?.count, state?.index]).toEqual([5, 4])
        expect(stepLabel(state!, 4)).toBe('2024-01-05')
    }
    expect(dimensionStates(time('P1M', '2024-12-01T00:00:00Z'))[0]?.count).toBe(12)
    // A step mixing months with days has no single length: the axis is its start alone.
    expect(dimensionStates(time('P1M1D'))[0]?.count).toBe(1)
})

test('labels a forecast lead with the date it is about, from the selected issue time', () => {
    const forecast = (unit: string) =>
        dimensionStates({
            reference_time: {
                type: 'temporal',
                values: ['2026-01-31T00:00:00Z', '2026-02-28T00:00:00Z'],
            },
            lead_time: { type: 'other', values: [0, 1, 2], step: 1, unit },
        })
    const days = forecast('day')
    expect(days.map((state) => [state.label, state.index])).toEqual([
        ['Forecast issued', 1],
        ['Forecast day', 0],
    ])
    // The issue time, a temporal axis, opens on the latest run.
    expect(stepLabel(days[1]!, 2, days)).toBe('2026-03-02 (+2d)')
    days[0]!.index = 0
    expect(stepLabel(days[1]!, 2, days)).toBe('2026-02-02 (+2d)')
    // Months count from day 1: January 31st plus one month is February, not March.
    const months = forecast('month')
    expect(months[1]?.label).toBe('Forecast month')
    months[0]!.index = 0
    expect(stepLabel(months[1]!, 1, months)).toBe('2026-02 (+1m)')
    expect(stepLabel(months[1]!, 1)).toBe('+1m')
})
