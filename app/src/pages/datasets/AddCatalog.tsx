import {
    Button,
    Card,
    Input,
    Modal,
    ModalActions,
    ModalContent,
    ModalTitle,
    SingleSelect,
    SingleSelectOption,
    Tag,
} from '@dhis2/ui'
import { useState, type ReactNode } from 'react'
import { unitLabel } from 'open-geo-service'
import { Link } from 'react-router-dom'
import { useDatasets, useDataSources } from '../../api/queries'
import { Loaded } from '../../components/Page'
import { datasetKind, type DatasetKind } from '../../format'
import { datasetPath } from './dataset'
import {
    featureLevel,
    isDerived,
    producingWorkflow,
    progressBySource,
    providerNames,
    variantGroups,
    type DataSource,
    type Progress,
} from './dataSource'
import styles from './AddCatalog.module.css'
import { SourceStatus } from './SourceStatus'
import { StageTag } from './StageTag'

type Item = {
    id: string
    sourceId: string
    name: string
    /** What it is called on the tile of the dataset it is a variant of. */
    label: string
    /** Who provides it, or which workflow computes it. */
    origin: string
    /** Empty for a derived dataset, which has no provider of its own. */
    providers: string[]
    description: string
    kind: DatasetKind
    chips: string[]
    period: string
    status: DataSource['status']
    /** How far it is; none while it is only offered. */
    state?: Progress['state']
    search: string
}

/**
 * The datasets this instance can add, from the data sources (GET /data-sources): fetched from a
 * provider, or derived by a recipe. Those it holds are kept in their place in green, and those it is
 * adding greyed out. The variants of a dataset are listed on its tile, each with its own state. Each
 * opens the dataset's page, which has the form that adds it. Opens over the Datasets page, whose
 * filters are in the address, so its own are not.
 */
export function AddCatalog({ onClose }: { onClose: () => void }) {
    const sources = useDataSources()
    const datasets = useDatasets()
    return (
        <Modal large position="middle" className={styles.modal} onClose={onClose}>
            <ModalTitle>Add a dataset</ModalTitle>
            <Loaded query={sources} what="the data sources">
                {(templates) => (
                    <Loaded query={datasets} what="the datasets">
                        {(held) => (
                            <Browser
                                sources={templates as unknown as DataSource[]}
                                progress={progressBySource(held)}
                                close={<Button onClick={onClose}>Close</Button>}
                            />
                        )}
                    </Loaded>
                )}
            </Loaded>
        </Modal>
    )
}

function Browser({
    sources,
    progress,
    close,
}: {
    sources: DataSource[]
    progress: Map<string, Progress>
    close: ReactNode
}) {
    const [text, setText] = useState('')
    const [provider, setProvider] = useState('all')
    const [kind, setKind] = useState('all')
    const [period, setPeriod] = useState('all')

    const groups = variantGroups(sources).map((group) =>
        group.map(({ source, label }) => describe(source, label, progress.get(source.id))),
    )
    const cards = groups.flat()
    const matches = (c: Item) =>
        (!text || c.search.includes(text.toLowerCase())) &&
        (provider === 'all' || c.providers.includes(provider)) &&
        (kind === 'all' || c.kind === kind) &&
        (period === 'all' || c.period === period)
    // A group is shown by those that match, headed by the first of them.
    const shown = groups.map((group) => group.filter(matches)).filter((group) => group.length > 0)
    return (
        <>
            <ModalContent>
                <p className={styles.lead}>Datasets this instance can add. Those already added are tagged.</p>
                <div className={styles.toolbar}>
                    <div className={styles.search} role="search" aria-label="Search datasets to add">
                        <Input
                            dense
                            initialFocus
                            type="search"
                            placeholder="Name, provider or variable"
                            value={text}
                            onChange={({ value }) => setText(value ?? '')}
                        />
                    </div>
                    <Filter
                        label="Provider"
                        all="All providers"
                        values={cards.flatMap((c) => c.providers)}
                        selected={provider}
                        onChange={setProvider}
                    />
                    <Filter
                        label="Type"
                        all="All types"
                        values={cards.map((c) => c.kind)}
                        selected={kind}
                        onChange={setKind}
                    />
                    <Filter
                        label="Period"
                        all="All periods"
                        values={cards.map((c) => c.period)}
                        selected={period}
                        onChange={setPeriod}
                    />
                </div>
                {cards.length === 0 ? (
                    <p>This instance has no datasets to add.</p>
                ) : shown.length === 0 ? (
                    <p>No datasets match.</p>
                ) : (
                    <Tiles groups={shown} />
                )}
            </ModalContent>
            <ModalActions>
                <div className={styles.actions}>
                    <span className={styles.count} aria-live="polite">
                        {shown.length} of {groups.length} shown
                    </span>
                    {close}
                </div>
            </ModalActions>
        </>
    )
}

/** A select over the values the datasets have; none when there is nothing to choose between. */
function Filter({
    label,
    all,
    values,
    selected,
    onChange,
}: {
    label: string
    all: string
    values: string[]
    selected: string
    onChange: (value: string) => void
}) {
    const options = [...new Set(values.filter(Boolean))].sort((a, b) => a.localeCompare(b))
    if (options.length < 2) {
        return null
    }
    return (
        <div className={styles.select} role="group" aria-label={label}>
            <SingleSelect dense selected={selected} onChange={({ selected }) => onChange(selected)}>
                {[
                    <SingleSelectOption key="all" value="all" label={all} />,
                    ...options.map((value) => <SingleSelectOption key={value} value={value} label={value} />),
                ]}
            </SingleSelect>
        </div>
    )
}

function describe(source: DataSource, label: string, progress: Progress | undefined): Item {
    const kind = datasetKind(source.itemType)
    const level = kind === 'vector' ? featureLevel(source) : ''
    const period = source.period_type ?? ''
    const derived = isDerived(source)
    const providers = derived ? [] : providerNames(source)
    const origin = derived
        ? `Computed by the ${producingWorkflow(source)} workflow`
        : providers.join(', ') || 'Unknown provider'
    return {
        id: progress?.id ?? source.id,
        sourceId: source.id,
        name: source.name || source.id,
        label,
        origin,
        providers,
        description: (source.description ?? '').split(/\s+/).join(' ').trim(),
        kind,
        chips: [
            derived ? 'derived' : '',
            kind,
            level,
            period,
            unitLabel(source.units),
            source.resolution ?? '',
            source.license?.label ?? '',
        ].filter(Boolean),
        period,
        status: source.status,
        state: progress?.state,
        search: [
            source.name,
            source.short_name,
            source.id,
            origin,
            source.source,
            source.variable,
            ...(source.keywords ?? []),
        ]
            .join(' ')
            .toLowerCase(),
    }
}

function Tiles({ groups }: { groups: Item[][] }) {
    return (
        <div className={styles.tiles}>
            {groups.map(([item, ...variants]) => (
                <Card key={item!.id}>
                    {variants.length > 0 ? (
                        <Group item={item!} variants={variants} />
                    ) : (
                        <Tile
                            item={item!}
                            className={
                                item!.state === 'added' ? styles.added : item!.state === 'adding' ? styles.adding : ''
                            }
                        />
                    )}
                </Card>
            ))}
        </div>
    )
}

/** A dataset, then its variants, each with its own state. Green only when there is none left to add. */
function Group({ item, variants }: { item: Item; variants: Item[] }) {
    const items = [item, ...variants]
    return (
        <div className={`${styles.group} ${items.every(({ state }) => state === 'added') ? styles.added : ''}`}>
            <Tile item={item} />
            <div className={styles.variants}>
                Also available:
                <ul>
                    {variants.map((variant) => (
                        <li key={variant.id}>
                            <span className={styles.variant}>
                                <Link to={datasetPath(variant.id)}>{variant.label}</Link>
                                <State item={variant} />
                            </span>
                        </li>
                    ))}
                </ul>
            </div>
        </div>
    )
}

function Tile({ item, className = '' }: { item: Item; className?: string }) {
    return (
        <Link className={`${styles.tile} ${className}`} to={datasetPath(item.id)}>
            <State item={item} />
            <h3 className={styles.name}>{item.name}</h3>
            <span className={styles.provider} title={item.origin}>
                {item.origin}
            </span>
            {item.description && <p className={styles.description}>{item.description}</p>}
            <span className={styles.chips}>
                {item.chips.map((chip, index) => (
                    <Tag key={index}>{chip}</Tag>
                ))}
            </span>
        </Link>
    )
}

function State({ item }: { item: Item }) {
    return item.state ? (
        <StageTag stage={item.state} className={styles.state} />
    ) : (
        <SourceStatus status={item.status} className={styles.state} />
    )
}
