import { NoticeBox } from '@dhis2/ui'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { useDatasets } from '../../api/queries'
import { useStacProcessing } from '../../api/stac'
import { Code } from '../../components/Page'
import { datasetKind } from '../../format'
import { datasetPath, stacPath, type Dataset, type Described, type Template } from './dataset'
import { isPrimary } from './dataSource'
import { linked, providerLinks, updateLabel } from './facts'
import { RecipeSection } from './RecipeSection'
import styles from './DatasetPage.module.css'

/**
 * Where the dataset came from: the product, its providers and the plugin that fetches it, or for a
 * derived one the recipe, or the single run, that computed it, with what its provenance records of the run.
 */
export function Source({
    dataset,
    template,
    described,
}: {
    dataset: Dataset
    template: Template | null
    described: Described
}) {
    const datasets = useDatasets().data?.items
    const recipe = template?.recipe?.workflow ? template.recipe : null
    const plugin = template && isPrimary(template) ? template.ingestion?.plugin || template.provider : null
    const made = recipe ? null : madeBy(dataset, template)
    return (
        <>
            {recipe && <RecipeSection recipe={recipe} datasets={datasets} held />}
            {made && <p className={styles.note}>{made}</p>}
            <Rows
                rows={[
                    ['Product', linked(described.source ?? '', described.sourceUrl)],
                    ['Providers', providerLinks(described.providers)],
                    ['Plugin', plugin && <Code>{plugin}</Code>],
                    ['Updates', template && updateLabel(template)],
                    ['Release', described.release],
                ]}
            />
            {/* The recipe names its inputs already. */}
            <Provenance dataset={dataset} inputs={!recipe?.parameters} />
        </>
    )
}

/** How a dataset with no recipe was computed; null for one that was fetched, or registered by hand. */
function madeBy(dataset: Dataset, template: Template | null): string | null {
    if (datasetKind(dataset.itemType) === 'vector' || (template && isPrimary(template))) {
        return null
    }
    const run = dataset.provenance?.producer_kind === 'workflow_run'
    if (datasetKind(dataset.itemType) === 'table' && !run) {
        return 'Computed by a pipeline.'
    }
    return dataset.provenance || template?.generated ? 'Made by a single workflow run.' : null
}

function Provenance({ dataset, inputs: listed }: { dataset: Dataset; inputs: boolean }) {
    const provenance = dataset.provenance
    // A published dataset's collection says how it was computed, after its job is deleted too.
    const processing = useStacProcessing(provenance ? stacPath(dataset) : undefined).data
    if (!provenance) {
        return null
    }
    const inputs = provenance.inputs ?? []
    const changed = inputs.filter((input) => input.changed).map((input) => input.dataset_id)
    const rows: [string, ReactNode][] = [
        ...(listed ? inputs : []).map((input): [string, ReactNode] => [
            'Input',
            <Link to={datasetPath(input.dataset_id)}>
                {input.changed ? `${input.dataset_id} (updated since)` : input.dataset_id}
            </Link>,
        ]),
        processing?.process
            ? [
                  'Process',
                  <details>
                      <summary>openEO process graph</summary>
                      <pre className={styles.graph}>{JSON.stringify(processing.process, null, 2)}</pre>
                  </details>,
              ]
            : ['Process graph digest', provenance.process_sha256 && <Code>{provenance.process_sha256}</Code>],
        ['Open Geo Service version', provenance.ogs_version && <Code>{provenance.ogs_version}</Code>],
    ]
    return (
        <>
            {changed.length > 0 && (
                <NoticeBox warning>
                    {changed.join(', ')} {changed.length === 1 ? 'has' : 'have'} been updated since this dataset was
                    produced. Run its workflow again to bring it up to date.
                </NoticeBox>
            )}
            {processing?.lineage && <p className={styles.note}>{processing.lineage}</p>}
            <Rows rows={rows} />
        </>
    )
}

/** Label and value pairs, as `Facts`, but where several may share a label, such as "Input". */
function Rows({ rows }: { rows: [string, ReactNode][] }) {
    return (
        <dl className={styles.facts}>
            {rows
                .filter(([, value]) => value)
                .map(([label, value], index) => (
                    <div key={index}>
                        <dt>{label}</dt>
                        <dd>{value}</dd>
                    </div>
                ))}
        </dl>
    )
}
