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
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useDatasets, useDataSources } from '../../api/queries'
import { Loaded, PageHeader } from '../../components/Page'
import { showing, ViewSwitch } from '../../components/ViewSwitch'
import { datasetKind, type DatasetKind } from '../../format'
import { featureLevel, ingestedFrom, isDerived, isOffered, providerName, type DataSource } from './dataSource'
import styles from './DataSourcesPage.module.css'

const PAGE_SIZE = 12

type Item = {
    id: string
    name: string
    provider: string
    description: string
    kind: DatasetKind
    chips: string[]
    period: string
    derived: boolean
    ingested: boolean
    search: string
}

/** The data sources this instance can fetch or derive, from GET /data-sources. The filters are kept in the address. */
export function DataSourcesPage() {
    const query = useDataSources()
    // Only to mark what is already ingested; the list does not wait for it.
    const datasets = useDatasets()
    return (
        <>
            <PageHeader
                title="Data sources"
                lead="Data this instance can fetch from outside providers, raster, vector and table data, and the datasets it derives from them."
            />
            <Loaded query={query} what="the data sources">
                {(data) => (
                    <Browser
                        sources={(data as unknown as DataSource[]).filter(isOffered)}
                        ingested={(id) => ingestedFrom(datasets.data?.items, id) !== undefined}
                    />
                )}
            </Loaded>
        </>
    )
}

function Browser({ sources, ingested }: { sources: DataSource[]; ingested: (id: string) => boolean }) {
    const [params, setParams] = useSearchParams()
    const text = params.get('q') ?? ''
    const kind = params.get('type') ?? 'all'
    const period = params.get('period') ?? 'all'
    const origin = params.get('origin') ?? 'all'
    const [view, setView] = useState<'tiles' | 'list'>('tiles')
    const [page, setPage] = useState(0)
    const set = (key: string, value: string, empty: string) => {
        setPage(0)
        setParams(
            (current) => {
                if (value === empty) current.delete(key)
                else current.set(key, value)
                return current
            },
            { replace: true },
        )
    }

    const cards = sources.map((s) => describe(s, ingested(s.id)))
    const kinds = new Set(cards.map((c) => c.kind))
    const periods = [...new Set(cards.map((c) => c.period).filter(Boolean))].sort()
    const mixed = cards.some((c) => c.derived) && cards.some((c) => !c.derived)
    const shown = cards.filter(
        (c) =>
            (!text || c.search.includes(text.toLowerCase())) &&
            (kind === 'all' || c.kind === kind) &&
            (period === 'all' || c.period === period) &&
            (origin === 'all' || (origin === 'derived') === c.derived),
    )
    const pages = Math.max(1, Math.ceil(shown.length / PAGE_SIZE))
    const current = Math.min(page, pages - 1)
    const onPage = shown.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE)

    if (cards.length === 0) {
        return <p>No data sources are configured.</p>
    }
    return (
        <>
            <div className={styles.toolbar}>
                <div className={styles.search} role="search" aria-label="Search data sources">
                    <Input
                        dense
                        type="search"
                        placeholder="Name, provider or variable"
                        value={text}
                        onChange={({ value }) => set('q', value ?? '', '')}
                    />
                </div>
                {kinds.size > 1 && (
                    <div className={styles.select} role="group" aria-label="Type">
                        <SingleSelect dense selected={kind} onChange={({ selected }) => set('type', selected, 'all')}>
                            <SingleSelectOption value="all" label="All types" />
                            <SingleSelectOption value="raster" label="Raster" />
                            <SingleSelectOption value="vector" label="Vector" />
                            <SingleSelectOption value="table" label="Table" />
                        </SingleSelect>
                    </div>
                )}
                {periods.length > 1 && (
                    <div className={styles.select} role="group" aria-label="Period">
                        <SingleSelect
                            dense
                            selected={period}
                            onChange={({ selected }) => set('period', selected, 'all')}
                        >
                            {[
                                <SingleSelectOption key="all" value="all" label="All periods" />,
                                ...periods.map((p) => <SingleSelectOption key={p} value={p} label={p} />),
                            ]}
                        </SingleSelect>
                    </div>
                )}
                {mixed && (
                    <div className={styles.select} role="group" aria-label="Origin">
                        <SingleSelect
                            dense
                            selected={origin}
                            onChange={({ selected }) => set('origin', selected, 'all')}
                        >
                            <SingleSelectOption value="all" label="Fetched and derived" />
                            <SingleSelectOption value="fetched" label="Fetched" />
                            <SingleSelectOption value="derived" label="Derived" />
                        </SingleSelect>
                    </div>
                )}
                <ViewSwitch
                    selected={view}
                    onChange={setView}
                    options={[
                        { label: 'Tiles', value: 'tiles' },
                        { label: 'List', value: 'list' },
                    ]}
                />
                <span className={styles.count} aria-live="polite">
                    {showing(current * PAGE_SIZE, onPage.length, shown.length)}
                </span>
            </div>
            {shown.length === 0 ? (
                <p>No data sources match.</p>
            ) : view === 'tiles' ? (
                <Tiles cards={onPage} />
            ) : (
                <List cards={onPage} />
            )}
            {pages > 1 && (
                <div className={styles.pager}>
                    <Button small disabled={current === 0} onClick={() => setPage(current - 1)}>
                        Previous
                    </Button>
                    <span className={styles.count}>
                        Page {current + 1} of {pages}
                    </span>
                    <Button small disabled={current >= pages - 1} onClick={() => setPage(current + 1)}>
                        Next
                    </Button>
                </div>
            )}
        </>
    )
}

function describe(source: DataSource, ingested: boolean): Item {
    const kind = datasetKind(source.itemType)
    const level = kind === 'vector' ? featureLevel(source) : ''
    const period = source.period_type ?? ''
    const provider = providerName(source)
    return {
        id: source.id,
        name: source.name || source.id,
        provider,
        description: (source.description ?? '').split(/\s+/).join(' ').trim(),
        kind,
        chips: [kind, level, period, source.units ?? '', source.resolution ?? '', source.license?.label ?? ''].filter(
            Boolean,
        ),
        period,
        derived: isDerived(source),
        ingested,
        search: [source.name, source.id, provider, source.variable].join(' ').toLowerCase(),
    }
}

const href = (item: Item) => `/data-sources/${encodeURIComponent(item.id)}`

function Tiles({ cards }: { cards: Item[] }) {
    return (
        <div className={styles.tiles}>
            {cards.map((c) => (
                <Card key={c.id}>
                    <Link className={styles.tile} to={href(c)}>
                        <h3 className={styles.name}>{c.name}</h3>
                        <span className={styles.provider} title={c.provider}>
                            {c.provider || 'Unknown provider'}
                        </span>
                        {c.description && <p className={styles.description}>{c.description}</p>}
                        <Chips card={c} />
                    </Link>
                </Card>
            ))}
        </div>
    )
}

function List({ cards }: { cards: Item[] }) {
    return (
        <DataTable>
            <DataTableHead>
                <DataTableRow>
                    <DataTableColumnHeader>Name</DataTableColumnHeader>
                    <DataTableColumnHeader>Provider</DataTableColumnHeader>
                    <DataTableColumnHeader>Type</DataTableColumnHeader>
                    <DataTableColumnHeader>Period</DataTableColumnHeader>
                </DataTableRow>
            </DataTableHead>
            <DataTableBody>
                {cards.map((c) => (
                    <DataTableRow key={c.id}>
                        <DataTableCell>
                            <Link to={href(c)}>{c.name}</Link> {c.derived && <Tag>derived</Tag>}{' '}
                            {c.ingested && <Tag positive>{c.derived ? 'created' : 'ingested'}</Tag>}
                        </DataTableCell>
                        <DataTableCell>{c.provider}</DataTableCell>
                        <DataTableCell>{c.kind}</DataTableCell>
                        <DataTableCell>{c.period}</DataTableCell>
                    </DataTableRow>
                ))}
            </DataTableBody>
        </DataTable>
    )
}

function Chips({ card }: { card: Item }) {
    return (
        <span className={styles.chips}>
            {card.chips.map((chip, index) => (
                <Tag key={index}>{chip}</Tag>
            ))}
            {card.derived && <Tag>derived</Tag>}
            {card.ingested && <Tag positive>{card.derived ? 'created' : 'ingested'}</Tag>}
        </span>
    )
}
