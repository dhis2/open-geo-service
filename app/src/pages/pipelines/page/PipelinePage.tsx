import { Button } from '@dhis2/ui'
import { type ReactNode } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useAccount } from '../../../api/queries'
import { Loaded, PageHeader } from '../../../components/Page'
import { usePipeline, type Pipeline } from '../api'
import { DiagramLegend, PipelineDiagram } from '../Diagram'
import styles from '../Pipelines.module.css'
import { title } from '../PipelinesPage'
import { delivery, words } from '../words'
import { Definition } from './Definition'
import { Delete } from './Delete'
import { Delivery } from './Delivery'
import { DryRunFold } from './DryRun'
import { useDefaultRange } from './range'
import { Runs } from './Runs'
import { ValidationFold } from './Validation'

/** One pipeline, from GET /pipelines/{id} and its runs: its definition, checks, dry run, delivery and runs. */
export function PipelinePage() {
    const { pipelineId = '' } = useParams()
    const query = usePipeline(pipelineId)
    return (
        <Loaded query={query} what="the pipeline">
            {(pipeline) => <PipelineView pipeline={pipeline} />}
        </Loaded>
    )
}

function PipelineView({ pipeline }: { pipeline: Pipeline }) {
    const navigate = useNavigate()
    const spec = pipeline.spec
    const readOnly = useAccount().data?.actions_closed === 'read-only'
    const range = useDefaultRange(pipeline)
    return (
        <>
            <PageHeader
                title={title(pipeline)}
                crumbs={[{ to: '/pipelines', label: 'Pipelines' }]}
                current={spec.id}
                actions={
                    !readOnly && (
                        <Button primary onClick={() => navigate(`/pipelines/${encodeURIComponent(spec.id)}/edit`)}>
                            Edit pipeline
                        </Button>
                    )
                }
            />
            <DiagramLegend />
            <PipelineDiagram pipelineId={spec.id} workflowId={spec.workflow.id} />
            <ol className={styles.flow} aria-label="Pipeline flow">
                <FlowStep label="Workflow">{spec.workflow.id}</FlowStep>
                <FlowStep label="Runs">
                    {delivery(spec).policy === 'on_update' ? 'after each update' : 'by hand'}
                </FlowStep>
                <FlowStep label="Destination">{pipeline.destination.title}</FlowStep>
                <FlowStep label="Delivery">{words(delivery(spec).mode)}</FlowStep>
            </ol>
            <Definition pipeline={pipeline} />
            <ValidationFold pipeline={pipeline} />
            <DryRunFold pipeline={pipeline} range={range} />
            <Delivery pipeline={pipeline} />
            <Runs pipeline={pipeline} range={range} />
            {!readOnly && <Delete pipeline={pipeline} />}
        </>
    )
}

function FlowStep({ label, children }: { label: string; children: ReactNode }) {
    return (
        <li>
            <span className={styles.flowLabel}>{label}</span>
            <strong>{children}</strong>
        </li>
    )
}
