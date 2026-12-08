import { Button, Tag } from '@dhis2/ui'
import { Actions } from '../../../components/Actions'
import { Muted } from '../../../components/Page'
import { dateTime } from '../../../format'
import { usePipelineAction, validate } from '../actions'
import { type Pipeline } from '../api'
import { CheckList } from '../Checks'
import styles from '../Pipelines.module.css'
import { Failure, Fold } from './Fold'

export function ValidationFold({ pipeline }: { pipeline: Pipeline }) {
    const validation = pipeline.validation
    const action = usePipelineAction(() => validate(pipeline.spec.id))
    const failed = validation?.checks.filter((check) => check.status === 'fail').length ?? 0
    return (
        <Fold
            id="validation"
            heading="Validation"
            open={!validation?.valid}
            state={validation ? (validation.valid ? 'pass' : 'fail') : undefined}
            summary={
                validation ? (
                    <>
                        {validation.valid ? <Tag positive>valid</Tag> : <Tag negative>invalid</Tag>}
                        <Muted>
                            {validation.valid ? 'every check passed' : `${failed} check(s) failed`},{' '}
                            {dateTime(validation.checked_at)}
                        </Muted>
                    </>
                ) : (
                    <Tag>not checked</Tag>
                )
            }
        >
            <p className={styles.note}>
                Checked when the pipeline was saved. The workflow, its inputs and the destination can all change
                afterwards, so re-check before relying on an old result. Going live always re-checks.
            </p>
            {validation && (
                <>
                    <CheckList checks={validation.checks} />
                    <p className={styles.note}>Checked {dateTime(validation.checked_at)}.</p>
                </>
            )}
            <Actions action="re-check this pipeline">
                <div className={styles.actions}>
                    <Button loading={action.isPending} onClick={() => action.mutate(undefined)}>
                        Re-check
                    </Button>
                </div>
                <Failure action={action} />
            </Actions>
        </Fold>
    )
}
