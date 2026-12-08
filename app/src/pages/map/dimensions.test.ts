import { expect, test } from 'vitest'
import { dimensionStates, stepDisplay } from './dimensions'

const time = (step: string, end = '2024-01-05T00:00:00Z') => ({
    time: { type: 'temporal', extent: ['2024-01-01T00:00:00Z', end], step },
})

test('steps a time axis by any ISO 8601 duration, opening on its latest step', () => {
    // xstac writes a daily step in full, as an openEO result of unknown cadence keeps it.
    for (const step of ['P1D', 'P1DT0H0M0S', 'PT24H']) {
        const [state] = dimensionStates(time(step))
        expect([state?.count, state?.index]).toEqual([5, 4])
        expect(stepDisplay(state!, 4)).toBe('2024-01-05')
    }
    expect(dimensionStates(time('P1M', '2024-12-01T00:00:00Z'))[0]?.count).toBe(12)
    // A step mixing months with days has no single length: the axis is its start alone.
    expect(dimensionStates(time('P1M1D'))[0]?.count).toBe(1)
})
