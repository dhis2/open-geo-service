import {
    Button,
    DataTable,
    DataTableBody,
    DataTableCell,
    DataTableColumnHeader,
    DataTableHead,
    DataTableRow,
    NoticeBox,
    SingleSelectField,
    SingleSelectOption,
} from '@dhis2/ui'
import { useState } from 'react'
import { Actions } from '../../../components/Actions'
import { Loaded, Muted, Section } from '../../../components/Page'
import { dateTime } from '../../../format'
import { runOnce, usePipelineAction } from '../actions'
import { useRuns, type Pipeline } from '../api'
import styles from '../Pipelines.module.css'
import { delivery } from '../words'
import { Failure } from './Fold'
import { RangeFields, type Range } from './range'
import { RunTable } from './RunTable'

export function Runs({ pipeline, range }: { pipeline: Pipeline; range: Range }) {
    const query = useRuns(pipeline.spec.id)
    const skipped = pipeline.events.skipped ?? []
    const discarded = pipeline.events.skipped_discarded ?? 0
    return (
        <Section title="Runs">
            <p className={styles.note}>
                Every run of the pipeline, by hand or after an update, executes its workflow over an explicit interval
                as a batch job, saves the result through the pipeline&apos;s export, and delivers it when the job
                finishes. A live run needs the pipeline to be live.
            </p>
            <Loaded query={query} what="the runs">
                {(data) => (data.items.length ? <RunTable pipelineId={pipeline.spec.id} runs={data.items} /> : null)}
            </Loaded>
            {skipped.length > 0 && (
                <>
                    <h3>Updates not run</h3>
                    <p className={styles.note}>
                        Dataset updates this pipeline did not run, and why. None is run later by itself; to cover one,
                        run its interval once. This is a bounded list of the most recent {pipeline.skipped_kept}, not an
                        audit trail.
                    </p>
                    {discarded > 0 && (
                        <NoticeBox>
                            {discarded} older {discarded === 1 ? 'entry was' : 'entries were'} discarded from this list,
                            the newest for an update at {dateTime(pipeline.events.skipped_discarded_through)}. The
                            updates themselves remain in the job history.
                        </NoticeBox>
                    )}
                    <div className={styles.tableWrap}>
                        <DataTable>
                            <DataTableHead>
                                <DataTableRow>
                                    {['Update', 'Dataset', 'Interval', 'Reason'].map((heading) => (
                                        <DataTableColumnHeader key={heading}>{heading}</DataTableColumnHeader>
                                    ))}
                                </DataTableRow>
                            </DataTableHead>
                            <DataTableBody>
                                {skipped.map((update) => (
                                    <DataTableRow key={update.event_id}>
                                        <DataTableCell>{dateTime(update.time)}</DataTableCell>
                                        <DataTableCell>{update.dataset_id ?? ''}</DataTableCell>
                                        <DataTableCell>
                                            {(update.intervals ?? [])
                                                .map(([start, end]) => `${start} to ${end}`)
                                                .join(', ')}
                                        </DataTableCell>
                                        <DataTableCell>{update.reason}</DataTableCell>
                                    </DataTableRow>
                                ))}
                            </DataTableBody>
                        </DataTable>
                    </div>
                </>
            )}
            <Actions action="run this pipeline">
                <RunForm pipeline={pipeline} range={range} />
            </Actions>
        </Section>
    )
}

function RunForm({ pipeline, range }: { pipeline: Pipeline; range: Range }) {
    const [start, setStart] = useState<string | null>(null)
    const [end, setEnd] = useState<string | null>(null)
    const [mode, setRunMode] = useState<'dry_run' | 'live'>('dry_run')
    const action = usePipelineAction((body: { start: string; end: string; mode: 'dry_run' | 'live' }) =>
        runOnce(pipeline.spec.id, body),
    )
    const live = delivery(pipeline.spec).mode === 'live'
    const body = { start: start ?? range.start, end: end ?? range.end }
    return (
        <form
            onSubmit={(event) => {
                event.preventDefault()
                action.mutate({ ...body, mode })
            }}
        >
            <div className={styles.formRow}>
                <RangeFields {...body} setStart={setStart} setEnd={setEnd} prefix="run" />
                <SingleSelectField
                    label="Delivery"
                    selected={mode}
                    onChange={({ selected }) => setRunMode(selected as 'dry_run' | 'live')}
                >
                    <SingleSelectOption value="dry_run" label="Dry run" />
                    <SingleSelectOption
                        value="live"
                        label={live ? 'Live' : 'Live (pipeline is not live)'}
                        disabled={!live || !pipeline.approved}
                    />
                </SingleSelectField>
            </div>
            <div className={styles.actions}>
                <Button primary type="submit" loading={action.isPending} disabled={!body.start || !body.end}>
                    Run once
                </Button>
                <Muted>
                    For a catch-up or a backfill, choose the interval. Runs in the background; this page shows the job
                    and its delivery.
                </Muted>
            </div>
            <Failure action={action} />
        </form>
    )
}
