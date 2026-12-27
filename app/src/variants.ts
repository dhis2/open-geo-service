/**
 * Datasets and data sources gathered with their variants: the same variable from the same source
 * at another period or with another temporal statistic. A dataset template names the one it is a
 * variant of (`variant_of`), and the web interface lists a group as one entry.
 */

/** The dataset a group is named by: `id`, or the one its `variant_of` leads to. */
export function mainOf(id: string, variantOf: (id: string) => string | undefined): string {
    const seen = new Set([id])
    let current = id
    for (let next = variantOf(current); next && !seen.has(next); next = variantOf(current)) {
        seen.add(next)
        current = next
    }
    return current
}

export type Grouped<T> = { item: T; variants: T[] }

/**
 * Each group of `items` as one entry, where its first member stands: headed by the dataset the
 * group is named by when it is among them, else by the first. A dataset without variants is a
 * group of one.
 */
export function groupVariants<T>(items: T[], idOf: (item: T) => string, groupOf: (id: string) => string): Grouped<T>[] {
    const members = new Map<string, T[]>()
    for (const item of items) {
        const group = groupOf(idOf(item))
        members.set(group, [...(members.get(group) ?? []), item])
    }
    const head = (group: string) => {
        const all = members.get(group) ?? []
        return all.find((item) => idOf(item) === group) ?? all[0]
    }
    return [...members.keys()].map((group) => ({
        item: head(group) as T,
        variants: (members.get(group) ?? []).filter((item) => item !== head(group)),
    }))
}

/** The statistic over time in CF cell methods, such as `maximum` in `time: maximum`. */
export function statisticOf(cellMethods: string | null | undefined): string | null {
    return /(?:^|\s)(?:time|t):\s*([a-z_]+)/.exec(cellMethods ?? '')?.[1] ?? null
}

/**
 * What tells each variant of a group apart, such as `daily maximum`: its period and statistic,
 * or its name where those do not.
 */
export function variantLabels(variants: { name: string; period: string | null; statistic: string | null }[]): string[] {
    const labels = variants.map((v) => [v.period, v.statistic].filter(Boolean).join(' '))
    return labels.map((label, i) =>
        label && labels.filter((other) => other === label).length === 1 ? label : variants[i]!.name,
    )
}
