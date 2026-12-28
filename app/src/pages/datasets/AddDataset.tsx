import { Tag } from '@dhis2/ui'
import { isDimensionless } from 'open-geo-service'
import type { ReactNode } from 'react'
import { useDatasets } from '../../api/queries'
import { instanceUrl } from '../../app/config'
import { Actions } from '../../components/Actions'
import { ColourRamp, colormapLabel } from '../../components/ColourRamp'
import { ClassLegend, RangeLabel, UPDATES } from '../../components/Display'
import { Code, Columns, Facts, LinkButtons, Loaded, Muted, PageHeader, Section } from '../../components/Page'
import { capitalise, paragraphs } from '../../format'
import { isDerived, releaseLabel, useDataSource, type DataSource } from '../dataSources/dataSource'
import { SourceStatus } from '../dataSources/SourceStatus'
import { FetchForm } from './FetchForm'
import { Ingest } from './IngestForm'
import { isActive, type FollowedJob } from './job'
import { LatestJob } from './LatestJob'
import { RecipeSection, RunRecipe } from './RecipeSection'
import styles from './AddDataset.module.css'
import page from './DatasetPage.module.css'

/** How far a dataset without data is, by its latest job. */
type Stage = 'not added' | 'adding' | 'failed'

function stageOf({ job, ended }: FollowedJob): Stage {
    // Still being added when its job has just succeeded: the dataset itself is on its way.
    if (isActive(job) || (ended && job?.status === 'successful')) {
        return 'adding'
    }
    return job?.status === 'failed' ? 'failed' : 'not added'
}

/**
 * The page of a dataset this instance does not hold yet, from its template (GET /data-sources/{id}):
 * what it would hold, where it comes from, and the form that adds it. While it is added, by whoever
 * started that, its progress is where the dataset's page has its map.
 */
export function AddDataset({ id, followed }: { id: string; followed: FollowedJob }) {
    const query = useDataSource(id)
    return (
        <Loaded query={query} what="the dataset">
            {(source) => <Detail source={source} followed={followed} />}
        </Loaded>
    )
}

function Detail({ source, followed }: { source: DataSource; followed: FollowedJob }) {
    const feature = source.itemType === 'feature'
    const stage = stageOf(followed)
    return (
        <>
            <PageHeader
                title={source.name || source.id}
                crumbs={[{ to: '/datasets', label: 'Datasets' }]}
                current={source.id}
                tags={
                    <>
                        <StageTag stage={stage} />
                        {feature && <Tag>vector</Tag>}
                        <SourceStatus derived={isDerived(source)} status={source.status} held={false} />
                    </>
                }
                lead={lead(source)}
            />
            {stage !== 'adding' && <LatestJob {...followed} />}
            <Columns
                side={
                    <>
                        <SourceSection source={source} />
                        {!feature && <Display source={source} />}
                        <LicenceSection source={source} />
                        <Section title="Links">
                            <LinkButtons>
                                <a href={instanceUrl(`/data-sources/${encodeURIComponent(source.id)}`)}>
                                    Metadata (JSON)
                                </a>
                            </LinkButtons>
                        </Section>
                    </>
                }
            >
                {stage === 'adding' ? (
                    <div className={page.thumb}>
                        <div className={styles.progress}>
                            <LatestJob {...followed} />
                        </div>
                    </div>
                ) : (
                    <Add source={source} />
                )}
                <Section title="Description">
                    <Description text={source.description} />
                </Section>
                <Section title="About">
                    <Facts rows={feature ? featureFacts(source) : facts(source)} />
                </Section>
            </Columns>
        </>
    )
}

export function StageTag({ stage }: { stage: Stage }) {
    return (
        <Tag
            neutral={stage === 'adding'}
            negative={stage === 'failed'}
            className={stage === 'not added' ? styles.notAdded : undefined}
        >
            {stage}
        </Tag>
    )
}

/** Its period type and what the provider has, where the dataset's page has the range it holds. */
function lead(source: DataSource): ReactNode {
    const { begin, end } = source.extents?.temporal ?? {}
    if (!source.period_type && !begin && !end) {
        return null
    }
    return (
        <>
            {source.period_type && <span className={page.period}>{capitalise(source.period_type)}</span>}
            {(begin || end) && `available ${begin || '…'} – ${end || '…'}`}
        </>
    )
}

/** How the dataset is added: created from its recipe, fetched, or ingested. */
function Add({ source }: { source: DataSource }) {
    // A template an openEO job wrote describes the dataset that job saves: there is nothing to run here.
    if (source.generated || source.recipe?.workflow === null) {
        return (
            <Section title="Not created">
                <p className={styles.note}>This dataset has not been created yet.</p>
            </Section>
        )
    }
    if (source.recipe) {
        return (
            <Section title="Create dataset">
                <RunRecipe sourceId={source.id} recipe={source.recipe} />
            </Section>
        )
    }
    return (
        <Section title="Add dataset">
            {source.itemType !== 'feature' ? (
                <Actions action="add this dataset">
                    <Ingest source={source} />
                </Actions>
            ) : source.ingestable ? (
                <Actions action="add this dataset">
                    <FetchForm sourceId={source.id} />
                </Actions>
            ) : (
                <p className={styles.note}>
                    Its template names no provider this instance has, so it cannot be fetched.
                </p>
            )}
        </Section>
    )
}

/** Where the data comes from: the provider and what fetches it, or the recipe that computes it. */
function SourceSection({ source }: { source: DataSource }) {
    const datasets = useDatasets().data?.items
    if (source.generated || source.recipe) {
        return source.recipe?.workflow ? (
            <Section title="Source">
                <RecipeSection recipe={source.recipe} datasets={datasets} />
            </Section>
        ) : null
    }
    const plugin = source.ingestion?.plugin || source.provider
    return (
        <Section title="Source">
            <Facts
                rows={[
                    [
                        'Provider',
                        source.source && source.source_url ? (
                            <a href={source.source_url}>{source.source}</a>
                        ) : (
                            source.source
                        ),
                    ],
                    [
                        'Providers',
                        (source.providers ?? [])
                            .map((provider) => provider.name)
                            .filter(Boolean)
                            .join(', '),
                    ],
                    ['Plugin', plugin && <Code>{plugin}</Code>],
                ]}
            />
        </Section>
    )
}

function Description({ text }: { text?: string }) {
    const blocks = paragraphs(text)
    if (blocks.length === 0) {
        return <Muted>No description has been provided for this dataset.</Muted>
    }
    return (
        <div className={styles.prose}>
            {blocks.map((paragraph, index) => (
                <p key={index}>{paragraph}</p>
            ))}
        </div>
    )
}

function facts(source: DataSource): [string, ReactNode][] {
    const bbox = source.extents?.spatial?.bbox
    return [
        ['Variable', source.variable],
        ['Standard name', source.standard_name],
        ['Units', isDimensionless(source.units) ? 'none (dimensionless)' : source.units],
        ['Cell methods', source.cell_methods],
        ['Table schema', source.schema],
        ['Feature collection', source.collection],
        ['Direction', source.temporal_direction],
        ['Resolution', source.resolution],
        ['Coverage', bbox?.length === 4 ? bbox.join(', ') : ''],
        ['Identifier', source.id],
        ['Short name', source.short_name],
        ['Licence', source.license?.label],
    ]
}

function featureFacts(source: DataSource): [string, ReactNode][] {
    const filters = Object.entries(source.params?.filters ?? {})
        .map(([key, value]) => `${key}: ${String(value)}`)
        .join(', ')
    return [
        ['Identifier', source.id],
        ['Release', source.params?.release],
        ['Theme', source.params?.theme],
        ['Filters', filters],
        ['Identity property', source.id_property],
        ['Licence', source.license?.label],
        ['Attribution', source.attribution],
    ]
}

function Display({ source }: { source: DataSource }) {
    const kind = source.sync?.kind ?? ''
    const classes = source.classes ?? []
    const colormap = source.display?.colormap
    return (
        <Section title="Updates and display">
            <Facts
                rows={[
                    // A derived dataset has no source to sync with; its recipe says what updates it.
                    ['Updates', isDerived(source) ? '' : (UPDATES[kind] ?? kind)],
                    ['Release', releaseLabel(source)],
                    // Above the scale it describes: the range is what makes the colours mean anything.
                    ['Display range', classes.length ? '' : <RangeLabel display={source.display} />],
                    ['Colour scale', classes.length ? '' : colormapLabel(colormap)],
                ]}
            />
            {classes.length ? <ClassLegend classes={classes} /> : <ColourRamp colormap={colormap} />}
        </Section>
    )
}

const OBLIGATIONS: Record<string, string> = {
    attribution: 'attribution',
    'share-alike': 'share-alike',
    'non-commercial': 'non-commercial use only',
    'no-derivatives': 'no derivatives',
}

function LicenceSection({ source }: { source: DataSource }) {
    const licence = source.license
    if (!licence?.label) {
        return null
    }
    const what = source.itemType === 'feature' ? 'collection' : 'data'
    const obligations = licence.obligations?.map((o) => OBLIGATIONS[o] ?? o)
    return (
        <Section title="Licence">
            <p className={styles.licence}>{licence.url ? <a href={licence.url}>{licence.label}</a> : licence.label}</p>
            {!obligations ? (
                <p className={styles.note}>
                    What this licence requires is not recorded here: read it before serving or sharing this {what}.
                </p>
            ) : (
                obligations.length > 0 && (
                    <p className={styles.note}>
                        Serving or sharing this {what} requires {obligations.join(' and ')}.
                    </p>
                )
            )}
        </Section>
    )
}
