import {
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
import { timeStatistic, unitLabel } from 'open-geo-service'
import { Link, useSearchParams } from 'react-router-dom'
import type { Schemas } from '../../api/client'
import { useDatasets, useDataSources } from '../../api/queries'
import { instanceUrl } from '../../app/config'
import { Loaded, PageHeader } from '../../components/Page'
import { showing, ViewSwitch } from '../../components/ViewSwitch'
import { datasetKind, periodRange, type DatasetKind } from '../../format'
import { groupVariants, mainOf, variantLabels, type Grouped } from '../../variants'
import type { DataSource } from '../dataSources/dataSource'
import { stacPath } from './dataset'
import styles from './DatasetsPage.module.css'

type Dataset = {
    id: string
    name: string
    kind: DatasetKind
    status: 'published' | 'unpublished'
    period: string | null
    periodType: string | null
    statistic: string | null
    // The data source this dataset was ingested from.
    sourceId: string
    units: string | null
    source: string | null
    description: string | null
    thumbnail: string | null
    search: string
}

/**
 * The datasets this instance holds, from GET /datasets, each described by its template from GET
 * /data-sources: one request for all, where their STAC collections would take one each. A
 * collection is written from its template, so the two agree. The templates also say which datasets
 * are variants of one another. The filters are kept in the address.
 */
export function DatasetsPage() {
    const query = useDatasets()
    const sources = useDataSources()
    const templates = useMemo(
        () => new Map(((sources.data ?? []) as unknown as DataSource[]).map((template) => [template.id, template])),
        [sources.data],
    )
    return (
        <>
            <PageHeader title="Datasets" lead="Data this instance holds." />
            <Loaded query={query} what="the datasets">
                {(data) => <Browser items={data.items ?? []} templates={templates} />}
            </Loaded>
        </>
    )
}

function Browser({ items, templates }: { items: Schemas['DatasetRecord'][]; templates: Map<string, DataSource> }) {
    const [params, setParams] = useSearchParams()
    const text = params.get('q') ?? ''
    const kind = params.get('type') ?? 'all'
    const status = params.get('status') ?? 'all'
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

    const datasets = useMemo(() => items.map((item) => describe(item, templateOf(item, templates))), [items, templates])
    const variantOf = (id: string) => templates.get(id)?.variant_of
    // A dataset whose data source is in no group stands alone, even beside another made from it.
    const named = new Set([...templates.values()].map((template) => template.variant_of).filter(Boolean))
    const groupOf = (d: Dataset) =>
        variantOf(d.sourceId) || named.has(d.sourceId) ? mainOf(d.sourceId, variantOf) : `dataset:${d.id}`
    const shown = datasets.filter(
        (d) =>
            (!text || d.search.includes(text.toLowerCase())) &&
            (kind === 'all' || d.kind === kind) &&
            (status === 'all' || d.status === status),
    )
    const groups = groupVariants(shown, (d) => d.sourceId, groupOf)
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
                <div className={styles.select} role="group" aria-label="Status">
                    <SingleSelect dense selected={status} onChange={({ selected }) => set('status', selected, 'all')}>
                        <SingleSelectOption value="all" label="All statuses" />
                        <SingleSelectOption value="published" label="Published" />
                        <SingleSelectOption value="unpublished" label="Unpublished" />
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
                    {showing(0, groups.length, groups.length)}
                </span>
            </div>
            {datasets.length === 0 ? (
                <p>
                    Nothing is ingested yet. <Link to="/data-sources">Pick a data source</Link> to fetch data from.
                </p>
            ) : view === 'tiles' ? (
                <Tiles datasets={groups} />
            ) : (
                <List datasets={groups} />
            )}
        </>
    )
}

/** A dataset's template; none for a computed table, or under the same id for another kind. */
function templateOf(item: Schemas['DatasetRecord'], templates: Map<string, DataSource>): DataSource | null {
    const template = templates.get(item.source_dataset_id || item.dataset_id)
    return template?.itemType === item.itemType ? template : null
}

function describe(item: Schemas['DatasetRecord'], template: DataSource | null): Dataset {
    const kind = datasetKind(item.itemType)
    // A feature template names its providers rather than a source.
    const source = template?.source || template?.providers?.[0]?.name || null
    return {
        id: item.dataset_id,
        name: item.dataset_name || item.dataset_id,
        kind,
        status: item.publication.status === 'published' ? 'published' : 'unpublished',
        period: periodRange(item.extent),
        periodType: item.period_type ?? null,
        statistic: timeStatistic(template?.cell_methods),
        sourceId: item.source_dataset_id || item.dataset_id,
        units: unitLabel(template?.units) || null,
        source,
        description: template?.description?.split(/\s+/).join(' ').trim() || null,
        // A table has no picture; its dataset page shows none either. A published dataset's
        // thumbnail is beside its STAC collection; an unpublished one is not served.
        thumbnail: kind === 'table' ? null : thumbnailBeside(stacPath(item)),
        search: [item.dataset_name, item.dataset_id, source, item.variable, item.period_type].join(' ').toLowerCase(),
    }
}

function thumbnailBeside(collection: string | undefined): string | null {
    return collection ? instanceUrl(collection.replace(/collection\.json$/, 'thumbnail.png')) : null
}

function Tiles({ datasets }: { datasets: Grouped<Dataset>[] }) {
    return (
        <div className={styles.tiles}>
            {datasets.map(({ item: d, variants }) => (
                <Card key={d.id} className={styles.card}>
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
                    <Variants dataset={d} variants={variants} />
                </Card>
            ))}
        </div>
    )
}

function List({ datasets }: { datasets: Grouped<Dataset>[] }) {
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
                {datasets.map(({ item: d, variants }) => (
                    <DataTableRow key={d.id}>
                        <DataTableCell>
                            <Link to={`/datasets/${encodeURIComponent(d.id)}`}>{d.name}</Link>
                            <Variants dataset={d} variants={variants} />
                        </DataTableCell>
                        <DataTableCell>{d.kind}</DataTableCell>
                        <DataTableCell>{d.period ?? ''}</DataTableCell>
                        <DataTableCell>{d.source ?? ''}</DataTableCell>
                        <DataTableCell>{d.status}</DataTableCell>
                    </DataTableRow>
                ))}
            </DataTableBody>
        </DataTable>
    )
}

function Chips({ dataset }: { dataset: Dataset }) {
    return (
        <span className={styles.chips}>
            {dataset.status === 'published' && <Tag positive>published</Tag>}
            <Tag>{dataset.kind}</Tag>
            {dataset.periodType && <Tag>{dataset.periodType}</Tag>}
            {dataset.period && <Tag>{dataset.period}</Tag>}
            {dataset.units && <Tag>{dataset.units}</Tag>}
            {dataset.status === 'unpublished' && <Tag neutral>unpublished</Tag>}
        </span>
    )
}

/** The other datasets of a group, each by what tells it apart, such as `daily maximum`. */
function Variants({ dataset, variants }: { dataset: Dataset; variants: Dataset[] }) {
    if (variants.length === 0) return null
    const labels = variantLabels(
        [dataset, ...variants].map((d) => ({ name: d.name, period: d.periodType, statistic: d.statistic })),
    ).slice(1)
    return (
        <p className={styles.variants}>
            Also:{' '}
            {variants.map((v, i) => (
                <span key={v.id}>
                    {i > 0 && ', '}
                    <Link to={`/datasets/${encodeURIComponent(v.id)}`}>{labels[i]}</Link>
                </span>
            ))}
        </p>
    )
}
