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
