import { Tag } from '@dhis2/ui'
import { isDimensionless } from 'open-geo-service'
import type { ReactNode } from 'react'
import { useDatasets } from '../../api/queries'
import { instanceUrl } from '../../app/config'
import { Actions } from '../../components/Actions'
import { Code, Columns, Facts, LinkButtons, Loaded, Muted, PageHeader, Section } from '../../components/Page'
import { capitalise, paragraphs } from '../../format'
import { isDerived, useDataSource, type DataSource } from '../dataSources/dataSource'
import { SourceStatus } from '../dataSources/SourceStatus'
import { DisplayPanel } from './DisplayPanel'
import { linked, providerLinks, updateFacts } from './facts'
import { FetchForm } from './FetchForm'
import { Ingest } from './IngestForm'
import { isActive, type FollowedJob } from './job'
import { LatestJob } from './LatestJob'
import { LicencePanel } from './LicencePanel'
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
                        {source.itemType === 'coverage' && <DisplayPanel template={source} />}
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
                    <div className={`${page.thumb} ${styles.progress}`}>
                        <LatestJob {...followed} />
                    </div>
                ) : (
                    <Add source={source} />
                )}
                <Section title="Description">
                    <Description text={source.description} />
                </Section>
                <SourceSection source={source} />
                <Section title="About">
                    <Facts rows={feature ? featureFacts(source) : facts(source)} />
                </Section>
                <LicencePanel
                    licence={source.license}
                    attribution={source.attribution}
                    what={feature ? 'collection' : 'data'}
                />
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

/** Where the data comes from: the product, its providers and what fetches it, or the recipe that computes it. */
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
                    ['Product', linked(source.source ?? '', source.source_url)],
                    ['Providers', providerLinks(source.providers)],
                    ['Plugin', plugin && <Code>{plugin}</Code>],
                    ...updateFacts(source),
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
    ]
}
