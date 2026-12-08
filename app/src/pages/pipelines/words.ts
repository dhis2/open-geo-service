// How the pipeline pages word what the API returns.

/** "dry_run" as "dry run". */
export function words(value: string): string {
    return value.replace(/_/g, ' ')
}

/** Whether and when a pipeline delivers, with the defaults the server applies when it is left out. */
export function delivery(spec: { delivery?: { mode?: Mode; policy?: Policy } }): { mode: Mode; policy: Policy } {
    return { mode: spec.delivery?.mode ?? 'dry_run', policy: spec.delivery?.policy ?? 'on_update' }
}

const DAY = 24 * 60 * 60 * 1000

type Mode = 'dry_run' | 'live' | 'paused'
type Policy = 'on_update' | 'manual'

/** When a pipeline runs by itself, as the list says it. */
export function policyShort(policy: 'on_update' | 'manual'): string {
    return policy === 'on_update' ? 'on update' : 'manual'
}

/**
 * A coverage boundary as a date, for a run's default range: the first or last day of a year, a
 * month or an ISO week (Monday or Sunday), or the period itself.
 */
export function isoDay(period: string, first: boolean): string {
    const week = /^(\d{4})-W(\d{2})$/.exec(period)
    if (week) {
        // Week 1 is the one with 4 January in it.
        const january4 = new Date(Date.UTC(Number(week[1]), 0, 4))
        const monday = january4.getTime() - ((january4.getUTCDay() + 6) % 7) * DAY
        const day = monday + ((Number(week[2]) - 1) * 7 + (first ? 0 : 6)) * DAY
        return new Date(day).toISOString().slice(0, 10)
    }
    const parts = period.split('-')
    const [head = '', month] = parts
    if (parts.length === 1 && /^\d+$/.test(head)) {
        return first ? `${head}-01-01` : `${head}-12-31`
    }
    if (parts.length === 2) {
        const year = Number(head)
        const number = Number(month)
        const day = first ? 1 : new Date(Date.UTC(year, number, 0)).getUTCDate()
        return `${String(year).padStart(4, '0')}-${String(number).padStart(2, '0')}-${String(day).padStart(2, '0')}`
    }
    return period
}
