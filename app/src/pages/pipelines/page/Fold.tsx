import { NoticeBox } from '@dhis2/ui'
import { type ReactNode, useState } from 'react'
import styles from '../Pipelines.module.css'

/**
 * A card whose body folds away, open from the start when it needs attention. Its header carries the
 * verdict: green for `pass`, red for `fail`, so a green one can stay closed. `open` sets only how
 * it starts: a verdict that changes while the reader looks, such as a dry run that passes, does
 * not fold away the result they asked for.
 */
export function Fold({
    id,
    heading,
    summary,
    open,
    state,
    children,
}: {
    id: string
    heading: string
    summary?: ReactNode
    open?: boolean
    state?: 'pass' | 'fail'
    children: ReactNode
}) {
    const [startsOpen] = useState(open)
    return (
        <details className={styles.fold} id={id} open={startsOpen}>
            <summary className={state && styles[state]}>
                <span className={styles.marker} aria-hidden="true" />
                <h2>{heading}</h2>
                {summary}
            </summary>
            <div className={styles.foldBody}>{children}</div>
        </details>
    )
}

export function Failure({ action }: { action: { error: Error | null } }) {
    if (!action.error) {
        return null
    }
    return (
        <NoticeBox error title="Refused">
            {action.error.message}
        </NoticeBox>
    )
}
