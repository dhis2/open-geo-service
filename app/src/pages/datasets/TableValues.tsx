import { DataTable, DataTableBody, DataTableCell, DataTableColumnHeader, DataTableHead, DataTableRow } from '@dhis2/ui'
import { useQuery } from '@tanstack/react-query'
import { api, ApiError, unwrap, type Schemas } from '../../api/client'
import { instanceUrl } from '../../app/config'
import { Loaded, Section } from '../../components/Page'
import type { Dataset } from './dataset'
import styles from './DatasetPage.module.css'

/** A table dataset's latest value of each feature, from GET /tables/{id}/latest, and where to read all its rows. */
export function TableValues({ dataset }: { dataset: Dataset }) {
    const id = dataset.dataset_id
    const query = useQuery({
        queryKey: ['table-latest', id],
        queryFn: async () => {
            try {
                return await unwrap(api.GET('/tables/{dataset_id}/latest', { params: { path: { dataset_id: id } } }))
            } catch (error) {
                // A table with no rows written yet.
                if (error instanceof ApiError && error.status === 404) {
                    return null
                }
                throw error
            }
        },
    })
    return (
        <Loaded query={query} what="the latest values">
            {(preview) => <Values preview={preview} id={id} published={dataset.publication.status === 'published'} />}
        </Loaded>
    )
}

function Values({
    preview,
    id,
    published,
}: {
    preview: Schemas['TablePreview'] | null
    id: string
    published: boolean
}) {
    const rows = preview?.values
    const rowsPath = instanceUrl(`/tables/${encodeURIComponent(id)}/rows`)
    const note = (
        <p className={styles.note}>
            {preview && preview.row_count > 0 ? (
                <>
                    {preview.more > 0 && `${preview.more} more latest values. `}
                    {preview.row_count} rows in all
                    {published && (
                        <>
                            , as <a href={`${rowsPath}?format=csv`}>CSV</a> or <a href={rowsPath}>JSON</a>
                        </>
                    )}
                    .
                </>
            ) : (
                'This table has no rows yet.'
            )}
        </p>
    )
    if (!rows || !preview) {
        return <Section title="Values">{note}</Section>
    }
    // A column only where it tells the rows apart, or says something: one period or one series
    // for every row goes in the heading, and a pipeline's rows have no coverage.
    const periods = preview.periods ?? []
    const series = [...new Set(rows.map((row) => row.series))]
    const hasCoverage = rows.some((row) => row.coverage !== null && row.coverage !== undefined)
    const title =
        'Latest value of each feature' +
        (periods.length === 1 ? `, ${periods[0]}` : '') +
        (series.length === 1 && series[0] ? ` (${series[0]})` : '')
    return (
        <Section title={title}>
            <DataTable>
                <DataTableHead>
                    <DataTableRow>
                        <DataTableColumnHeader>Feature</DataTableColumnHeader>
                        {periods.length > 1 && <DataTableColumnHeader>Period</DataTableColumnHeader>}
                        {series.length > 1 && <DataTableColumnHeader>Value of</DataTableColumnHeader>}
                        <DataTableColumnHeader align="right">
                            Value{preview.unit ? ` (${preview.unit})` : ''}
                        </DataTableColumnHeader>
                        {hasCoverage && <DataTableColumnHeader align="right">Coverage</DataTableColumnHeader>}
                    </DataTableRow>
                </DataTableHead>
                <DataTableBody>
                    {rows.map((row, index) => (
                        <DataTableRow key={index}>
                            <DataTableCell>
                                <span title={row.feature_id}>{row.feature}</span>
                            </DataTableCell>
                            {periods.length > 1 && <DataTableCell>{row.period}</DataTableCell>}
                            {series.length > 1 && <DataTableCell>{row.series}</DataTableCell>}
                            <DataTableCell align="right">
                                {row.value === null ? 'No value' : String(Number(row.value.toPrecision(6)))}
                            </DataTableCell>
                            {hasCoverage && (
                                <DataTableCell align="right">
                                    {row.coverage === null || row.coverage === undefined
                                        ? ''
                                        : `${Math.round(row.coverage * 100)}%`}
                                </DataTableCell>
                            )}
                        </DataTableRow>
                    ))}
                </DataTableBody>
            </DataTable>
            {note}
        </Section>
    )
}
