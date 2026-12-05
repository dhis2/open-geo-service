import { Button, InputField, NoticeBox, SingleSelectField, SingleSelectOption } from '@dhis2/ui'
import { useState } from 'react'
import { Controller, useForm, useWatch } from 'react-hook-form'
import { useNavigate } from 'react-router-dom'
import { type Schemas } from '../../../api/client'
import { Muted } from '../../../components/Page'
import { type Destinations, type Pipeline, type Workflows } from '../api'
import { CheckList } from '../Checks'
import { fromSettings, type Values } from '../formValues'
import styles from '../PipelineForm.module.css'
import { DestinationStep } from './DestinationStep'
import { RunModeStep } from './RunModeStep'
import { SaveError, settingFields, useChoiceLookup, useInitialValues, useResolver, useSave } from './submit'
import { WorkflowStep } from './WorkflowStep'

export function PipelineForm({
    workflows: workflowList,
    destinations: destinationList,
    datasets,
    stored: current,
}: {
    workflows: Workflows
    destinations: Destinations
    datasets: Schemas['DatasetRecord'][]
    stored?: Pipeline
}) {
    const navigate = useNavigate()
    // The pipeline as the form opened it: a refetch must not move the revision a save is checked
    // against, or the save would overwrite a change made since without a conflict.
    const [stored] = useState(current)
    const editing = stored?.spec.id
    const lookup = useChoiceLookup({ workflows: workflowList, destinations: destinationList })
    const { destinations, pickWorkflow, pickDestination } = lookup
    const initial = useInitialValues(stored, lookup, datasets)
    const resolver = useResolver(lookup)
    const form = useForm<Values>({ defaultValues: initial, resolver })
    const workflow = pickWorkflow(useWatch({ control: form.control, name: 'workflow' }))
    const destination = pickDestination(useWatch({ control: form.control, name: 'destination' }))
    const fields = settingFields(destination)
    const save = useSave({ stored, workflow, fields })

    if (!workflowList.items.length) {
        return (
            <p className={styles.note}>
                No registered workflow can run in a pipeline: it needs a temporal-interval parameter and must return
                data rather than save it.
            </p>
        )
    }
    if (!destinationList.items.length) {
        return <p className={styles.note}>No export plugin is a pipeline destination.</p>
    }

    const labels = stored?.validation?.labels ?? {}
    const { control } = form
    const failure = save.error
    return (
        <form onSubmit={form.handleSubmit((values) => save.mutate(values))} noValidate>
            {failure && (
                <NoticeBox
                    error
                    title={
                        failure instanceof SaveError && failure.checks.length
                            ? editing
                                ? 'The changes were not saved'
                                : 'The pipeline was not saved'
                            : 'Not saved'
                    }
                >
                    {failure instanceof SaveError && failure.checks.length ? (
                        <CheckList checks={failure.checks.filter((check) => check.status !== 'pass')} />
                    ) : (
                        failure.message
                    )}
                </NoticeBox>
            )}
            <div className={styles.grid}>
                <Controller
                    control={control}
                    name="workflow"
                    render={({ field }) => (
                        <SingleSelectField
                            label="Workflow"
                            selected={field.value}
                            onChange={({ selected }) => {
                                field.onChange(selected)
                                form.setValue('args', {})
                            }}
                        >
                            {workflowList.items.map((w) => (
                                <SingleSelectOption key={w.id} value={w.id} label={`${w.id}: ${w.summary}`} />
                            ))}
                        </SingleSelectField>
                    )}
                />
                <Controller
                    control={control}
                    name="destination"
                    render={({ field }) => (
                        <SingleSelectField
                            label="Output"
                            selected={field.value}
                            onChange={({ selected }) => {
                                field.onChange(selected)
                                const next = fromSettings({}, settingFields(destinations.get(selected)))
                                form.setValue('settings', next.settings)
                                form.setValue('rows', next.rows)
                            }}
                        >
                            {destinationList.items.map((d) => (
                                <SingleSelectOption key={d.id} value={d.id} label={`${d.form.title} (${d.format})`} />
                            ))}
                        </SingleSelectField>
                    )}
                />
            </div>

            <fieldset className={styles.step}>
                <legend>
                    <span>1</span> Identify the pipeline
                </legend>
                <div className={styles.grid}>
                    <Controller
                        control={control}
                        name="id"
                        render={({ field, fieldState }) => (
                            <InputField
                                label="Id"
                                name="id"
                                required
                                readOnly={Boolean(editing)}
                                value={field.value}
                                onChange={({ value }) => field.onChange(value ?? '')}
                                error={Boolean(fieldState.error)}
                                validationText={fieldState.error?.message}
                                helpText="Letters, digits, underscores or hyphens. Also the id of the export its results are saved through."
                            />
                        )}
                    />
                    <Controller
                        control={control}
                        name="name"
                        render={({ field }) => (
                            <InputField
                                label="Name"
                                name="name"
                                value={field.value}
                                onChange={({ value }) => field.onChange(value ?? '')}
                            />
                        )}
                    />
                </div>
            </fieldset>

            <WorkflowStep control={control} workflow={workflow} />
            <DestinationStep form={form} destination={destination} fields={fields} labels={labels} />
            <RunModeStep control={control} />

            <div className={styles.formActions}>
                <Button primary type="submit" loading={save.isPending}>
                    Save
                </Button>
                <Muted>
                    {editing
                        ? 'A change to the workflow, its arguments or the destination needs a new dry run before live delivery.'
                        : 'The new pipeline starts in dry-run mode.'}
                </Muted>
                {editing && (
                    <Button onClick={() => navigate(`/pipelines/${encodeURIComponent(editing)}`)}>Cancel</Button>
                )}
            </div>
        </form>
    )
}
