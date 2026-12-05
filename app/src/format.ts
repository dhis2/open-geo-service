import type { Schemas } from './api/client'

// How the web interface words and formats what the API returns.

/** Prose split on blank lines, the wrapped lines within each paragraph joined. */
export function paragraphs(text: string | null | undefined): string[] {
    return (text ?? '')
        .replace(/\r\n/g, '\n')
        .split('\n\n')
        .map((block) => block.split(/\s+/).join(' ').trim())
        .filter(Boolean)
}

export type DatasetKind = 'raster' | 'vector' | 'table'

const KINDS: Record<Schemas['DatasetItemType'], DatasetKind> = {
    coverage: 'raster',
    feature: 'vector',
    table: 'table',
}

/** `itemType` in the API, as the web interface names it. */
export function datasetKind(itemType: Schemas['DatasetItemType']): DatasetKind {
    return KINDS[itemType]
}

/** "2024-01 – 2024-03", one period alone, or null when the dataset has no time axis. */
export function periodRange(extent: {
    temporal?: { start?: string | null; end?: string | null } | null
}): string | null {
    const start = extent.temporal?.start
    const end = extent.temporal?.end
    if (!start) {
        return null
    }
    return end && end !== start ? `${start} – ${end}` : start
}

/** A UTC timestamp as "2026-12-05 10:14 UTC". */
export function dateTime(value: string | null | undefined): string | null {
    if (!value) {
        return null
    }
    const date = new Date(value)
    if (Number.isNaN(date.getTime())) {
        return value
    }
    return `${date.toISOString().slice(0, 16).replace('T', ' ')} UTC`
}

/** A byte count as "8.8 KB", "1.2 GB". */
export function bytes(count: number): string {
    const units = ['B', 'KB', 'MB', 'GB', 'TB']
    let value = count
    let unit = 0
    while (value >= 1024 && unit < units.length - 1) {
        value /= 1024
        unit += 1
    }
    return `${unit === 0 ? value : value.toFixed(1)} ${units[unit]}`
}

/** "monthly" as "Monthly". */
export function capitalise(text: string): string {
    return text.charAt(0).toUpperCase() + text.slice(1)
}
