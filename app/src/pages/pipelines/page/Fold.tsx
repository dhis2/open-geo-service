import { NoticeBox } from '@dhis2/ui'
import { type ReactNode } from 'react'
import styles from '../Pipelines.module.css'

/** A card whose body folds away, open from the start when it needs attention. */
export function Fold({
    id,
    heading,
    summary,
    open,
    children,
}: {
    id: string
    heading: string
    summary?: ReactNode
    open?: boolean
    children: ReactNode
}) {
    return (
        <details className={styles.fold} id={id} open={open}>
            <summary>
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
