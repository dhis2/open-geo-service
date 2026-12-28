import {
    Button,
    Card,
    DataTable,
    DataTableBody,
    DataTableCell,
    DataTableColumnHeader,
    DataTableHead,
    DataTableRow,
    Input,
    SingleSelect,
    SingleSelectOption,
    Tag,
} from '@dhis2/ui'
import { useMemo, useState } from 'react'
import { unitLabel } from 'open-geo-service'
import { Link, useLocation, useMatch, useNavigate, useSearchParams } from 'react-router-dom'
import type { Schemas } from '../../api/client'
import { useAccount, useDatasets, useDataSources } from '../../api/queries'
import { instanceUrl } from '../../app/config'
import { Loaded, PageHeader } from '../../components/Page'
import { showing, ViewSwitch } from '../../components/ViewSwitch'
import { datasetKind, periodRange, type DatasetKind } from '../../format'
import { AddCatalog } from './AddCatalog'
import { isDerived, originOf, type DataSource } from './dataSource'
import styles from './DatasetsPage.module.css'
import { StageTag } from './StageTag'

type Dataset = {
    id: string
    name: string
    kind: DatasetKind
    origin: ReturnType<typeof originOf>
    status: 'published' | 'unpublished' | 'adding' | 'failed'
    period: string | null
    periodType: string | null
    units: string | null
    source: string | null
    description: string | null
    thumbnail: string | null
    search: string
}

/**
 * The datasets this instance holds or is adding, from GET /datasets, with the catalog of those it
 * can add over them at /add-dataset. The filters are kept in the address, under the catalog too.
 */
export function DatasetsPage() {
    const query = useDatasets({ follow: true })
    const navigate = useNavigate()
    const { search } = useLocation()
    const adding = useMatch('/add-dataset')
    const reader = useAccount().data?.actions_closed === 'reader'
    return (
        <>
            <PageHeader
                title="Datasets"
                lead="Data this instance holds."
                actions={
                    !reader && (
                        <Button primary onClick={() => navigate({ pathname: '/add-dataset', search })}>
                            Add dataset
                        </Button>
                    )
                }
            />
            <Loaded query={query} what="the datasets">
                {(data) => <Browser data={data} reader={reader} />}
            </Loaded>
            {adding && <AddCatalog onClose={() => navigate({ pathname: '/datasets', search }, { replace: true })} />}
        </>
    )
}

function Browser({ data, reader }: { data: Schemas['DatasetListResponse']; reader: boolean }) {
    // For what is derived, and what is on its way: the list does not wait for it.
    const sources = useDataSources().data
    const [params, setParams] = useSearchParams()
    const text = params.get('q') ?? ''
    const kind = params.get('type') ?? 'all'
    const status = params.get('status') ?? 'all'
    const origin = params.get('origin') ?? 'all'
    const [view, setView] = useState<'tiles' | 'list'>('tiles')
    const set = (key: string, value: string, empty: string) =>
        setParams(
            (current) => {
                if (value === empty) current.delete(key)
                else current.set(key, value)
                return current
            },
            { replace: true },
        )

    const datasets = useMemo(() => {
        const templates = (sources ?? []) as unknown as DataSource[]
        return [
            ...(data.pending ?? []).map((item) => {
                const template = templates.find((t) => t.id === item.id)
                return describePending(item, template)
            }),
            ...(data.items ?? []).map((item) => describe(item, originOf(item, templates))),
        ]
    }, [data, sources])
    const shown = datasets.filter(
        (d) =>
            (!text || d.search.includes(text.toLowerCase())) &&
            (kind === 'all' || d.kind === kind) &&
            (origin === 'all' || d.origin === origin) &&
            (status === 'all' || d.status === status),
    )
    return (
        <>
            <div className={styles.toolbar}>
                <div className={styles.search} role="search" aria-label="Search datasets">
                    <Input
                        dense
                        type="search"
                        placeholder="Name, source or variable"
                        value={text}
                        onChange={({ value }) => set('q', value ?? '', '')}
                    />
                </div>
                <div className={styles.select} role="group" aria-label="Type">
                    <SingleSelect dense selected={kind} onChange={({ selected }) => set('type', selected, 'all')}>
                        <SingleSelectOption value="all" label="All types" />
                        <SingleSelectOption value="raster" label="Raster" />
                        <SingleSelectOption value="vector" label="Vector" />
                        <SingleSelectOption value="table" label="Table" />
                    </SingleSelect>
                </div>
                <div className={styles.select} role="group" aria-label="Origin">
                    <SingleSelect dense selected={origin} onChange={({ selected }) => set('origin', selected, 'all')}>
                        <SingleSelectOption value="all" label="Primary and derived" />
                        <SingleSelectOption value="primary" label="Primary" />
                        <SingleSelectOption value="derived" label="Derived" />
                    </SingleSelect>
                </div>
                <div className={styles.select} role="group" aria-label="Status">
                    <SingleSelect dense selected={status} onChange={({ selected }) => set('status', selected, 'all')}>
                        <SingleSelectOption value="all" label="All statuses" />
                        <SingleSelectOption value="published" label="Published" />
                        <SingleSelectOption value="unpublished" label="Unpublished" />
                        <SingleSelectOption value="adding" label="Adding" />
                        <SingleSelectOption value="failed" label="Failed" />
                    </SingleSelect>
                </div>
                <ViewSwitch
                    selected={view}
                    onChange={setView}
                    options={[
                        { label: 'Tiles', value: 'tiles' },
                        { label: 'List', value: 'list' },
                    ]}
                />
                <span className={styles.count} aria-live="polite">
                    {showing(0, shown.length, shown.length)}
                </span>
            </div>
            {datasets.length === 0 ? (
                <p>
                    This instance holds no datasets yet.
                    {!reader && (
                        <>
                            {' '}
                            <Link to="/add-dataset">Add the first one</Link>.
                        </>
                    )}
                </p>
            ) : view === 'tiles' ? (
                <Tiles datasets={shown} />
            ) : (
                <List datasets={shown} />
            )}
        </>
    )
}

function describe(item: Schemas['DatasetRecord'], origin: Dataset['origin']): Dataset {
    const kind = datasetKind(item.itemType)
    const id = encodeURIComponent(item.dataset_id)
    return {
        id: item.dataset_id,
        name: item.dataset_name || item.dataset_id,
        kind,
        origin,
        status: item.publication.status === 'published' ? 'published' : 'unpublished',
        period: periodRange(item.extent),
        periodType: item.period_type ?? null,
        units: unitLabel(item.units) || null,
        source: item.source ?? null,
        description: item.description?.split(/\s+/).join(' ').trim() || null,
        // A table has no picture; its dataset page shows none either.
        thumbnail: kind === 'table' ? null : instanceUrl(`/datasets/${id}/thumbnail.png`),
        search: [item.dataset_name, item.dataset_id, item.source, item.variable, item.period_type]
            .join(' ')
            .toLowerCase(),
    }
}

/** A dataset without data yet: what its template says it will hold. */
function describePending(item: Schemas['PendingDataset'], template: DataSource | undefined): Dataset {
    return {
        id: item.id,
        name: item.name,
        kind: datasetKind(item.itemType),
        origin: template ? (isDerived(template) ? 'derived' : 'primary') : null,
        status: item.status,
        period: null,
        periodType: template?.period_type ?? null,
        units: unitLabel(template?.units) || null,
        source: template?.source ?? null,
        description: template?.description?.split(/\s+/).join(' ').trim() || null,
        thumbnail: null,
        search: [item.name, item.id, template?.source, template?.variable, template?.period_type]
            .join(' ')
            .toLowerCase(),
    }
}

function Tiles({ datasets }: { datasets: Dataset[] }) {
    return (
        <div className={styles.tiles}>
            {datasets.map((d) => (
                <Card key={d.id}>
                    <Link className={styles.tile} to={`/datasets/${encodeURIComponent(d.id)}`}>
                        <div className={styles.thumb}>
                            {d.thumbnail && (
                                <img
                                    src={d.thumbnail}
                                    alt=""
                                    loading="lazy"
                                    onError={(e) => (e.currentTarget.hidden = true)}
                                />
                            )}
                        </div>
                        <div className={styles.body}>
                            <h3 className={styles.name}>{d.name}</h3>
                            {d.description && <p className={styles.description}>{d.description}</p>}
                            <Chips dataset={d} />
                        </div>
                    </Link>
                </Card>
            ))}
        </div>
    )
}

function List({ datasets }: { datasets: Dataset[] }) {
    return (
        <DataTable>
            <DataTableHead>
                <DataTableRow>
                    <DataTableColumnHeader>Name</DataTableColumnHeader>
                    <DataTableColumnHeader>Type</DataTableColumnHeader>
                    <DataTableColumnHeader>Periods</DataTableColumnHeader>
                    <DataTableColumnHeader>Source</DataTableColumnHeader>
                    <DataTableColumnHeader>Status</DataTableColumnHeader>
                </DataTableRow>
            </DataTableHead>
            <DataTableBody>
                {datasets.map((d) => (
                    <DataTableRow key={d.id}>
                        <DataTableCell>
                            <Link to={`/datasets/${encodeURIComponent(d.id)}`}>{d.name}</Link>{' '}
                            {d.origin === 'derived' && <Tag>derived</Tag>}
                        </DataTableCell>
                        <DataTableCell>{d.kind}</DataTableCell>
                        <DataTableCell>{d.period ?? ''}</DataTableCell>
                        <DataTableCell>{d.source ?? ''}</DataTableCell>
                        <DataTableCell>
                            <StatusTag status={d.status} />
                        </DataTableCell>
                    </DataTableRow>
                ))}
            </DataTableBody>
        </DataTable>
    )
}

function Chips({ dataset }: { dataset: Dataset }) {
    return (
        <span className={styles.chips}>
            <StatusTag status={dataset.status} />
            {dataset.origin === 'derived' && <Tag>derived</Tag>}
            <Tag>{dataset.kind}</Tag>
            {dataset.periodType && <Tag>{dataset.periodType}</Tag>}
            {dataset.period && <Tag>{dataset.period}</Tag>}
            {dataset.units && <Tag>{dataset.units}</Tag>}
        </span>
    )
}

function StatusTag({ status }: { status: Dataset['status'] }) {
    if (status === 'adding' || status === 'failed') {
        return <StageTag stage={status} />
    }
    return (
        <Tag positive={status === 'published'} neutral={status === 'unpublished'}>
            {status}
        </Tag>
    )
}
