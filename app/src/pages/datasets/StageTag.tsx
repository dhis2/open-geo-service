import { Tag } from '@dhis2/ui'
import styles from './StageTag.module.css'

/** How far a dataset without data is, by its latest job. */
export type Stage = 'not added' | 'adding' | 'failed'

const STYLE: Partial<Record<Stage | 'added', string>> = { 'not added': styles.notAdded, adding: styles.adding }

export function StageTag({ stage, className }: { stage: Stage | 'added'; className?: string }) {
    return (
        <Tag
            positive={stage === 'added'}
            neutral={stage === 'adding'}
            negative={stage === 'failed'}
            className={[className, STYLE[stage]].filter(Boolean).join(' ')}
        >
            {stage}
        </Tag>
    )
}
