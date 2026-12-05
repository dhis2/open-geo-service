import {
    DataTable,
    DataTableBody,
    DataTableCell,
    DataTableColumnHeader,
    DataTableHead,
    DataTableRow,
    NoticeBox,
} from '@dhis2/ui'
import { Facts } from '../../../components/Page'
import { dateTime } from '../../../format'
import { type DryRun, type Pipeline } from '../api'
import styles from '../Pipelines.module.css'

type Report = {
    outcome?: string
    message?: string
    submitted?: number
    imported?: number
    updated?: number
    ignored?: number
    conflicts?: { object?: string; value?: string }[]
}

function approval(pipeline: Pipeline): string {
    if (pipeline.approved) return 'approves the current bindings'
    if (pipeline.dry_run?.passed) return 'passed for earlier bindings; dry-run again'
    return 'not passed'
}

export function DryRunResult({ dry, pipeline }: { dry: DryRun; pipeline: Pipeline }) {
    if (dry.withheld) {
        return (
            <>
                <p className={styles.note}>
                    This dry run read a restricted dataset you may not read, so only whether it passed is shown.
                </p>
                <Facts
                    rows={[
                        ['Range', `${dry.start} to ${dry.end}`],
                        ['Approval', approval(pipeline)],
                    ]}
                />
                <p className={styles.note}>Ran {dateTime(dry.ran_at)}.</p>
            </>
        )
    }
    if (dry.error) {
        return (
            <>
                <NoticeBox error title="The dry run failed">
                    {dry.error}
                </NoticeBox>
                <p className={styles.note}>Ran {dateTime(dry.ran_at)}.</p>
            </>
        )
    }
    const report = dry.report as Report | null | undefined
    const sample = dry.sample ?? []
    const columns = sample.length ? Object.keys(sample[0] ?? {}) : []
    return (
        <>
            <div className={styles.stats}>
                <div>
                    <strong>{dry.values}</strong>
                    <span>values</span>
                </div>
                <div>
                    <strong>{dry.periods?.length ?? 0}</strong>
                    <span>periods</span>
                </div>
                {report && (
                    <div>
                        <strong>{report.conflicts?.length ?? 0}</strong>
                        <span>conflicts</span>
                    </div>
                )}
            </div>
            <div className={styles.resultFacts}>
                <Facts
                    rows={[
                        ['Range', `${dry.start} to ${dry.end}`],
                        [
                            'Destination outcome',
                            report
                                ? `${report.outcome ?? ''}${report.message ? `: ${report.message}` : ''}`
                                : dry.rendered_only
                                  ? 'rendered only; this destination cannot validate a dry run'
                                  : null,
                        ],
                        [
                            'Counts',
                            report
                                ? `submitted ${report.submitted}, would import ${report.imported}, would update ${report.updated}, ignored ${report.ignored}`
                                : null,
                        ],
                        ['Approval', approval(pipeline)],
                    ]}
                />
            </div>
            {report?.conflicts?.length ? (
                <div className={styles.tableWrap}>
                    <DataTable>
                        <DataTableHead>
                            <DataTableRow>
                                <DataTableColumnHeader>Object</DataTableColumnHeader>
                                <DataTableColumnHeader>Value</DataTableColumnHeader>
                            </DataTableRow>
                        </DataTableHead>
                        <DataTableBody>
                            {report.conflicts.map((conflict, index) => (
                                <DataTableRow key={index}>
                                    <DataTableCell>
                                        <span className={styles.mono}>{conflict.object}</span>
                                    </DataTableCell>
                                    <DataTableCell>{conflict.value}</DataTableCell>
                                </DataTableRow>
                            ))}
                        </DataTableBody>
                    </DataTable>
                </div>
            ) : null}
            {sample.length > 0 && (
                <>
                    <p className={styles.note}>
                        A sample of {sample.length} of the {dry.values} values, as the destination picked them; the
                        whole payload was {report ? 'submitted' : 'rendered'}.
                    </p>
                    <div className={`${styles.tableWrap} ${styles.compact}`}>
                        <DataTable>
                            <DataTableHead>
                                <DataTableRow>
                                    {columns.map((column) => (
                                        <DataTableColumnHeader key={column}>{column}</DataTableColumnHeader>
                                    ))}
                                </DataTableRow>
                            </DataTableHead>
                            <DataTableBody>
                                {sample.map((row, index) => (
                                    <DataTableRow key={index}>
                                        {columns.map((column) => (
                                            <DataTableCell key={column}>
                                                <SampleCell cell={row[column]} />
                                            </DataTableCell>
                                        ))}
                                    </DataTableRow>
                                ))}
                            </DataTableBody>
                        </DataTable>
                    </div>
                </>
            )}
            <p className={styles.note}>Ran {dateTime(dry.ran_at)}.</p>
        </>
    )
}

/** A sample value; one the destination named is shown by its name, with its id on hover. */
function SampleCell({ cell }: { cell: unknown }) {
    if (cell && typeof cell === 'object' && 'label' in cell) {
        const named = cell as { label?: unknown; value?: unknown }
        return <span title={String(named.value ?? '')}>{String(named.label ?? '')}</span>
    }
    return <>{cell === null || cell === undefined ? '' : String(cell)}</>
}
