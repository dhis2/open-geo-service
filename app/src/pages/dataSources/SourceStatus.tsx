import { Tag } from '@dhis2/ui'
import type { DataSource } from './dataSource'
import styles from './SourceStatus.module.css'

/** Why a derived data source cannot be created yet: something to fix, marked as a warning. */
const BROKEN = {
    missing_recipe: 'Missing recipe',
    missing_workflow: 'Missing workflow',
    invalid_workflow: 'Invalid workflow',
}

/**
 * Whether a data source is held, and for a derived one not created yet what stops it, the same on
 * the list and on its page. Nothing when it can be fetched or created now: there is nothing to say.
 */
export function SourceStatus({
    derived,
    status,
    held,
    className,
}: {
    derived: boolean
    status: DataSource['status']
    held: boolean
    className?: string
}) {
    if (held) {
        return (
            <Tag positive className={className}>
                {derived ? 'Created' : 'Ingested'}
            </Tag>
        )
    }
    if (!derived || !status || status === 'ready') {
        return null
    }
    // Waiting on its inputs is the normal state of a derived dataset, so it is grey, not a warning.
    if (status === 'waiting_for_input') {
        return <Tag className={className}>Waiting for input</Tag>
    }
    return <Tag className={[styles.warning, className].filter(Boolean).join(' ')}>{BROKEN[status]}</Tag>
}
