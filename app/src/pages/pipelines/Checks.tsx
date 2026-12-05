import { Tag } from '@dhis2/ui'
import styles from './Pipelines.module.css'

type Check = { id: string; status: 'pass' | 'fail' | 'skip'; message: string }

/** Validation checks, each with its verdict. */
export function CheckList({ checks }: { checks: Check[] }) {
    return (
        <ul className={styles.checks}>
            {checks.map((check) => (
                <li key={check.id}>
                    {check.status === 'pass' ? (
                        <Tag positive>pass</Tag>
                    ) : check.status === 'fail' ? (
                        <Tag negative>fail</Tag>
                    ) : (
                        <Tag>skip</Tag>
                    )}
                    <span>
                        <strong className={styles.mono}>{check.id}</strong>
                        <small>{check.message}</small>
                    </span>
                </li>
            ))}
        </ul>
    )
}
