import { Tag } from '@dhis2/ui'
import { Link } from 'react-router-dom'
import type { Schemas } from '../../api/client'
import { useDatasets, useDataSources } from '../../api/queries'
import { useDerivedFrom } from '../../api/stac'
import { Section } from '../../components/Page'
import { usePipelines } from '../pipelines/api'
import { recipesOf } from '../workflows/model'
import { datasetPath, stacPath, type Dataset } from './dataset'
import { originOf, producingWorkflow, type DataSource } from './dataSource'
import styles from './Derived.module.css'

type Item = Schemas['DatasetRecord']

/**
 * The published datasets computed from this one, by the `derived_from` links in their own STAC
 * collections. Only those that can have one are read, so not a dataset fetched from a provider.
 */
export function Derived({ dataset }: { dataset: Dataset }) {
    const datasets = useDatasets()
    const templates = useDataSources()
    const sources = (templates.data ?? []) as unknown as DataSource[]
    const items = (templates.data && datasets.data?.items ? datasets.data.items : []).filter(
        (item) => item.dataset_id !== dataset.dataset_id && originOf(item, sources) !== 'primary',
    )
    const candidates = items.map(stacPath).filter((path) => path !== undefined)
    const { derived, loading } = useDerivedFrom(stacPath(dataset), candidates)
    const found = items.filter((item) => derived.includes(stacPath(item) ?? ''))
    return (
        <Section title="Derived datasets">
            {found.length > 0 ? (
                <ul className={styles.list}>
                    {found.map((item) => (
                        <Entry key={item.dataset_id} item={item} sources={sources} />
                    ))}
                </ul>
            ) : (
                !(loading || datasets.isPending || templates.isPending) && (
                    <span className={styles.note}>Nothing yet.</span>
                )
            )}
        </Section>
    )
}

function Entry({ item, sources }: { item: Item; sources: DataSource[] }) {
    const template = sources.find((s) => s.id === item.dataset_id && s.itemType === item.itemType)
    if (!template) {
        return <PipelineEntry item={item} />
    }
    const runs = template.status === 'ready' || template.status === 'waiting_for_input'
    const [recipe] = recipesOf([template])
    return <Line item={item} workflow={producingWorkflow(template)} kept={runs && Boolean(recipe?.input)} />
}

/** A table without a template: written by a pipeline, or saved once from a workflow run. */
function PipelineEntry({ item }: { item: Item }) {
    const pipelines = usePipelines()
    if (pipelines.isPending) {
        return null
    }
    const pipeline = pipelines.data?.items.find(
        ({ spec }) => spec.destination.plugin === 'table' && spec.destination.settings?.dataset_id === item.dataset_id,
    )
    const delivery = pipeline?.spec.delivery
    return (
        <Line
            item={item}
            workflow={pipeline?.workflow.id ?? null}
            kept={delivery?.mode === 'live' && delivery.policy === 'on_update'}
        />
    )
}

function Line({ item, workflow, kept }: { item: Item; workflow: string | null; kept: boolean }) {
    return (
        <li>
            <span className={styles.name}>
                <Link to={datasetPath(item.dataset_id)}>{item.dataset_name || item.dataset_id}</Link>
                <Tag positive={kept}>{kept ? 'kept up to date' : 'fixed'}</Tag>
            </span>
            <span className={styles.note}>
                {workflow ? (
                    <>
                        Computed by <Link to={`/workflows/${encodeURIComponent(workflow)}`}>{workflow}</Link>
                    </>
                ) : (
                    'Saved from a workflow run'
                )}
            </span>
        </li>
    )
}
