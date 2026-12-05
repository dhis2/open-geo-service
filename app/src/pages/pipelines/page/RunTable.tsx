import {
    Button,
    DataTable,
    DataTableBody,
    DataTableCell,
    DataTableColumnHeader,
    DataTableHead,
    DataTableRow,
    Tag,
} from '@dhis2/ui'
import { type ReactNode } from 'react'
import { instanceUrl } from '../../../app/config'
import { useMayOperate } from '../../../components/Actions'
import { Muted } from '../../../components/Page'
import { dateTime } from '../../../format'
import { runAction, usePipelineAction, type RunAction } from '../actions'
import { type Run } from '../api'
import styles from '../Pipelines.module.css'
import { words } from '../words'
import { Failure } from './Fold'

const SETTLED_RESULTS = ['delivered', 'validated', 'acknowledged']
const NEEDS_OPERATOR = ['partial', 'rejected', 'unknown', 'failed', 'cancelled']

export function RunTable({ pipelineId, runs }: { pipelineId: string; runs: Run[] }) {
    const mayOperate = useMayOperate()
    const action = usePipelineAction(({ run, verb }: { run: string; verb: RunAction }) =>
        runAction(pipelineId, run, verb),
    )
    const button = (run: Run, verb: RunAction, label: string) =>
        mayOperate && (
            <Button
                small
                loading={action.isPending && action.variables?.run === run.run_id && action.variables.verb === verb}
                onClick={() => action.mutate({ run: run.run_id, verb })}
            >
                {label}
            </Button>
        )
    return (
        <>
            <Failure action={action} />
            <div className={styles.tableWrap}>
                <DataTable>
                    <DataTableHead>
                        <DataTableRow>
                            {['Submitted', 'Trigger', 'Interval', 'Mode', 'Job', 'Delivery'].map((heading) => (
                                <DataTableColumnHeader key={heading}>{heading}</DataTableColumnHeader>
                            ))}
                        </DataTableRow>
                    </DataTableHead>
                    <DataTableBody>
                        {runs.map((run) => {
                            const stopped =
                                run.submission === 'failed' ||
                                Boolean(run.job_outcome) ||
                                ['error', 'canceled'].includes(run.job_status)
                            const source = (run.source as { dataset_id?: string } | undefined)?.dataset_id
                            return (
                                <DataTableRow key={run.run_id}>
                                    <DataTableCell>{dateTime(run.submitted_at)}</DataTableCell>
                                    <DataTableCell>
                                        {words(run.trigger)} {source && <Muted>{source}</Muted>}{' '}
                                        {run.started_by && (
                                            <span title={run.started_by}>
                                                <Muted>by {run.started_by_name || run.started_by}</Muted>
                                            </span>
                                        )}
                                    </DataTableCell>
                                    <DataTableCell>
                                        {run.start} to {run.end}
                                    </DataTableCell>
                                    <DataTableCell>
                                        <Tag>{words(run.mode)}</Tag>
                                    </DataTableCell>
                                    <DataTableCell>
                                        {run.submission === 'submitted' && (
                                            <>
                                                <a href={instanceUrl(`/jobs/${run.job_id}`)}>
                                                    {run.job_id.slice(0, 8)}
                                                </a>{' '}
                                            </>
                                        )}
                                        <JobState run={run} stopped={stopped} />
                                        {run.submission !== 'submitted' && run.error && (
                                            <div className={styles.error}>{run.error}</div>
                                        )}
                                        {stopped && (
                                            <div className={styles.cellActions}>
                                                {button(run, 'retry', 'Run again')}
                                            </div>
                                        )}
                                    </DataTableCell>
                                    <DataTableCell>
                                        <DeliveryCell run={run} button={button} />
                                    </DataTableCell>
                                </DataTableRow>
                            )
                        })}
                    </DataTableBody>
                </DataTable>
            </div>
        </>
    )
}

function JobState({ run, stopped }: { run: Run; stopped: boolean }) {
    const text =
        run.submission === 'failed'
            ? 'submission failed'
            : run.submission === 'pending'
              ? `submitting${run.submission_attempts ? `, attempt ${run.submission_attempts + 1}` : ''}`
              : run.job_outcome === 'missing'
                ? 'job deleted'
                : run.job_status
    return stopped ? <Tag negative>{text}</Tag> : <Tag>{text}</Tag>
}

function DeliveryCell({ run, button }: { run: Run; button: (run: Run, verb: RunAction, label: string) => ReactNode }) {
    if (run.delivery_job_id) {
        return (
            <>
                <a href={run.links.delivery ?? undefined}>{run.delivery_status}</a>{' '}
                {run.delivery_outcome && (
                    <>
                        {['success', 'dry_run'].includes(run.delivery_outcome) ? (
                            <Tag positive>{run.delivery_outcome}</Tag>
                        ) : (
                            <Tag negative>{run.delivery_outcome}</Tag>
                        )}{' '}
                        {run.delivery_submitted !== null &&
                            run.delivery_submitted !== undefined &&
                            `${run.delivery_submitted} values, ${run.delivery_conflicts} conflicts`}
                    </>
                )}{' '}
                {run.delivery_result &&
                    (SETTLED_RESULTS.includes(run.delivery_result) ? (
                        <Tag positive>{run.delivery_result}</Tag>
                    ) : (
                        <Tag negative>{run.delivery_result}</Tag>
                    ))}
                {run.delivery_result && NEEDS_OPERATOR.includes(run.delivery_result) && (
                    <>
                        {run.error && <div className={styles.error}>{run.error}</div>}
                        <div className={styles.cellActions}>
                            {button(run, 'redeliver', 'Send again')}
                            {button(run, 'acknowledge', 'Checked at the destination')}
                        </div>
                    </>
                )}
            </>
        )
    }
    if (run.submission !== 'submitted' || run.job_outcome) {
        return <Muted>nothing to deliver</Muted>
    }
    return (
        <>
            {run.delivery === 'held' ? (
                <>
                    <Tag>held</Tag> <Muted>until the pipeline is resumed{run.mode === 'live' ? ' and live' : ''}</Muted>
                </>
            ) : run.delivery === 'failed' ? (
                <Tag negative>hand-off failed</Tag>
            ) : run.error ? (
                <Muted>
                    retrying (attempt {run.delivery_attempts}): {run.error}
                </Muted>
            ) : null}
            {run.delivery === 'failed' && run.error && <div className={styles.error}>{run.error}</div>}
            {run.job_status === 'finished' ? (
                <div className={styles.cellActions}>{button(run, 'deliver', 'Deliver')}</div>
            ) : (
                <>
                    {' '}
                    <Muted>after the job finishes</Muted>
                </>
            )}
        </>
    )
}
