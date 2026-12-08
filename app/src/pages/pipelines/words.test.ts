import { expect, test } from 'vitest'
import { isoDay } from './words'

test('a coverage boundary becomes the first or last day of its period', () => {
    expect([isoDay('2024', true), isoDay('2024', false)]).toEqual(['2024-01-01', '2024-12-31'])
    expect([isoDay('2024-02', true), isoDay('2024-02', false)]).toEqual(['2024-02-01', '2024-02-29'])
    expect([isoDay('2026-W17', true), isoDay('2026-W17', false)]).toEqual(['2026-04-20', '2026-04-26'])
    // An ISO week can start in the year before its own.
    expect([isoDay('2026-W01', true), isoDay('2026-W01', false)]).toEqual(['2025-12-29', '2026-01-04'])
    expect(isoDay('2024-03-11', true)).toBe('2024-03-11')
})
