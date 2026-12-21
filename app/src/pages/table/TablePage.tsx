import { Button } from '@dhis2/ui'
import { useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useDatasets } from '../../api/queries'
import { useStacCollectionFiles } from '../../api/stac'
import { datasetKind } from '../../format'
import { datasetPath, stacPath } from '../datasets/dataset'
import { useFeatureNames } from '../workflows/run'
import type { OrderBy } from 'hightable'
import type { Collection } from 'open-geo-service'
import { save } from './download'
import { rowsInOrder, RowsTable, shownColumns, useFrame, useRows } from './RowsTable'
import { applyFilter, filterChoices, heading, hiddenColumns, toCsv, toGeoJson, type Filter } from './rows'
import styles from './TablePage.module.css'

/**
 * The stored rows of a published table dataset or feature collection, narrowed to one feature or
 * one period if the reader chooses. `?dataset=<id>&feature=<id>&period=<name>` opens it so, and
 * each choice writes its parameter back, as in the map viewer.
 */
export function TablePage() {
    const [params, setParams] = useSearchParams()
    const requested = params.get('dataset') ?? ''
    const datasets = useDatasets()
    // Only a published dataset is in the catalog, which is where its file is found.
    const choices = (datasets.data?.items ?? []).filter(
        (item) => datasetKind(item.itemType) !== 'raster' && stacPath(item),
    )
    const chosen = choices.find((item) => item.dataset_id === requested)
    const collection = useStacCollectionFiles(chosen && stacPath(chosen))
    // Another dataset starts unfiltered.
    const choose = (id: string) => setParams(id ? { dataset: id } : {}, { replace: true })

    const status = datasets.isPending
        ? 'Loading datasets...'
        : datasets.isError
          ? `Failed to load datasets: ${datasets.error.message}`
          : requested && !chosen
            ? `Dataset "${requested}" is not a published table or feature collection.`
            : choices.length === 0
              ? 'No published tables or feature collections found.'
              : !chosen
                ? 'Select a table or feature collection to list its rows.'
                : collection.isError
                  ? `Failed to load the dataset's collection: ${collection.error.message}`
                  : ''

    return (
        <div className={styles.container}>
            <div className={styles.bar}>
                <label htmlFor="table-dataset">Dataset</label>
                <select id="table-dataset" value={chosen ? requested : ''} onChange={(e) => choose(e.target.value)}>
                    <option value="">Select dataset...</option>
                    {choices.map((item) => (
                        <option key={item.dataset_id} value={item.dataset_id}>
                            {item.dataset_name || item.dataset_id}
                        </option>
                    ))}
                </select>
                {chosen && <Link to={datasetPath(chosen.dataset_id)}>About this dataset</Link>}
            </div>
            {status && (
                <p className={styles.status} role="status">
                    {status}
                </p>
            )}
            {chosen && collection.isSuccess && (
                <Rows
                    key={chosen.dataset_id}
                    id={chosen.dataset_id}
                    collection={collection.data}
                    byFeature={datasetKind(chosen.itemType) === 'table'}
                />
            )}
        </div>
    )
}

function Rows({ id, collection, byFeature }: { id: string; collection: Collection; byFeature: boolean }) {
    const columns = collection['table:columns']
    const [params, setParams] = useSearchParams()
    const rows = useRows(collection)
    const all = useMemo(() => rows.data ?? [], [rows.data])
    const options = useMemo(() => filterChoices(all, collection, byFeature), [all, collection, byFeature])
    // A feature or period the rows do not hold, such as from an older link, is ignored rather than
    // emptying the table behind a select that cannot show it, or a feature collection that has none.
    const feature = options.features.find((id) => id === params.get('feature')) ?? ''
    const period = options.periods.find((label) => label === params.get('period')) ?? ''
    const featureNames = useFeatureNames(options.features.length ? options.collection : null)
    const shown = useMemo(() => applyFilter(all, collection, { feature, period }), [all, collection, feature, period])
    // Over every row, not the rows shown, so columns do not come and go as the reader narrows.
    const byDefault = useMemo(() => hiddenColumns(all, collection), [all, collection])
    const [showAll, setShowAll] = useState(false)
    const hidden = useMemo(() => new Set(showAll ? [] : byDefault), [showAll, byDefault])
    const names = useMemo(() => shownColumns(shown, collection, hidden), [shown, collection, hidden])
    const data = useFrame(shown, names)
    const [sortedBy, setOrderBy] = useState<OrderBy>([])
    // A sort on a column since hidden is dropped: the frame has only the columns shown.
    const orderBy = useMemo(() => sortedBy.filter(({ column }) => names.includes(column)), [sortedBy, names])
    // What the table shows, in its order, as a file named after the dataset and the choices made.
    const download = async (format: 'csv' | 'geojson') => {
        const rows = await rowsInOrder(data, shown, orderBy)
        const filename = [id, feature, period].filter(Boolean).join('_')
        if (format === 'csv') {
            save(
                toCsv(rows, names, (name) => heading(name, columns)),
                'text/csv',
                `${filename}.csv`,
            )
        } else {
            save(toGeoJson(rows, names), 'application/geo+json', `${filename}.geojson`)
        }
    }
    const narrow = (key: keyof Filter, value: string) =>
        setParams(
            (current) => {
                const next = new URLSearchParams(current)
                if (value) {
                    next.set(key, value)
                } else {
                    next.delete(key)
                }
                return next
            },
            { replace: true },
        )

    if (rows.isPending) {
        return <p className={styles.note}>Reading the rows…</p>
    }
    if (rows.isError) {
        return <p className={styles.note}>The rows could not be read: {rows.error.message}</p>
    }
    if (all.length === 0) {
        return <p className={styles.note}>This dataset has no rows.</p>
    }
    // By name where the collection names its features, as a pipeline does.
    const features = options.features
        .map((id) => ({ id, label: featureNames[id] ?? id }))
        .sort((a, b) => a.label.localeCompare(b.label))
    const count = (n: number) => n.toLocaleString('en')
    return (
        <>
            <div className={styles.filters}>
                {features.length > 1 && (
                    <>
                        <label htmlFor="table-feature">Feature</label>
                        <select id="table-feature" value={feature} onChange={(e) => narrow('feature', e.target.value)}>
                            <option value="">All features</option>
                            {features.map(({ id, label }) => (
                                <option key={id} value={id}>
                                    {label}
                                </option>
                            ))}
                        </select>
                    </>
                )}
                {options.periods.length > 1 && (
                    <>
                        <label htmlFor="table-period">Period</label>
                        <select id="table-period" value={period} onChange={(e) => narrow('period', e.target.value)}>
                            <option value="">All periods</option>
                            {options.periods.map((name) => (
                                <option key={name} value={name}>
                                    {name}
                                </option>
                            ))}
                        </select>
                    </>
                )}
                {byDefault.length > 0 && (
                    <label className={styles.showAll}>
                        <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
                        Show all columns
                    </label>
                )}
                <span className={styles.count}>
                    {shown.length === all.length
                        ? `${count(all.length)} rows`
                        : `${count(shown.length)} of ${count(all.length)} rows`}
                </span>
                <Button small onClick={() => void download('csv')} disabled={shown.length === 0}>
                    Download CSV
                </Button>
                {collection['table:primary_geometry'] && (
                    <Button small onClick={() => void download('geojson')} disabled={shown.length === 0}>
                        Download GeoJSON
                    </Button>
                )}
            </div>
            {shown.length === 0 ? (
                <p className={styles.note}>No rows match the feature and period chosen.</p>
            ) : (
                <RowsTable
                    rows={shown}
                    names={names}
                    columns={columns}
                    data={data}
                    orderBy={orderBy}
                    onOrderByChange={setOrderBy}
                />
            )}
        </>
    )
}
