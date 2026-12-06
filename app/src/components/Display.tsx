import styles from './Display.module.css'

type DisplaySpec = { range?: unknown; midpoint?: unknown } | null | undefined
type ClassSpec = { value: string | number; label: string; color?: string | null }

/** How each `sync.kind` of a template updates, as the pages say it. */
export const UPDATES: Record<string, string> = {
    temporal: 'New periods are added as the source publishes them',
    release: 'Replaced when the source issues a new release',
    static: 'Does not update',
}

// What each statistic a display range may name means, shown on hover.
const STATISTICS: Record<string, string> = {
    min: 'Minimum',
    max: 'Maximum',
    mean: 'Mean',
    p2: '2nd percentile',
    p5: '5th percentile',
    p25: '25th percentile',
    p50: 'Median (50th percentile)',
    p75: '75th percentile',
    p95: '95th percentile',
    p98: '98th percentile',
}

/**
 * The range as the template states it: `0 – 20`, `p2 – p98`, or `0 – p98 (centred on 0)`. The
 * rule rather than today's values: those come from the dataset's statistics, which the map
 * viewer reads.
 */
export function RangeLabel({ display }: { display: DisplaySpec }) {
    const declared = display?.range
    const valid =
        Array.isArray(declared) &&
        declared.length === 2 &&
        declared.every(
            (end) =>
                (typeof end === 'number' && Number.isFinite(end)) || (typeof end === 'string' && end in STATISTICS),
        )
    // The server's default when a template states none (shared/display.py).
    const spec: (number | string)[] = valid ? (declared as (number | string)[]) : ['p2', 'p98']
    const midpoint = typeof display?.midpoint === 'number' ? display.midpoint : null
    // Only a range with a measured end is centred; two numbers are used as written.
    const centred = midpoint !== null && spec.some((end) => typeof end === 'string')
    return (
        <>
            {spec.map((end, index) => (
                <span key={index}>
                    {index > 0 && ' – '}
                    {typeof end === 'number' ? String(end) : <abbr title={STATISTICS[end]}>{end}</abbr>}
                </span>
            ))}
            {centred && ` (centred on ${midpoint})`}
        </>
    )
}

/**
 * A categorical template's classes, label and colour, shown in place of the display range and
 * colour scale, which a categorical dataset does not use.
 */
export function ClassLegend({ classes }: { classes: ClassSpec[] }) {
    return (
        <details className={styles.classes}>
            <summary>Classes ({classes.length})</summary>
            <ul>
                {classes.map((item) => (
                    <li key={item.value}>
                        <span className={styles.swatch} style={{ background: item.color ?? 'transparent' }} />
                        {item.label}
                    </li>
                ))}
            </ul>
        </details>
    )
}
