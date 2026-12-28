import { CircularLoader, Tag } from '@dhis2/ui'
import { isDimensionless } from 'open-geo-service'
import type { ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useDatasets } from '../../api/queries'
import { useStacCollection, useStacThumbnail } from '../../api/stac'
import { instanceUrl } from '../../app/config'
import { useMayOperate } from '../../components/Actions'
import { ColourRamp, colormapLabel } from '../../components/ColourRamp'
import { Columns, Facts, LinkButtons, Loaded, PageHeader, primaryLink, Section } from '../../components/Page'
import { capitalise, datasetKind, dateTime, paragraphs, periodRange } from '../../format'
import { isDerived, originOf, releaseLabel } from './dataSource'
import { licenceOf, stacPath, useDataset, useTemplate, type Dataset, type Template } from './dataset'
import { ClassLegend, RangeLabel, UPDATES } from '../../components/Display'
import { AddDataset } from './AddDataset'
import { Derived } from './Derived'
import { useFollowedJob } from './job'
import { LatestJob } from './LatestJob'
import { LicencePanel } from './LicencePanel'
import { Source } from './Source'
import { Updates } from './Updates'
import styles from './DatasetPage.module.css'

/**
 * One dataset, at one address: the form that adds it while this instance does not hold it, and the
 * dataset once it does. The job writing it is followed here, so the page goes from one to the other
 * when a first ingestion ends, and every visitor sees its progress or why it failed.
 */
export function DatasetPage() {
    const { id = '' } = useParams()
    const query = useDataset(id)
    const followed = useFollowedJob(id)
    return (
        <Loaded query={query} what="the dataset">
            {(dataset) =>
                dataset ? (
                    <WithTemplate dataset={dataset} job={<LatestJob {...followed} />} />
                ) : followed.pending ? (
                    // Its job says whether to offer the form, so the form does not flash by.
                    <CircularLoader small />
                ) : (
                    <AddDataset id={id} followed={followed} />
                )
            }
        </Loaded>
    )
}

function WithTemplate({ dataset, job }: { dataset: Dataset; job: ReactNode }) {
    const template = useTemplate(dataset)
    if (template.isPending) {
        return null
    }
    // The page still describes the dataset when its template cannot be read.
    return <Detail dataset={dataset} template={template.data ?? null} job={job} />
}

/**
 * The dataset, from GET /datasets/{id}, with what its template (GET /data-sources/{id}) adds: what
 * it holds, where it came from, how it is kept current, and where to read it.
 */
function Detail({ dataset, template, job }: { dataset: Dataset; template: Template | null; job: ReactNode }) {
    const kind = datasetKind(dataset.itemType)
    const published = dataset.publication.status === 'published'
    const coverage = periodRange(dataset.extent)
    const collection = useStacCollection(stacPath(dataset)).data
    // Rasters and feature collections are drawn on the map; a table only when its collection has a
    // render, which it has when it reports on features.
    const onMap = kind !== 'table' || Boolean(collection?.renders)
    const rows = kind === 'table' ? collection?.['table:row_count'] : undefined
    return (
        <>
            <PageHeader
                title={dataset.dataset_name || dataset.dataset_id}
                crumbs={[{ to: '/datasets', label: 'Datasets' }]}
                current={dataset.dataset_id}
                tags={
                    <>
                        <Tag positive={published} neutral={!published}>
                            {published ? 'published' : 'unpublished'}
                        </Tag>
                        {originOf(dataset, template ? [template] : []) === 'derived' && <Tag>derived</Tag>}
                    </>
                }
                lead={
                    coverage && (
                        <>
                            {dataset.period_type && (
                                <span className={styles.period}>{capitalise(dataset.period_type)}</span>
                            )}
                            {coverage}
                        </>
                    )
                }
            />
            {job}
            <Columns
                side={
                    <>
                        <Section title="Source">
                            <Source dataset={dataset} template={template} />
                        </Section>
                        <Section title="Updates">
                            <Updates dataset={dataset} template={template} />
                        </Section>
                        <Derived dataset={dataset} />
                        <Access dataset={dataset} onMap={onMap} />
                        <Status dataset={dataset} template={template} />
                    </>
                }
            >
                {onMap && <Thumbnail dataset={dataset} />}
                <Section title="Description">
                    {dataset.description ? (
                        paragraphs(dataset.description).map((text, index) => <p key={index}>{text}</p>)
                    ) : (
                        <p className={styles.note}>No description has been provided for this dataset.</p>
                    )}
                </Section>
                <Section title="About">
                    <Facts rows={about(dataset, template, coverage !== null, rows)} />
                </Section>
                <LicencePanel
                    licence={licenceOf(dataset, template)}
                    attribution={template?.attribution}
                    what={kind === 'vector' ? 'collection' : 'data'}
                />
            </Columns>
        </>
    )
}

/**
 * A published dataset's thumbnail is its STAC collection's thumbnail asset; an unpublished one is
 * not in the catalog, so it comes from the dataset's own thumbnail route.
 */
function Thumbnail({ dataset }: { dataset: Dataset }) {
    const collection = stacPath(dataset)
    const stac = useStacThumbnail(collection)
    if (collection && stac.isPending) {
        return <div className={styles.thumb} />
    }
    const src = stac.data ?? instanceUrl(`/datasets/${encodeURIComponent(dataset.dataset_id)}/thumbnail.png`)
    return (
        <div className={styles.thumb}>
            <img
                src={src}
                alt={`Preview of ${dataset.dataset_name}`}
                onError={(event) => {
                    event.currentTarget.hidden = true
                    event.currentTarget.nextElementSibling?.removeAttribute('hidden')
                }}
            />
            <span hidden>No preview yet</span>
        </div>
    )
}

/** What the dataset measures; a fact without a value is left out. Where it came from is under Source. */
function about(
    dataset: Dataset,
    template: Template | null,
    hasCoverage: boolean,
    rows: number | undefined,
): [string, ReactNode][] {
    const { xmin, ymin, xmax, ymax } = dataset.extent.spatial
    return [
        // First, because it is what a reader copies into a process graph or an export.
        ['Identifier', dataset.dataset_id],
        ['Variable', dataset.variable],
        ['Standard name', template?.standard_name],
        ['Units', isDimensionless(dataset.units) ? 'none (dimensionless)' : dataset.units],
        // A table's size; its rows are under Access, as CSV and JSON.
        ['Rows', rows === undefined ? '' : rows.toLocaleString('en')],
        ['Cell methods', template?.cell_methods],
        // Under the title when there is a coverage; a climatology has none, so its period type
        // stays here rather than disappearing from the page.
        ['Period type', hasCoverage ? '' : dataset.period_type],
        ['Direction', template?.temporal_direction],
        ['Resolution', dataset.resolution],
        ['Bounding box', [xmin, ymin, xmax, ymax].map((value) => value.toFixed(4)).join(', ')],
        ['Short name', dataset.short_name],
    ]
}

/**
 * The feature collection a table was computed over: the one its provenance names among its
 * inputs. A table from a template has no provenance, and the form then asks for it.
 */
function reportsOn(dataset: Dataset, datasets: Pick<Dataset, 'dataset_id' | 'itemType'>[]): string | null {
    const collections = new Set(datasets.filter((d) => datasetKind(d.itemType) === 'vector').map((d) => d.dataset_id))
    const inputs = (dataset.provenance?.inputs ?? []).filter((input) => collections.has(input.dataset_id))
    return inputs.length === 1 ? inputs[0]!.dataset_id : null
}

function Access({ dataset, onMap }: { dataset: Dataset; onMap: boolean }) {
    const mayOperate = useMayOperate()
    const collection = reportsOn(dataset, useDatasets().data?.items ?? [])
    const id = dataset.dataset_id
    const kind = datasetKind(dataset.itemType)
    const published = dataset.publication.status === 'published'
    const query = `?dataset=${encodeURIComponent(id)}`
    // DHIS2 takes a value per period, so a table with no period has nothing it can send.
    const sendsToDhis2 = published && mayOperate && kind === 'table' && Boolean(dataset.period_type)
    // The other maps the dataset opens in, such as Portolan Browser, go under the map viewer.
    const elsewhere = (dataset.links ?? []).filter((link) => link.rel === 'alternate')
    return (
        <Section title="Access">
            <LinkButtons>
                {published && onMap && (
                    <Link className={primaryLink} to={`/map${query}`}>
                        View as map
                    </Link>
                )}
                {elsewhere.map((link) => (
                    <a key={link.href} href={link.href}>
                        {link.title}
                    </a>
                ))}
                {/* A table's or feature collection's stored rows; a raster has none. */}
                {published && kind !== 'raster' && <Link to={`/table${query}`}>View as table</Link>}
                {/* A pipeline's dataset input takes a raster; a feature collection is its geometries. */}
                {published && mayOperate && kind === 'raster' && (
                    <Link to={`/new-pipeline${query}`}>Create pipeline</Link>
                )}
                {/* values_from_table sends the stored values as they are, so DHIS2 gets what the table holds. */}
                {sendsToDhis2 && (
                    <Link
                        to={`/new-pipeline${query}&workflow=values_from_table&destination=dhis2${collection ? `&features=${encodeURIComponent(collection)}` : ''}`}
                    >
                        Send to DHIS2
                    </Link>
                )}
                {(dataset.links ?? [])
                    .filter((link) => link.rel !== 'self' && link.rel !== 'alternate')
                    .map((link) => (
                        <a key={link.href} href={instanceUrl(link.href)}>
                            {link.title}
                        </a>
                    ))}
                <a href={instanceUrl(`/datasets/${encodeURIComponent(id)}`)}>Metadata (JSON)</a>
            </LinkButtons>
            {/* load_table refuses another key column (a class, a second reducer), at the dry run. */}
            {sendsToDhis2 && (
                <p className={styles.note}>Send to DHIS2 takes a table with one value per feature and period.</p>
            )}
            {!published && (
                <p className={styles.note}>
                    This dataset is not published, so it is not in the map viewer or the STAC catalog.
                </p>
            )}
        </Section>
    )
}

function Status({ dataset, template }: { dataset: Dataset; template: Template | null }) {
    const raster = datasetKind(dataset.itemType) === 'raster'
    const classes = template?.classes ?? []
    const syncKind = template?.sync?.kind ?? ''
    const colormap = template?.display?.colormap
    const scaled = raster && classes.length === 0
    return (
        <Section title={raster ? 'Status and display' : 'Status'}>
            <Facts
                rows={[
                    ['Publication', dataset.publication.status === 'published' ? 'published' : 'unpublished'],
                    ['Published', dateTime(dataset.publication.published_at)],
                    // A derived dataset has no source to sync with; its recipe says what updates it.
                    ['Updates', template && isDerived(template) ? '' : (UPDATES[syncKind] ?? syncKind)],
                    ['Release', releaseLabel(template)],
                    // Above the scale it describes: the range is what makes the colours mean anything.
                    ['Display range', scaled ? <RangeLabel display={template?.display} /> : ''],
                    ['Colour scale', scaled ? colormapLabel(colormap) : ''],
                ]}
            />
            {classes.length > 0 ? <ClassLegend classes={classes} /> : scaled && <ColourRamp colormap={colormap} />}
        </Section>
    )
}
