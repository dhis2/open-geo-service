import { Tag } from '@dhis2/ui'
import type { DataSource } from './dataSource'
import styles from './SourceStatus.module.css'

/** Why a derived data source cannot be created yet: something to fix, marked as a warning. */
const BROKEN = {
    missing_recipe: 'missing recipe',
    missing_workflow: 'missing workflow',
    invalid_workflow: 'invalid workflow',
}

/**
 * What must be fixed before a derived dataset can be created, the same in the catalog and on its
 * page. Ready or waiting for its inputs is its normal state: no pill, and its page says what to do.
 */
export function SourceStatus({ status, className }: { status: DataSource['status']; className?: string }) {
    if (!status || status === 'ready' || status === 'waiting_for_input') {
        return null
    }
    return <Tag className={[styles.warning, className].filter(Boolean).join(' ')}>{BROKEN[status]}</Tag>
}
