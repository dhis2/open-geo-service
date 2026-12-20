import { useQuery } from '@tanstack/react-query'
import HighTable, { stringify, type ColumnConfiguration, type DataFrame, type OrderBy } from 'hightable'
import { arrayDataFrame, sortableDataFrame } from 'hightable/dataframe'
import 'hightable/src/HighTable.css'
import { useMemo, type ReactNode } from 'react'
import type { Collection, Row, TableColumn } from 'open-geo-service'
import { geoService } from '../../api/stac'
import { cellText, columnOrder, heading } from './rows'
import styles from './TablePage.module.css'

/**
 * The rows of a table dataset's or feature collection's Parquet file, its collection's `data`
 * asset, read whole in the browser with each period named beside its first day.
 */
export function useRows(collection: Collection) {
    return useQuery({
        queryKey: ['rows', collection.assets?.data?.href],
        queryFn: () => geoService().rows(collection),
        staleTime: Infinity,
    })
}

/** The columns of `rows` shown, in order: every column but the `hidden` ones. */
export function shownColumns(rows: Row[], columns: TableColumn[] | undefined, hidden: Set<string>): string[] {
    return columnOrder(rows[0] ?? {}, columns).filter((name) => !hidden.has(name))
}

/**
 * The rows as a frame HighTable draws and sorts by any of the columns `names`, which the page
 * also reads in the reader's order for a download (`rowsInOrder`).
 */
export function useFrame(rows: Row[], names: string[]): DataFrame {
    // The array frame's columns are not marked sortable: the wrapper sorts only the columns its
    // source cannot, and passes a sort on the others through to it unsorted.
    return useMemo(
        () =>
            sortableDataFrame(arrayDataFrame(rows, undefined, { columnDescriptors: names.map((name) => ({ name })) })),
        [rows, names],
    )
}

/** The rows of `data`, read from `rows`, in the order `orderBy` sorts them, as the table shows them. */
export async function rowsInOrder(data: DataFrame, rows: Row[], orderBy: OrderBy): Promise<Row[]> {
    await data.fetch?.({ rowStart: 0, rowEnd: data.numRows, orderBy })
    return rows.map((_, index) => rows[data.getRowNumber({ row: index, orderBy })?.value ?? index]!)
}

/** Rows in a table that draws only the rows in view, sorted by a column heading. */
export function RowsTable({
    rows,
    names,
    columns,
    data,
    orderBy,
    onOrderByChange,
}: {
    rows: Row[]
    names: string[]
    columns: TableColumn[] | undefined
    data: DataFrame
    orderBy: OrderBy
    onOrderByChange: (orderBy: OrderBy) => void
}) {
    const configuration = useMemo(() => headings(rows, names, columns), [rows, names, columns])
    return (
        <div className={styles.rows}>
            <HighTable
                data={data}
                columnConfiguration={configuration}
                orderBy={orderBy}
                onOrderByChange={onOrderByChange}
                focus={false}
                stringify={(value) =>
                    value === null || typeof value === 'object' ? cellText(value) : stringify(value)
                }
            />
        </div>
    )
}

/**
 * Each column headed by its name, and its unit where the collection declares one; its description,
 * where the collection gives one, is the heading's tooltip. A column of numbers is right-aligned.
 */
function headings(rows: Row[], names: string[], columns: TableColumn[] | undefined): ColumnConfiguration {
    const declared = new Map((columns ?? []).map((column) => [column.name, column]))
    return Object.fromEntries(
        names.map((name) => {
            const { description } = declared.get(name) ?? {}
            const label = heading(name, columns)
            return [
                name,
                {
                    className: numeric(rows, name) ? styles.number : undefined,
                    headerComponent: (controls: ReactNode) => (
                        <>
                            <span title={description}>{label}</span>
                            {controls}
                        </>
                    ),
                },
            ]
        }),
    )
}

/** Whether every value of the column `name` is a number, with at least one. */
function numeric(rows: Row[], name: string): boolean {
    const values = rows.map((row) => row[name]).filter((value) => value !== null && value !== undefined)
    return values.length > 0 && values.every((value) => typeof value === 'number')
}
