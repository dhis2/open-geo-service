import { type ReactNode } from 'react'
import { useParams } from 'react-router-dom'
import { Actions } from '../../../components/Actions'
import { Loaded, PageHeader, Section } from '../../../components/Page'
import { useFormChoices, usePipeline } from '../api'
import styles from '../PipelineForm.module.css'
import { PipelineTabs } from '../PipelinesPage'
import { PipelineForm } from './PipelineForm'

/** The create form, at /pipelines/new; `?workflow=`, `?destination=` and `?dataset=` preselect its inputs. */
export function NewPipelinePage() {
    const choices = useFormChoices()
    return (
        <Frame current="create">
            <Loaded query={choices} what="the form's choices">
                {(data) => <PipelineForm choices={data} />}
            </Loaded>
        </Frame>
    )
}

/** The same form at /pipelines/{id}/edit, filled in with the stored pipeline. */
export function EditPipelinePage() {
    const { pipelineId = '' } = useParams()
    const choices = useFormChoices()
    const pipeline = usePipeline(pipelineId)
    return (
        <Frame current="edit" editing={pipelineId}>
            <Loaded query={pipeline} what="the pipeline">
                {(stored) => (
                    <Loaded query={choices} what="the form's choices">
                        {(data) => <PipelineForm choices={data} stored={stored} />}
                    </Loaded>
                )}
            </Loaded>
        </Frame>
    )
}

function Frame({ current, editing, children }: { current: 'create' | 'edit'; editing?: string; children: ReactNode }) {
    return (
        <>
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
