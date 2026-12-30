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
    isOffered,
    producingWorkflow,
    progressBySource,
    providerNames,
    type DataSource,
    type Progress,
} from './dataSource'
import styles from './AddCatalog.module.css'
import { SourceStatus } from './SourceStatus'
import { StageTag } from './StageTag'

type Item = {
    id: string
    name: string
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
 * adding greyed out. Each opens the dataset's page, which has the form that adds it. Opens over the
 * Datasets page, whose filters are in the address, so its own are not.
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

    const cards = sources.filter(isOffered).map((source) => describe(source, progress.get(source.id)))
    const shown = cards.filter(
        (c) =>
            (!text || c.search.includes(text.toLowerCase())) &&
            (provider === 'all' || c.providers.includes(provider)) &&
            (kind === 'all' || c.kind === kind) &&
            (period === 'all' || c.period === period),
    )
    return (
        <>
            <ModalContent>
                <p className={styles.lead}>
                    Datasets this instance can add. Those already added are highlighted in green.
                </p>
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
                    <Tiles cards={shown} />
                )}
            </ModalContent>
            <ModalActions>
                <div className={styles.actions}>
                    <span className={styles.count} aria-live="polite">
                        {shown.length} of {cards.length} shown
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

function describe(source: DataSource, progress: Progress | undefined): Item {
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
        name: source.name || source.id,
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
        search: [source.name, source.id, origin, source.source, source.variable].join(' ').toLowerCase(),
    }
}

function Tiles({ cards }: { cards: Item[] }) {
    return (
        <div className={styles.tiles}>
            {cards.map((c) => (
                <Card key={c.id}>
                    <Link
                        className={`${styles.tile} ${c.state === 'added' ? styles.added : c.state === 'adding' ? styles.adding : ''}`}
                        to={datasetPath(c.id)}
                    >
                        {c.state ? (
                            <StageTag stage={c.state} className={styles.state} />
                        ) : (
                            <SourceStatus status={c.status} className={styles.state} />
                        )}
                        <h3 className={styles.name}>{c.name}</h3>
                        <span className={styles.provider} title={c.origin}>
                            {c.origin}
                        </span>
                        {c.description && <p className={styles.description}>{c.description}</p>}
                        <span className={styles.chips}>
                            {c.chips.map((chip, index) => (
                                <Tag key={index}>{chip}</Tag>
                            ))}
                        </span>
                    </Link>
                </Card>
            ))}
        </div>
    )
}
