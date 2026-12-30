import { useQuery } from '@tanstack/react-query'
import { api, unwrap, type Schemas } from '../../api/client'
import { groupLabels, groupVariants, mainOf } from '../../variants'

// GET /data-sources and GET /data-sources/{id} answer the dataset templates as written, so the
// schema types them as open objects. These are the fields the pages read.

export type ItemType = Schemas['DatasetItemType']

/** `license` on a data source: the template's licence, read for what it obliges. */
export type Licence = {
    label: string | null
    url: string | null
    /** Null when this licence's terms are not recorded, which is not the same as none. */
    obligations: string[] | null
}

/** `ingest` on a raster or table data source: what its ingest form offers. */
export type IngestForm = {
    start: string
    end: string
    start_required: boolean
    direction: 'past' | 'future' | 'spanning' | 'table' | 'static' | 'ordinal'
    format_hint: string
}

/** One of a recipe's workflow parameters, with the value it is run with and where that comes from. */
export type RecipeParameter = {
    name: string
    description: string
    value: unknown
    /** `input` is the time range: the input's whole published coverage, on every run. */
    source: 'recipe' | 'default' | 'input'
}

/**
 * `recipe` on a derived data source. Only `workflow` and `registered` when its template names
 * only its workflow, or the workflow is not registered here: then it cannot be run from its page.
 * `workflow` is null for a template an openEO job wrote when it published a dataset.
 */
export type Recipe = {
    workflow: string | null
    registered: boolean
    input?: string | null
    reads?: string[]
    parameters?: RecipeParameter[]
    /** The data sources it reads that its workflow cannot load yet, as `POST /ingestions` refuses them. */
    missing?: { absent: string[]; drafts: string[] }
    /** Why the workflow, as it stands now, cannot run the recipe, as `POST /ingestions` says. */
    problem?: string
}

type Named = { name?: string; url?: string }

export type DataSource = {
    id: string
    itemType: ItemType
    name?: string
    short_name?: string
    description?: string
    ingestable: boolean
    ingestion_error?: string
    license?: Licence
    // A raster or table template.
    source?: string
    source_url?: string
    providers?: Named[]
    variable?: string
    standard_name?: string
    units?: string
    cell_methods?: string
    /** The data source this one is a variant of: the same variable at another period or statistic. */
    variant_of?: string
    keywords?: string[]
    period_type?: string | null
    temporal_direction?: string
    resolution?: string
    schema?: string
    collection?: string
    extents?: { spatial?: { bbox?: number[] }; temporal?: { begin?: string; end?: string } }
    sync?: { kind?: string; version?: string | { authority?: string; value?: string } }
    display?: { colormap?: unknown; range?: unknown; midpoint?: unknown }
    classes?: { value: number; label: string; color?: string }[]
    produced_by?: string | { workflow?: string }
    /** On a template an openEO job wrote when it published the dataset. */
    generated?: boolean
    ingestion?: { plugin?: string }
    ingest?: IngestForm
    recipe?: Recipe
    // For a derived template that names its workflow: whether its page can create it now, and if not why.
    status?: 'ready' | 'waiting_for_input' | 'missing_recipe' | 'missing_workflow' | 'invalid_workflow'
    // A feature template.
    provider?: string
    attribution?: string
    id_property?: string
    params?: { release?: string; theme?: string; filters?: Record<string, unknown> }
    has_data?: boolean
}

export async function fetchDataSource(id: string): Promise<DataSource> {
    return (await unwrap(
        api.GET('/data-sources/{dataset_id}', { params: { path: { dataset_id: id } } }),
    )) as unknown as DataSource
}

export function useDataSource(id: string) {
    return useQuery({ queryKey: ['data-source', id], queryFn: () => fetchDataSource(id) })
}

/** Whether it can be fetched, or derived by a recipe, here. One whose plugin fails to load is kept: its page says why. */
export function isOffered(source: DataSource): boolean {
    return source.ingestable || Boolean(source.ingestion_error)
}

/** A data source and its variants, the main one first, each with what to call it among them. */
export type VariantGroup = { source: DataSource; label: string }[]

/** The data sources offered here, each group of variants as one. */
export function variantGroups(sources: DataSource[]): VariantGroup[] {
    const offered = sources.filter(isOffered)
    const variantOf = new Map(offered.map((source) => [source.id, source.variant_of]))
    return groupVariants(
        offered,
        (source) => source.id,
        (source) => mainOf(source.id, (id) => variantOf.get(id)),
    ).map(({ item, variants }) => {
        const group = [item, ...variants]
        const labels = groupLabels(group)
        return group.map((source) => ({ source, label: labels.get(source.id)! }))
    })
}

/** How far a data source's dataset is, by the id of its template, with the dataset's own id. */
export type Progress = { state: 'added' | 'adding' | 'failed'; id: string }

/** The data sources whose dataset this instance holds, a restricted one included, is adding, or failed to add. */
export function progressBySource({
    items,
    restricted,
    pending,
}: Schemas['DatasetListResponse']): Map<string, Progress> {
    return new Map<string, Progress>([
        ...(pending ?? []).map((d) => [d.id, { state: d.status, id: d.id }] as const),
        ...(restricted ?? []).map((d) => [d.id, { state: 'added', id: d.id }] as const),
        ...(items ?? []).map(
            (d) => [d.source_dataset_id || d.dataset_id, { state: 'added', id: d.dataset_id }] as const,
        ),
    ])
}

/**
 * Whether a data source is computed from other datasets by a workflow, rather than fetched: its
 * template names the workflow that produces it, or an openEO job wrote it when it published the
 * dataset (`generated`). One with an ingestion plugin is fetched, whatever else it declares.
 */
export function isDerived(source: Pick<DataSource, 'ingestion' | 'produced_by' | 'generated'>): boolean {
    return !source.ingestion?.plugin?.trim() && Boolean(source.produced_by || source.generated)
}

/** Whether a data source is fetched from a provider: a raster or table with a plugin, or a feature collection. */
export function isPrimary(source: Pick<DataSource, 'itemType' | 'ingestion'>): boolean {
    return source.itemType === 'feature' || Boolean(source.ingestion?.plugin?.trim())
}

/**
 * Whether a dataset was fetched from a provider or computed from other datasets, by its template.
 * A table without one was computed, by a pipeline or a workflow run; null for a raster without one,
 * whose template has been removed.
 */
export function originOf(
    dataset: Pick<Schemas['DatasetRecord'], 'dataset_id' | 'source_dataset_id' | 'itemType'>,
    sources: DataSource[],
): 'primary' | 'derived' | null {
    const id = dataset.source_dataset_id || dataset.dataset_id
    const template = sources.find((s) => s.id === id && s.itemType === dataset.itemType)
    if (dataset.itemType === 'feature' || (template && isPrimary(template))) {
        return 'primary'
    }
    return dataset.itemType === 'table' || (template && isDerived(template)) ? 'derived' : null
}

/** Who provides the data: the organisations its template names, else its source or its provider plugin. */
export function providerNames(source: DataSource): string[] {
    const named = (source.providers ?? []).map((provider) => provider.name ?? '').filter(Boolean)
    return named.length > 0 ? named : [source.source || source.provider || ''].filter(Boolean)
}

/** A feature template's administrative level, its `subtype` filter. */
export function featureLevel(source: DataSource): string {
    const subtype = source.params?.filters?.subtype
    return typeof subtype === 'string' ? subtype : ''
}

/** The workflow a workflow output names in `produced_by`, whichever form it takes. */
export function producingWorkflow(source: Pick<DataSource, 'produced_by'>): string | null {
    const producedBy = source.produced_by
    if (typeof producedBy === 'string') {
        return producedBy
    }
    return producedBy?.workflow ?? null
}

/** The release a template pins, as its STAC collection's `version` gives it. */
export function releaseLabel(source: Pick<DataSource, 'sync'> | null): string {
    const version = source?.sync?.version
    return (typeof version === 'object' ? version.value : version) ?? ''
}

/** The dataset ingested from a data source: a managed dataset records the template it came from. */
export function ingestedFrom(
    datasets: Schemas['DatasetRecord'][] | undefined,
    sourceId: string,
): Schemas['DatasetRecord'] | undefined {
    return datasets?.find((d) => (d.source_dataset_id || d.dataset_id) === sourceId)
}
