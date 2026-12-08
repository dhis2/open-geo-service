import type { Dimension } from './catalog'

/** A generated run of steps, for an axis given as an extent and an ISO duration. */
type GeneratedSteps = { start: string; count: number; inc?: number; calUnit?: 'M' | 'Y'; n?: number }

/** The steps along one axis: explicit `values`, or generated from its extent and step. */
export type Steps = (string | number)[] | GeneratedSteps

/** One non-spatial axis the reader steps through, and the step chosen on it. */
export type DimensionState = {
    key: string
    label: string
    steps: Steps
    control: 'slider' | 'dropdown'
    count: number
    index: number
    /** The unit a numeric axis counts in, as STAC declares it: a forecast lead steps in days or months. */
    unit?: string
}

/**
 * Every non-spatial dimension, in cube order, that the reader steps through. Each gets its own
 * control, and the layer's selector pins all of them, so the cube reduces to 2-D for drawing.
 * The synthetic openEO `bands` dimension lists the collection's variables rather than a real
 * axis of the drawn variable, so it is left out.
 */
export function dimensionStates(dimensions: Record<string, Dimension> | undefined): DimensionState[] {
    return Object.entries(dimensions ?? {})
        .filter(
            ([, dim]) => dim.type !== 'spatial' && dim.type !== 'bands' && (Array.isArray(dim.values) || dim.extent),
        )
        .map(([key, dim]) => {
            const steps = buildSteps(dim)
            const control = controlFor(dim)
            const count = stepCount(steps)
            // A slider starts on its last step (the latest time); a dropdown on its first. A
            // forecast lead is the exception: its last step is the furthest ahead and least
            // reliable, so a forecast opens on the nearest one.
            const latest = control === 'slider' && key !== 'lead_time'
            return {
                key,
                label: dimensionLabel(key, dim),
                steps,
                control,
                count,
                index: latest ? Math.max(0, count - 1) : 0,
                unit: dim.unit,
            }
        })
}

/**
 * A slider for a continuous or evenly spaced axis (temporal, or an ordinal axis with a regular
 * numeric `step` such as day-of-year); a dropdown for a categorical or irregular one (sex, the
 * irregular age bands). An explicit `ogs:control` on the dimension overrides this.
 */
function controlFor(dim: Dimension): 'slider' | 'dropdown' {
    const hint = dim['ogs:control']
    if (hint === 'slider' || hint === 'dropdown') {
        return hint
    }
    return dim.type === 'temporal' || typeof dim.step === 'number' ? 'slider' : 'dropdown'
}

function dimensionLabel(key: string, dim: Dimension): string {
    // A forecast cube has two time axes, and calling either "Time step" reads as the date being
    // predicted, which neither is.
    if (key === 'reference_time') {
        return 'Forecast issued'
    }
    if (key === 'lead_time') {
        return dim.unit === 'month' ? 'Forecast month' : 'Forecast day'
    }
    if (dim.type === 'temporal') {
        return 'Time step'
    }
    if (key === 'dayofyear') {
        return 'Day of year'
    }
    return key.charAt(0).toUpperCase() + key.slice(1).replace(/_/g, ' ')
}

function buildSteps(dim: Dimension): Steps {
    if (Array.isArray(dim.values)) {
        return dim.values
    }
    const [start, end] = dim.extent ?? []
    if (!start) {
        return []
    }
    if (typeof dim.step !== 'string' || !end) {
        return [start]
    }
    return generateDateRange(String(start), String(end), dim.step)
}

// An ISO 8601 duration: GeoService writes `P1M` or `P7D`, and keeps the step xstac inferred for
// an openEO result of unknown cadence, which reads `P1DT0H0M0S`.
const DURATION = /^P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?$/

function generateDateRange(start: string, end: string, step: string): Steps {
    const match = step.match(DURATION)
    const startDate = new Date(start)
    const endDate = new Date(end)
    if (!match || isNaN(startDate.getTime()) || isNaN(endDate.getTime())) {
        return [start]
    }
    const [years = 0, months = 0, weeks = 0, days = 0, hours = 0, minutes = 0, seconds = 0] = match
        .slice(1)
        .map((part) => Number(part ?? 0))
    const fixed = (((weeks * 7 + days) * 24 + hours) * 60 + minutes) * 60_000 + seconds * 1000
    // Months and years step by the calendar, not a fixed 30- or 365-day approximation: that
    // drifts over several years and gives the slider more positions than the store has time
    // slices, so the last one reads out of bounds and draws nothing. A step mixing them with
    // days or hours has no single length, so the axis is shown as its start alone.
    if ((years || months) && (fixed || (years && months))) {
        return [start]
    }
    if (months) {
        const n = months
        const spanned =
            (endDate.getUTCFullYear() - startDate.getUTCFullYear()) * 12 +
            (endDate.getUTCMonth() - startDate.getUTCMonth())
        return { start, calUnit: 'M', n, count: Math.max(1, Math.floor(spanned / n) + 1) }
    }
    if (years) {
        const n = years
        const spanned = endDate.getUTCFullYear() - startDate.getUTCFullYear()
        return { start, calUnit: 'Y', n, count: Math.max(1, Math.floor(spanned / n) + 1) }
    }
    if (!fixed) {
        return [start]
    }
    const inc = fixed
    return { start, inc, count: Math.max(1, Math.floor((endDate.getTime() - startDate.getTime()) / inc) + 1) }
}

function stepCount(steps: Steps): number {
    return Array.isArray(steps) ? steps.length : steps.count
}

function stepLabelAt(steps: Steps, i: number): string | number {
    if (Array.isArray(steps)) {
        const value = steps[i] ?? ''
        // Explicit `values` cover two kinds of axis: ordinal ones list numbers (day-of-year) or
        // category names (sex), which pass through, while an irregular temporal axis lists ISO
        // timestamps, trimmed as the generated steps are, so a dekadal axis reads "2024-12-21".
        if (typeof value === 'string') {
            const midnight = value.match(/^(\d{4}-\d{2}-\d{2})T00:00(?::00(?:\.0+)?)?Z?$/)
            if (midnight?.[1]) {
                return midnight[1]
            }
            if (/^\d{4}-\d{2}-\d{2}T/.test(value)) {
                return value.slice(0, 16).replace('T', ' ')
            }
        }
        return value
    }
    const start = new Date(steps.start)
    // Labelled at the granularity of the step: "2026" for P1Y, "2026-03" for P1M, a date for a
    // daily step and a date and time below that.
    if (steps.calUnit === 'M') {
        start.setUTCMonth(start.getUTCMonth() + i * (steps.n ?? 1))
        return start.toISOString().slice(0, 7)
    }
    if (steps.calUnit === 'Y') {
        start.setUTCFullYear(start.getUTCFullYear() + i * (steps.n ?? 1))
        return start.toISOString().slice(0, 4)
    }
    const inc = steps.inc ?? 86_400_000
    const iso = new Date(start.getTime() + i * inc).toISOString()
    return inc < 86_400_000 ? iso.slice(0, 16).replace('T', ' ') : iso.slice(0, 10)
}

/**
 * How one step reads. Integer age bands read as ranges: 0, 1–4, …, 90+. A forecast lead reads as
 * the date it is about, which depends on the issue time selected among `states`, with the lead
 * kept beside it: "2026-03-04 (+3d)".
 */
export function stepDisplay(
    state: Pick<DimensionState, 'key' | 'steps' | 'unit'>,
    i: number,
    states: DimensionState[] = [],
): string {
    const value = stepLabelAt(state.steps, i)
    if (state.key === 'lead_time' && Array.isArray(state.steps)) {
        const suffix = state.unit === 'month' ? 'm' : 'd'
        const valid = validDate(states, Number(value), state.unit)
        return valid ? `${valid} (+${value}${suffix})` : `+${value}${suffix}`
    }
    if (state.key === 'age_group' && Array.isArray(state.steps) && typeof value === 'number') {
        const next = state.steps[i + 1]
        if (next === undefined) {
            return `${value}+`
        }
        return Number(next) - value === 1 ? `${value}` : `${value}–${Number(next) - 1}`
    }
    return String(value)
}

/** The issue time selected among `states` plus `lead`, or null without an issue-time axis. */
function validDate(states: DimensionState[], lead: number, unit: string | undefined): string | null {
    const issue = states.find((state) => state.key === 'reference_time')
    if (!issue || !Number.isFinite(lead)) {
        return null
    }
    const date = new Date(String(stepLabelAt(issue.steps, issue.index)).replace(' ', 'T'))
    if (isNaN(date.getTime())) {
        return null
    }
    if (unit === 'month') {
        // Day 1 first: adding a month to the 31st otherwise lands two months out.
        date.setUTCDate(1)
        date.setUTCMonth(date.getUTCMonth() + lead)
        return date.toISOString().slice(0, 7)
    }
    date.setUTCDate(date.getUTCDate() + lead)
    return date.toISOString().slice(0, 10)
}

/**
 * The selector that pins every axis to its chosen step, by index. ZarrLayer resolves a bare
 * value against the axis's coordinates first, and a CF time axis holds raw offsets that never
 * match a step (CLIM-1003), so the index is given outright.
 */
export function selectorOf(states: DimensionState[]): Record<string, { selected: number; type: 'index' }> {
    return Object.fromEntries(states.map((state) => [state.key, { selected: state.index, type: 'index' as const }]))
}
