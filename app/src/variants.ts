import { capitalise } from './format'

/**
 * Data sources gathered with their variants: the same variable from the same source at another
 * period or with another temporal statistic. A dataset template names the one it is a variant of
 * (`variant_of`), and the datasets to add list a group as one entry.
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
 * Each group of `items` as one entry, where its first member stands: headed by the item whose id
 * (`idOf`) names the group (`groupOf`) when it is among them, else by the first. An item without
 * variants is a group of one.
 */
export function groupVariants<T>(items: T[], idOf: (item: T) => string, groupOf: (item: T) => string): Grouped<T>[] {
    const members = new Map<string, T[]>()
    for (const item of items) {
        const group = groupOf(item)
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

/**
 * What tells each variant of a group apart, such as `Daily maximum`: its period and statistic,
 * or its name where it has neither or one before it has the same. A sum reads as a total.
 */
export function variantLabels(variants: { name: string; period: string | null; statistic: string | null }[]): string[] {
    const labels = variants.map((v) =>
        [v.period, v.statistic === 'sum' ? 'total' : v.statistic].filter(Boolean).join(' '),
    )
    return labels.map((label, i) => (label && labels.indexOf(label) === i ? capitalise(label) : variants[i]!.name))
}
