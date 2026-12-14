import { Link, useParams } from 'react-router-dom'
import type { Schemas } from '../../api/client'
import { useDatasets, useDataSources } from '../../api/queries'
import { instanceUrl } from '../../app/config'
import { useMayOperate } from '../../components/Actions'
import { Code, Columns, LinkButtons, Loaded, Muted, PageHeader, primaryLink, Section } from '../../components/Page'
import { useWorkflows as usePipelineWorkflows } from '../pipelines/api'
import { Description, descriptionBlocks } from './description'
import { Parameters, ResultTags } from './Parameters'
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

/**
 * One workflow (GET /process_graphs/{id}): what it does, its parameters, the datasets it
 * produces and the recipes that run it when their input updates (both from GET /data-sources),
 * linked when GET /datasets holds them.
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
            <Columns
                side={
                    <>
                        <Produces workflow={workflow} results={results.map((r) => r.label)} />
                        <Automation workflowId={workflow.id} />
                        <Section title="Links">
                            <LinkButtons>
                                <KeepUpToDate workflowId={workflow.id} />
                                <a href={instanceUrl(`/process_graphs/${encodeURIComponent(workflow.id)}`)}>
                                    Process graph (JSON)
                                </a>
                            </LinkButtons>
                        </Section>
                    </>
                }
            >
                <Section title="Description">
                    {workflow.summary && <p className={styles.lead}>{workflow.summary}</p>}
                    {blocks.length > 0 ? (
                        <Description blocks={blocks} />
                    ) : (
                        !workflow.summary && <Muted>No description has been provided for this workflow.</Muted>
                    )}
                </Section>
                <Parameters parameters={(workflow.parameters ?? []) as Parameter[]} what="workflow" />
            </Columns>
        </>
    )
}

/**
 * A pipeline that keeps this workflow's values in a table dataset, for an operator, when a
 * pipeline can run the workflow (GET /pipelines/workflows). A workflow that reads a table already
 * has its values in one.
 */
function KeepUpToDate({ workflowId }: { workflowId: string }) {
    const mayOperate = useMayOperate()
    const offered = usePipelineWorkflows(mayOperate).data?.items.find((w) => w.id === workflowId)
    // Cached workflows outlive a sign-out, so the operator check stays in the guard.
    if (!mayOperate || !offered || offered.fields.some((f) => f.kind === 'dataset' && f.item_type === 'table')) {
        return null
    }
    const query = `?workflow=${encodeURIComponent(workflowId)}&destination=table`
    return (
        <Link className={primaryLink} to={`/new-pipeline${query}`}>
            Keep it up to date
        </Link>
    )
}

function Produces({ workflow, results }: { workflow: Workflow; results: string[] }) {
    const sources = useDataSources()
    const datasets = useDatasets()
    return (
        <Section title="Produces">
            <Loaded query={sources} what="the data sources">
                {(list) => {
                    const outputs = workflowOutputs(list).filter((o) => o.workflow === workflow.id)
                    if (outputs.length > 0) {
                        const held = new Set((datasets.data?.items ?? []).map((d) => d.dataset_id))
                        return <OutputList outputs={outputs} held={held} />
                    }
                    return <Muted>{results.length > 0 ? `${results.join(', ')}.` : 'No result is declared.'}</Muted>
                }}
            </Loaded>
        </Section>
    )
}

function OutputList({ outputs, held }: { outputs: Output[]; held: Set<string> }) {
    return (
        <ul className={styles.plain}>
            {outputs.map((o) => (
                <li key={o.id}>
                    {held.has(o.id) ? <Link to={`/datasets/${encodeURIComponent(o.id)}`}>{o.name}</Link> : o.name}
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
