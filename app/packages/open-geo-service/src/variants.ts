import type { Collection } from './stac.js'

/**
 * One dataset of a group: the same variable from the same source at another period or with
 * another temporal statistic, such as a daily maximum beside a daily mean.
 */
export type Variant = {
    title: string
    /** The time dimension's step, an ISO 8601 duration such as `P1D`; null without a regular one. */
    period: string | null
    /** The CF cell method over time, such as `mean`, `maximum` or `sum`; null when none is declared. */
    statistic: string | null
    collection: Collection
}

// `time: maximum`, or `t: mean` from a store that names its axis `t`, among other methods.
const TIME_METHOD = /(?:^|\s)(?:time|t):\s*([a-z_]+)/

/** What tells one variant of a group from the others, read from its collection. */
export function describeVariant(collection: Collection): Variant {
    const dimensions = Object.values(collection['cube:dimensions'] ?? {})
    const step = dimensions.find((dimension) => dimension.type === 'temporal')?.step
    const variables = Object.values(collection['cube:variables'] ?? {}).filter(
        (variable) => (variable.type ?? 'data') === 'data',
    )
    const methods = variables.flatMap((variable) => variable['cf:cell_methods'] ?? [])
    const statistic = methods.map((method) => TIME_METHOD.exec(method)?.[1]).find(Boolean) ?? null
    return {
        title: collection.title ?? collection.id ?? '',
        period: typeof step === 'string' ? step : null,
        statistic,
        collection,
    }
}
