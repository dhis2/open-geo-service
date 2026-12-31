import {
    DataTable,
    DataTableBody,
    DataTableCell,
    DataTableColumnHeader,
    DataTableHead,
    DataTableRow,
    Tag,
} from '@dhis2/ui'
import type { ReactNode } from 'react'
import { Muted, Section } from '../../components/Page'
import { collapse, Inline } from './description'
import { parameterType, type Parameter, type Result } from './model'
import styles from './Workflows.module.css'

/** The parameters of a workflow or a process, or a line saying it takes none. A workflow's are in a tab that names them. */
export function Parameters({ parameters, what }: { parameters: Parameter[]; what: 'workflow' | 'process' }) {
    return (
        <Section title={what === 'process' && 'Parameters'}>
            {parameters.length === 0 ? (
                <Muted>This {what} takes no parameters.</Muted>
            ) : (
                <DataTable>
                    <DataTableHead>
                        <DataTableRow>
                            <DataTableColumnHeader>Name</DataTableColumnHeader>
                            <DataTableColumnHeader>Type</DataTableColumnHeader>
                            <DataTableColumnHeader>Description</DataTableColumnHeader>
                        </DataTableRow>
                    </DataTableHead>
                    <DataTableBody>
                        {parameters.map((p, index) => (
                            <DataTableRow key={p.name ?? index}>
                                <DataTableCell className={styles.nameCell}>
                                    <code className={styles.cellCode}>{p.name}</code>
                                    <div className={styles.hint}>
                                        {p.optional ? 'optional' : 'required'}
                                        {'default' in p && (
                                            <>
                                                , default{' '}
                                                <code className={styles.cellCode}>{JSON.stringify(p.default)}</code>
                                            </>
                                        )}
                                    </div>
                                </DataTableCell>
                                <DataTableCell className={styles.typeCell}>{parameterType(p.schema)}</DataTableCell>
                                <DataTableCell>
                                    <Inline text={collapse(p.description)} />
                                </DataTableCell>
                            </DataTableRow>
                        ))}
                    </DataTableBody>
                </DataTable>
            )}
        </Section>
    )
}

/** A workflow's results as tags; a dataset it publishes stands out. */
export function ResultTags({ results }: { results: Result[] }): ReactNode {
    return results.map((r) =>
        r.kind === 'publish' ? (
            <Tag key={r.label} positive>
                {r.label}
            </Tag>
        ) : (
            <Tag key={r.label}>{r.label}</Tag>
        ),
    )
}
