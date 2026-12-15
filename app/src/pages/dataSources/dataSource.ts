import { useQuery } from '@tanstack/react-query'
import { api, unwrap, type Schemas } from '../../api/client'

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
 */
export type Recipe = {
    workflow: string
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
    ingest?: IngestForm
    recipe?: Recipe
    // On the list, for a derived template: whether its page can create it now, and if not why.
    status?: 'ready' | 'waiting_for_input' | 'missing_recipe' | 'missing_workflow' | 'invalid_workflow'
    // A feature template.
    provider?: string
    attribution?: string
    id_property?: string
    params?: { release?: string; theme?: string; filters?: Record<string, unknown> }
    has_data?: boolean
}

export function useDataSource(id: string) {
    return useQuery({
        queryKey: ['data-source', id],
        queryFn: async () =>
            (await unwrap(
                api.GET('/data-sources/{dataset_id}', { params: { path: { dataset_id: id } } }),
            )) as unknown as DataSource,
    })
}

/**
 * Whether the list offers a data source: one this instance can fetch, one it derives from other
 * datasets, or one whose plugin fails to load, to say why.
 */
export function isOffered(source: DataSource): boolean {
    return source.ingestable || Boolean(source.ingestion_error) || isDerived(source)
}

/** Whether a data source is computed from other datasets by a workflow, rather than fetched. */
export function isDerived(source: Pick<DataSource, 'produced_by'>): boolean {
    return producingWorkflow(source) !== null
}

/**
 * The data sources among `sources` that a derived one's recipe reads, in the order its arguments
 * name them: each argument value, however nested, that is one of their ids. None without a recipe.
 */
export function derivedFrom(source: Pick<DataSource, 'produced_by'>, sources: DataSource[]): DataSource[] {
    const producedBy = source.produced_by
    if (typeof producedBy !== 'object' || !producedBy) {
        return []
    }
    const byId = new Map(sources.map((s) => [s.id, s]))
    const found = new Map<string, DataSource>()
    const visit = (value: unknown) => {
        if (typeof value === 'string') {
            const named = byId.get(value)
            if (named) found.set(value, named)
        } else if (Array.isArray(value)) {
            value.forEach(visit)
        } else if (value && typeof value === 'object') {
            Object.values(value).forEach(visit)
        }
    }
    visit((producedBy as { arguments?: unknown }).arguments)
    return [...found.values()]
}

/** Who provides the data: the provider's name, or a feature template's provider plugin. */
export function providerName(source: DataSource): string {
    return source.source || source.provider || ''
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

/** `sync.version` as `authority:value`, or as written. */
export function releaseLabel(source: Pick<DataSource, 'sync'> | null): string {
    const version = source?.sync?.version
    if (typeof version === 'object' && version?.value) {
        return `${version.authority}:${version.value}`
    }
    return typeof version === 'string' ? version : ''
}

/** The dataset ingested from a data source: a managed dataset records the template it came from. */
export function ingestedFrom(
    datasets: Schemas['DatasetRecord'][] | undefined,
    sourceId: string,
): Schemas['DatasetRecord'] | undefined {
    return datasets?.find((d) => (d.source_dataset_id || d.dataset_id) === sourceId)
}
