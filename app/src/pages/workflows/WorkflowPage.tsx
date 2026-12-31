import { Tab, TabBar } from '@dhis2/ui'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import type { Schemas } from '../../api/client'
import { useDatasets, useDataSources } from '../../api/queries'
import { instanceUrl } from '../../app/config'
import { Code, Columns, LinkButtons, Loaded, Muted, PageHeader, Section } from '../../components/Page'
import { useWorkflows as usePipelineWorkflows } from '../pipelines/api'
import { Description, descriptionBlocks } from './description'
import { EditorLink, stepsUrl } from './EditorLink'
import { Parameters, ResultTags } from './Parameters'
import { RunSection } from './RunForm'
import {
    recipesOf,
    useWorkflow,
    workflowOutputs,
    workflowResults,
    workflowTitle,
    type Output,
    type Parameter,
    type Recipe,
    type Workflow,
} from './model'
import styles from './Workflows.module.css'

type TabId = 'description' | 'parameters' | 'run'

const TABS: { id: TabId; label: string }[] = [
    { id: 'description', label: 'Description' },
    { id: 'parameters', label: 'Parameters' },
    { id: 'run', label: 'Run' },
]

/**
 * One workflow (GET /process_graphs/{id}) in tabs, the open one kept in the address: what it does,
 * with, of the datasets this instance holds (GET /datasets), those it produced and those whose
 * recipe runs it when their input updates (both from GET /data-sources); its parameters; and a run.
 */
export function WorkflowPage() {
    const { id = '' } = useParams()
    const workflow = useWorkflow(id)
    return (
        <Loaded query={workflow} what="the workflow">
            {(record) => <Detail workflow={record} />}
        </Loaded>
    )
}

function Detail({ workflow }: { workflow: Workflow }) {
    // The workflows a pipeline can run are the ones a run here can save as CSV: they return data.
    const pipelineWorkflows = usePipelineWorkflows()
    const offered = pipelineWorkflows.data?.items.find((w) => w.id === workflow.id)
    const [params, setParams] = useSearchParams()
    const tab = TABS.find((t) => t.id === params.get('tab'))?.id ?? 'description'
    const open = (id: TabId) => setParams(id === 'description' ? {} : { tab: id }, { replace: true })
    const results = workflowResults(workflow)
    const blocks = descriptionBlocks(workflow.description)
    return (
        <>
            <PageHeader
                title={workflowTitle(workflow.id)}
                crumbs={[{ to: '/workflows', label: 'Workflows' }]}
                current={workflow.id}
                tags={<ResultTags results={results} />}
            />
            <div className={styles.tabs}>
                <TabBar>
                    {TABS.map(({ id, label }) => (
                        <Tab key={id} selected={id === tab} onClick={() => open(id)}>
                            {label}
                        </Tab>
                    ))}
                </TabBar>
            </div>
            {/* Hidden rather than removed, so a run and its values outlast a look at another tab. */}
            <div role="tabpanel" aria-label="Description" hidden={tab !== 'description'}>
                <Columns
                    side={
                        <>
                            <Produces workflow={workflow} results={results.map((r) => r.label)} />
                            <Automation workflowId={workflow.id} />
                            <Section title="Links">
                                <LinkButtons>
                                    <a href={stepsUrl(workflow.id)}>View steps in openEO Editor</a>
                                    <a href={instanceUrl(`/process_graphs/${encodeURIComponent(workflow.id)}`)}>
                                        Process graph (JSON)
                                    </a>
                                </LinkButtons>
                            </Section>
                        </>
                    }
                >
                    <Section>
                        {workflow.summary && <p className={styles.lead}>{workflow.summary}</p>}
                        {blocks.length > 0 ? (
                            <Description blocks={blocks} />
                        ) : (
                            !workflow.summary && <Muted>No description has been provided for this workflow.</Muted>
                        )}
                    </Section>
                </Columns>
            </div>
            <div role="tabpanel" aria-label="Parameters" hidden={tab !== 'parameters'}>
                <Parameters parameters={(workflow.parameters ?? []) as Parameter[]} what="workflow" />
            </div>
            <div role="tabpanel" aria-label="Run" hidden={tab !== 'run'}>
                <Loaded query={pipelineWorkflows} what="the workflows that run here">
                    {() => (offered ? <RunSection workflow={offered} /> : <RunInEditor id={workflow.id} />)}
                </Loaded>
            </div>
        </>
    )
}

/** For a workflow that returns no values to show here: the editor runs any workflow. */
function RunInEditor({ id }: { id: string }) {
    return (
        <Section>
            <p>
                This workflow cannot be run from this page yet. You can run it in the openEO editor: fill in and submit
                its parameters there, then choose <strong>Create Batch Job</strong>.
            </p>
            <EditorLink workflow={id} />
        </Section>
    )
}

function Produces({ workflow, results }: { workflow: Workflow; results: string[] }) {
    const sources = useDataSources()
    const datasets = useDatasets()
    return (
        <Section title="Produces">
            <Loaded query={sources} what="the data sources">
                {(list) => {
                    const outputs = workflowOutputs(list, datasets.data?.items).filter(
                        (o) => o.workflow === workflow.id,
                    )
                    if (outputs.length > 0) {
                        return <OutputList outputs={outputs} />
                    }
                    return <Muted>{results.length > 0 ? `${results.join(', ')}.` : 'No result is declared.'}</Muted>
                }}
            </Loaded>
        </Section>
    )
}

function OutputList({ outputs }: { outputs: Output[] }) {
    return (
        <ul className={styles.plain}>
            {outputs.map((o) => (
                <li key={o.id}>
                    <Link to={`/datasets/${encodeURIComponent(o.id)}`}>{o.name}</Link>
                </li>
            ))}
        </ul>
    )
}

function Automation({ workflowId }: { workflowId: string }) {
    const sources = useDataSources()
    const datasets = useDatasets()
    return (
        <Section title="Automation">
            <Loaded query={sources} what="the data sources">
                {(list) => (
                    <Loaded query={datasets} what="the datasets">
                        {(data) => (
                            <Refreshes recipes={recipesOf(list)} workflowId={workflowId} datasets={data.items ?? []} />
                        )}
                    </Loaded>
                )}
            </Loaded>
        </Section>
    )
}

function Refreshes({
    recipes,
    workflowId,
    datasets,
}: {
    recipes: Recipe[]
    workflowId: string
    datasets: Schemas['DatasetRecord'][]
}) {
    const held = new Set(datasets.map((d) => d.dataset_id))
    // As the derivations do: a recipe refreshes on an input, and only a derived dataset that exists.
    const refreshes = recipes.filter((r) => r.workflow === workflowId && r.input && held.has(r.output))
    if (refreshes.length === 0) {
        return <Muted>No automation runs this workflow on this instance.</Muted>
    }
    return (
        <>
            {refreshes.map((r) => (
                <div key={r.output} className={styles.trigger}>
                    <p>
                        <Link to={`/datasets/${encodeURIComponent(r.output)}`}>{r.output}</Link> is computed again when{' '}
                        {r.input && held.has(r.input) ? (
                            <Link to={`/datasets/${encodeURIComponent(r.input)}`}>{r.input}</Link>
                        ) : (
                            <Code>{r.input}</Code>
                        )}{' '}
                        is updated.
                    </p>
                    {Object.keys(r.arguments).length > 0 && (
                        <pre className={styles.pre}>
                            <code>{JSON.stringify(r.arguments, null, 2)}</code>
                        </pre>
                    )}
                </div>
            ))}
        </>
    )
}
