import styles from './ViewSwitch.module.css'

/** How a list page shows its items, as two joined buttons; the selected one is tinted as the rail's current page. */
export function ViewSwitch<T extends string>({
    options,
    selected,
    onChange,
}: {
    options: { label: string; value: T }[]
    selected: T
    onChange: (value: T) => void
}) {
    return (
        <div className={styles.switch} role="group" aria-label="View">
            {options.map((option) => (
                <button
                    key={option.value}
                    type="button"
                    aria-pressed={option.value === selected}
                    onClick={() => onChange(option.value)}
                >
                    {option.label}
                </button>
            ))}
        </div>
    )
}

/** Which items a list shows, as "Showing 1–24 of 349"; nothing when none match. */
export function showing(start: number, count: number, total: number): string {
    return total > 0 ? `Showing ${start + 1}–${start + count} of ${total}` : ''
}
