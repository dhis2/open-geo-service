import { type ReactNode } from 'react'
import { useParams } from 'react-router-dom'
import { useDatasets } from '../../../api/queries'
import { Actions } from '../../../components/Actions'
import { Loaded, PageHeader, Section } from '../../../components/Page'
import { useDestinations, usePipeline, useWorkflows, type Pipeline } from '../api'
import styles from '../PipelineForm.module.css'
import { AutomationTabs } from '../AutomationTabs'
import { PipelineTabs } from '../PipelinesPage'
import { PipelineForm } from './PipelineForm'

/** The create form, at /new-pipeline; `?workflow=`, `?destination=`, `?dataset=` and `?features=` preselect its inputs. */
export function NewPipelinePage() {
    return (
        <Frame current="create">
            <Form />
        </Frame>
    )
}

/** The same form at /pipelines/{id}/edit, filled in with the stored pipeline. */
export function EditPipelinePage() {
    const { pipelineId = '' } = useParams()
    const pipeline = usePipeline(pipelineId)
    return (
        <Frame current="edit" editing={pipelineId}>
            <Loaded query={pipeline} what="the pipeline">
                {(stored) => <Form stored={stored} />}
            </Loaded>
        </Frame>
    )
}

/** The form, once the workflows and destinations a pipeline can use are read. */
function Form({ stored }: { stored?: Pipeline }) {
    const workflows = useWorkflows()
    const destinations = useDestinations()
    // Read before the form opens, so `?dataset=` binds only parameters of the dataset's type.
    const datasets = useDatasets()
    return (
        <Loaded query={workflows} what="the workflows">
            {(w) => (
                <Loaded query={destinations} what="the destinations">
                    {(d) => (
                        <Loaded query={datasets} what="the datasets">
                            {(list) => (
                                <PipelineForm
                                    workflows={w}
                                    destinations={d}
                                    datasets={list.items ?? []}
                                    stored={stored}
                                />
                            )}
                        </Loaded>
                    )}
                </Loaded>
            )}
        </Loaded>
    )
}

function Frame({ current, editing, children }: { current: 'create' | 'edit'; editing?: string; children: ReactNode }) {
    return (
        <>
            <AutomationTabs current="pipelines" />
            <PageHeader
                title="Pipelines"
                lead="A pipeline shows the complete journey from source data, through workflows and derived datasets, to a destination."
            />
            <PipelineTabs current={current} editing={editing} />
            <Section title={editing ? 'Edit pipeline' : 'New pipeline'}>
                <p className={styles.note}>
                    Saving validates the workflow binding, the inputs and the destination, and refuses the pipeline when
                    a check fails. A new pipeline starts in dry-run mode and sends nothing that a destination stores.
                </p>
                <Actions action="create or edit pipelines">{children}</Actions>
            </Section>
        </>
    )
}
