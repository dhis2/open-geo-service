import { Tag } from '@dhis2/ui'
import styles from './StageTag.module.css'

/** How far a dataset without data is, by its latest job. */
export type Stage = 'not added' | 'adding' | 'failed'

export function StageTag({ stage }: { stage: Stage }) {
    return (
        <Tag
            neutral={stage === 'adding'}
            negative={stage === 'failed'}
            className={stage === 'not added' ? styles.notAdded : undefined}
        >
            {stage}
        </Tag>
    )
}
