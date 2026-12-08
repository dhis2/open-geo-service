import { Button, Tag } from '@dhis2/ui'
import { useState } from 'react'
import { Actions } from '../../../components/Actions'
import { Muted } from '../../../components/Page'
import { dateTime } from '../../../format'
import { dryRun, usePipelineAction } from '../actions'
import { type Pipeline } from '../api'
import styles from '../Pipelines.module.css'
import { DryRunResult } from './DryRunResult'
import { Failure, Fold } from './Fold'
import { RangeFields, type Range } from './range'

export function DryRunFold({ pipeline, range }: { pipeline: Pipeline; range: Range }) {
    const dry = pipeline.dry_run
    const state = !dry ? 'none' : pipeline.approved ? 'pass' : 'fail'
    return (
        <Fold
            id="dry-run"
            heading="Dry run"
            open={state !== 'pass'}
            state={state === 'none' ? undefined : state}
            summary={
                !dry ? (
                    <Tag>not run</Tag>
                ) : pipeline.approved ? (
                    <>
                        <Tag positive>passed</Tag>
                        <Muted>approves the current bindings, {dateTime(dry.ran_at)}</Muted>
                    </>
                ) : dry.passed ? (
                    <>
                        <Tag negative>stale</Tag>
                        <Muted>passed for earlier bindings; dry-run again</Muted>
                    </>
                ) : (
                    <>
                        <Tag negative>failed</Tag>
                        <Muted>
                            {dry.withheld
                                ? 'its details are withheld'
                                : (dry.error ?? 'the destination did not accept it')}
                        </Muted>
                    </>
                )
            }
        >
            <p className={styles.note}>
                Runs the pipeline over the range below without storing anything at the destination: its workflow is
                executed, the result rendered through the destination and, where the destination supports it, submitted
                as a dry run, validated there and stored nowhere. A passed dry run approves these exact bindings for
                live delivery; changing the workflow, its arguments or the destination needs a new one.
            </p>
            {dry && <DryRunResult dry={dry} pipeline={pipeline} />}
            <Actions action="run a dry run">
                <DryRunForm pipelineId={pipeline.spec.id} range={range} />
            </Actions>
        </Fold>
    )
}

function DryRunForm({ pipelineId, range }: { pipelineId: string; range: Range }) {
    const [start, setStart] = useState<string | null>(null)
    const [end, setEnd] = useState<string | null>(null)
    const action = usePipelineAction((body: Range) => dryRun(pipelineId, body))
    const body = { start: start ?? range.start, end: end ?? range.end }
    return (
        <form
            onSubmit={(event) => {
                event.preventDefault()
                action.mutate(body)
            }}
        >
            <div className={styles.formRow}>
                <RangeFields {...body} setStart={setStart} setEnd={setEnd} prefix="dry-run" />
                <div className={styles.actions}>
                    <Button primary type="submit" loading={action.isPending} disabled={!body.start || !body.end}>
                        Run dry run
                    </Button>
                    <Muted>Runs synchronously; a long range takes a while.</Muted>
                </div>
            </div>
            <Failure action={action} />
        </form>
    )
}
