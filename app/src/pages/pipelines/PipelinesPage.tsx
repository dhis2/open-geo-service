import {
    Button,
    DataTable,
    DataTableBody,
    DataTableCell,
    DataTableColumnHeader,
    DataTableHead,
    DataTableRow,
    Tab,
    TabBar,
    Tag,
} from '@dhis2/ui'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAccount } from '../../api/queries'
import { Loaded, Muted, PageHeader, Section } from '../../components/Page'
import { ViewSwitch } from '../../components/ViewSwitch'
import { usePipelines, type Pipeline } from './api'
import { DiagramLegend, PipelineDiagram } from './Diagram'
import { AutomationTabs } from './AutomationTabs'
import styles from './Pipelines.module.css'
import { delivery, policyShort, words } from './words'

const LEAD =
    'A pipeline shows the complete journey from source data, through workflows and derived datasets, to a destination.'

/** The configured pipelines, from GET /pipelines: each one's automation diagram, or a table. */
export function PipelinesPage() {
    const query = usePipelines()
    const count = query.data?.items.length
    return (
        <>
            <AutomationTabs current="pipelines" />
            <PageHeader
                title="Pipelines"
                tags={count !== undefined && <Tag>{`${count} configured`}</Tag>}
                lead={LEAD}
            />
            <PipelineTabs current="list" />
            <Loaded query={query} what="the pipelines">
                {(data) => (data.items.length ? <Pipelines items={data.items} /> : <Empty />)}
            </Loaded>
        </>
    )
}

/**
 * The tabs of the pipeline pages: the list, the create form, and the edit form when one is open.
 * The forms are left out on a read-only instance.
 */
export function PipelineTabs({ current, editing }: { current: 'list' | 'create' | 'edit'; editing?: string }) {
    const navigate = useNavigate()
    const readOnly = useAccount().data?.actions_closed === 'read-only'
    return (
        <div className={styles.tabs}>
            <TabBar>
                <Tab selected={current === 'list'} onClick={() => navigate('/pipelines')}>
                    Configured pipelines
                </Tab>
                {!readOnly && (
                    <Tab selected={current === 'create'} onClick={() => navigate('/pipelines/new')}>
                        Create pipeline
                    </Tab>
                )}
                {!readOnly && editing && <Tab selected>Edit {editing}</Tab>}
            </TabBar>
        </div>
    )
}

function Pipelines({ items }: { items: Pipeline[] }) {
    const [view, setView] = useState<'diagrams' | 'list'>('diagrams')
    return (
        <>
            <div className={styles.toolbar}>
                <ViewSwitch
                    selected={view}
                    onChange={setView}
                    options={[
                        { label: 'Diagrams', value: 'diagrams' },
                        { label: 'List', value: 'list' },
                    ]}
                />
            </div>
            {view === 'diagrams' ? <Diagrams items={items} /> : <List items={items} />}
        </>
    )
}

function Diagrams({ items }: { items: Pipeline[] }) {
    return (
        <>
            <DiagramLegend />
            {items.map((pipeline) => (
                <section key={pipeline.spec.id} className={styles.diagram} aria-label={title(pipeline)}>
                    <h3 className={styles.diagramTitle}>
                        <Link to={`/pipelines/${encodeURIComponent(pipeline.spec.id)}`}>{title(pipeline)}</Link>{' '}
                        <Tag>{words(delivery(pipeline.spec).mode)}</Tag>
                    </h3>
                    {pipeline.inputs.length === 0 && (
                        <p className={styles.note}>
                            Nothing feeds this pipeline yet: its workflow reads no dataset or feature collection.
                        </p>
                    )}
                    <PipelineDiagram pipelineId={pipeline.spec.id} workflowId={pipeline.spec.workflow.id} />
                </section>
            ))}
        </>
    )
}

function List({ items }: { items: Pipeline[] }) {
    return (
        <DataTable>
            <DataTableHead>
                <DataTableRow>
                    {['Pipeline', 'Workflow', 'Destination', 'Delivery', 'Validation', 'Dry run', 'Last run'].map(
                        (heading) => (
                            <DataTableColumnHeader key={heading}>{heading}</DataTableColumnHeader>
                        ),
                    )}
                </DataTableRow>
            </DataTableHead>
            <DataTableBody>
                {items.map((pipeline) => {
                    const run = pipeline.latest_run
                    return (
                        <DataTableRow key={pipeline.spec.id}>
                            <DataTableCell>
                                <Link to={`/pipelines/${encodeURIComponent(pipeline.spec.id)}`}>{title(pipeline)}</Link>
                            </DataTableCell>
                            <DataTableCell>
                                <span className={styles.mono}>{pipeline.spec.workflow.id}</span>
                            </DataTableCell>
                            <DataTableCell>
                                <span className={styles.mono}>{pipeline.spec.destination.plugin}</span>
                            </DataTableCell>
                            <DataTableCell>
                                <Tag>{words(delivery(pipeline.spec).mode)}</Tag>{' '}
                                <Muted>{policyShort(delivery(pipeline.spec).policy)}</Muted>
                            </DataTableCell>
                            <DataTableCell>
                                <Verdict
                                    value={
                                        pipeline.validation ? (pipeline.validation.valid ? 'valid' : 'invalid') : null
                                    }
                                    good="valid"
                                />
                            </DataTableCell>
                            <DataTableCell>
                                <Verdict value={dryRunVerdict(pipeline)} good="approved" />
                            </DataTableCell>
                            <DataTableCell>
                                {run ? (
                                    <>
                                        {run.start} to {run.end} <Muted>{words(run.trigger)}</Muted>
                                    </>
                                ) : (
                                    <Muted>none</Muted>
                                )}
                            </DataTableCell>
                        </DataTableRow>
                    )
                })}
            </DataTableBody>
        </DataTable>
    )
}

function Verdict({ value, good }: { value: string | null; good: string }) {
    if (value === null) {
        return <Muted>not yet</Muted>
    }
    return value === good ? <Tag positive>{value}</Tag> : <Tag negative>{value}</Tag>
}

function dryRunVerdict(pipeline: Pipeline): string | null {
    if (!pipeline.dry_run) {
        return null
    }
    if (pipeline.approved) {
        return 'approved'
    }
    return pipeline.dry_run.passed ? 'passed' : 'failed'
}

function Empty() {
    const navigate = useNavigate()
    const readOnly = useAccount().data?.actions_closed === 'read-only'
    return (
        <Section>
            <h3 className={styles.emptyTitle}>No pipelines yet</h3>
            <p className={styles.note}>
                Create one from a dataset&apos;s page, or here, when its inputs and destination are ready.
            </p>
            {!readOnly && (
                <Button primary onClick={() => navigate('/pipelines/new')}>
                    Create pipeline
                </Button>
            )}
        </Section>
    )
}

export function title(pipeline: Pipeline): string {
    return pipeline.spec.name || pipeline.spec.id
}
