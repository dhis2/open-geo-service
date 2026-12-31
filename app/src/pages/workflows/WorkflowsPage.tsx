import { Card, Tag } from '@dhis2/ui'
import { Link, useMatch, useNavigate } from 'react-router-dom'
import { useDatasets, useDataSources } from '../../api/queries'
import { Loaded, Muted, PageHeader, Section } from '../../components/Page'
import { datasetPath } from '../datasets/dataset'
import { useWorkflows as usePipelineWorkflows } from '../pipelines/api'
import { EditorLink } from './EditorLink'
import { ResultTags } from './Parameters'
import { useWorkflows, workflowOutputs, workflowResults, workflowTitle, type Output, type Workflow } from './model'
import { ProcessesModal } from './ProcessesModal'
import styles from './Workflows.module.css'

/**
 * The workflows (GET /process_graphs), with the datasets each has produced (GET /datasets), and the
 * processes they are made of over them at /processes and /processes/{id}.
 */
export function WorkflowsPage() {
    const navigate = useNavigate()
    const process = useMatch('/processes/:id?')
    const workflows = useWorkflows()
    const sources = useDataSources()
    const datasets = useDatasets()
    return (
        <>
            <PageHeader
                title="Workflows"
                lead={
                    <>
                        A workflow combines a set of <Link to="/processes">processing steps</Link> to compute new data
                        from your datasets, such as an anomaly or values per district. To run one on each update and
                        send the result to a system such as DHIS2, set up a <Link to="/pipelines">pipeline</Link>.
                    </>
                }
                actions={<EditorLink />}
            />
            <Loaded query={workflows} what="the workflows">
                {(data) => (
                    <Loaded query={sources} what="the data sources">
                        {(list) => (
                            <Catalogue
                                workflows={data.processes}
                                outputs={workflowOutputs(list, datasets.data?.items)}
                            />
                        )}
                    </Loaded>
                )}
            </Loaded>
            {process && (
                <ProcessesModal id={process.params.id} onClose={() => navigate('/workflows', { replace: true })} />
            )}
        </>
    )
}

function Catalogue({ workflows, outputs }: { workflows: Workflow[]; outputs: Output[] }) {
    const sorted = [...workflows].sort((a, b) => a.id.localeCompare(b.id))
    const ids = new Set(sorted.map((w) => w.id))
    // The workflows a pipeline can run are the ones whose page has a Run form.
    const runnable = new Set(usePipelineWorkflows().data?.items.map((w) => w.id))
    const saved = outputs.filter((o) => o.workflow === null)
    // A workflow output whose workflow is not registered here is still listed, not dropped.
    const unattributed = outputs.filter((o) => o.workflow !== null && !ids.has(o.workflow))
    return (
        <>
            {sorted.length === 0 ? (
                <p>
                    <Muted>No workflows are registered.</Muted>
                </p>
            ) : (
                <div className={styles.tiles}>
                    {sorted.map((w) => {
                        const count = outputs.filter((o) => o.workflow === w.id).length
                        return (
                            <Card key={w.id}>
                                <Link className={styles.tile} to={`/workflows/${encodeURIComponent(w.id)}`}>
                                    <h3>{workflowTitle(w.id)}</h3>
                                    {w.summary && <p className={styles.summary}>{w.summary}</p>}
                                    <span className={styles.chips}>
                                        {runnable.has(w.id) && <Tag neutral>Run here</Tag>}
                                        <ResultTags results={workflowResults(w)} />
                                        {count > 0 && <Tag>{`${count} dataset${count === 1 ? '' : 's'}`}</Tag>}
                                    </span>
                                </Link>
                            </Card>
                        )
                    })}
                </div>
            )}
            <OutputSection
                title="Saved by openEO jobs"
                lead="Datasets an openEO job published with save_result."
                outputs={saved}
            />
            <OutputSection
                title="Other workflow outputs"
                lead="Datasets produced by a workflow that is not registered on this instance."
                outputs={unattributed}
            />
        </>
    )
}

/** Outputs no registered workflow lists, each linked to its page. */
function OutputSection({ title, lead, outputs }: { title: string; lead: string; outputs: Output[] }) {
    if (outputs.length === 0) {
        return null
    }
    return (
        <Section title={title}>
            <p>
                <Muted>{lead}</Muted>
            </p>
            <ul className={styles.plain}>
                {outputs.map((o) => (
                    <li key={o.id}>
                        <Link to={datasetPath(o.id)}>{o.name}</Link>
                    </li>
                ))}
            </ul>
        </Section>
    )
}
