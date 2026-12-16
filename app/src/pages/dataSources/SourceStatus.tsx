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
 * Whether a data source is held, and for a derived one not created yet what must be fixed before it
 * can be, the same on the list and on its page.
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
    // Ready or waiting for its inputs is the normal state of a derived dataset, as not ingested yet is
    // of a fetched one: no pill, and its page says what to do.
    if (!derived || !status || status === 'ready' || status === 'waiting_for_input') {
        return null
    }
    return <Tag className={[styles.warning, className].filter(Boolean).join(' ')}>{BROKEN[status]}</Tag>
}
