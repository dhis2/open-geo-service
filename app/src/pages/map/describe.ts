import type { Collection } from 'open-geo-service'

// How the map's panel and popups name a dataset and a feature.

/** Who made the data; the instance is listed too, as its processor and host. */
export function sourceOf(collection: Collection): string {
    const all = collection.providers ?? []
    const producers = all.filter((p) => p.roles?.includes('producer'))
    return [...new Set((producers.length ? producers : all).map((p) => p.name).filter(Boolean))].join(', ') || '—'
}

/**
 * The licence a reader may use the data under. `other` is what an undeclared licence publishes,
 * so it reads "not declared" rather than like the name of a licence.
 */
export function licenceOf(collection: Collection): { label: string; href?: string } {
    const link = (collection.links ?? []).find((item) => item.rel === 'license')
    const licence = collection.license
    const label = !licence || licence === 'other' ? (link?.title ?? 'not declared') : licence
    return { label, href: link?.href }
}

/** How a feature reads: its `name` property, else its first text property. */
export function featureLabel(properties: Record<string, unknown>): string {
    if (properties.name) {
        return String(properties.name)
    }
    const text = Object.values(properties).find((value) => typeof value === 'string' && value)
    return typeof text === 'string' ? text : ''
}
