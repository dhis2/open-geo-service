import { InputField, SingleSelectField, SingleSelectOption, TextAreaField } from '@dhis2/ui'
import { Controller, type Control } from 'react-hook-form'
import { useDatasets, useFeatureCollections } from '../../../api/queries'
import { type ParameterField } from '../api'
import { type Values } from '../formValues'
import styles from '../PipelineForm.module.css'
import { optionalNote, UNSET } from './fields'
import { type Workflow } from './submit'

type Option = { value: string; label: string }

/** What a `dataset` and a `features` parameter can be bound to. */
type Inputs = { datasets: (itemType: string | null) => Option[]; collections: Option[] }

/** Step 2: a field per parameter of the chosen workflow. */
export function WorkflowStep({ control, workflow }: { control: Control<Values>; workflow: Workflow | undefined }) {
    const datasets = useDatasets().data?.items ?? []
    const collections = useFeatureCollections().data?.items ?? []
    const inputs: Inputs = {
        // A pipeline reads published datasets only.
        datasets: (itemType) =>
            datasets
                .filter((d) => d.publication.status === 'published' && d.itemType === itemType)
                .map((d) => ({
                    value: d.dataset_id,
                    label: `${d.dataset_name || d.dataset_id} (${d.period_type ?? ''}, ${d.extent.temporal?.start ?? ''} to ${d.extent.temporal?.end ?? ''})`,
                })),
        collections: collections.map((c) => ({
            value: c.id,
            label: `${c.name || c.id} (${c.feature_count} features, ${(c.geometry_types ?? []).join(', ')})`,
        })),
    }
    return (
        <fieldset className={styles.step}>
            <legend>
                <span>2</span> Bind the workflow&apos;s inputs
            </legend>
            <p className={styles.note}>{workflow?.summary}</p>
            <div className={styles.grid}>
                {(workflow?.fields ?? []).map((parameter) => (
                    <ParameterInput
                        key={`${workflow?.id}.${parameter.name}`}
                        control={control}
                        parameter={parameter}
                        inputs={inputs}
                    />
                ))}
            </div>
        </fieldset>
    )
}

function ParameterInput({
    control,
    parameter,
    inputs,
}: {
    control: Control<Values>
    parameter: ParameterField
    inputs: Inputs
}) {
    const label = `${parameter.name}${parameter.kind === 'interval' ? '' : optionalNote(parameter.required)}`
    const help = parameter.kind === 'interval' ? undefined : parameter.description || undefined
    const wide = ['dataset', 'features', 'json'].includes(parameter.kind) ? styles.wide : undefined
    return (
        <Controller
            control={control}
            name={`args.${parameter.name}`}
            render={({ field, fieldState }) => {
                const value = field.value ?? ''
                const error = { error: Boolean(fieldState.error), validationText: fieldState.error?.message }
                if (parameter.kind === 'interval') {
                    return (
                        <InputField
                            label={label}
                            name={parameter.name}
                            value={value}
                            placeholder="Supplied by each run"
                            onChange={({ value: next }) => field.onChange(next ?? '')}
                            helpText="Leave empty: each run gives its own interval. Bind it as JSON only when the workflow has another interval for runs."
                        />
                    )
                }
                if (parameter.kind === 'dataset' || parameter.kind === 'features' || parameter.kind === 'enum') {
                    const options =
                        parameter.kind === 'dataset'
                            ? inputs.datasets(parameter.item_type)
                            : parameter.kind === 'features'
                              ? inputs.collections
                              : (parameter.enum ?? []).map((option) => ({
                                    value: String(option),
                                    label: String(option),
                                }))
                    const empty =
                        parameter.kind === 'enum'
                            ? `default${parameter.default !== null && parameter.default !== undefined ? ` (${String(parameter.default)})` : ''}`
                            : '(not bound)'
                    return (
                        <SingleSelectField
                            className={wide}
                            label={label}
                            helpText={help}
                            required={parameter.required}
                            selected={
                                options.some((o) => o.value === value) ? value : parameter.required ? undefined : UNSET
                            }
                            onChange={({ selected }) => field.onChange(selected === UNSET ? '' : selected)}
                            {...error}
                        >
                            {[...(parameter.required ? [] : [{ value: UNSET, label: empty }]), ...options].map(
                                (option) => (
                                    <SingleSelectOption key={option.value} value={option.value} label={option.label} />
                                ),
                            )}
                        </SingleSelectField>
                    )
                }
                if (parameter.kind === 'json') {
                    return (
                        <TextAreaField
                            className={wide}
                            label={label}
                            helpText={help}
                            name={parameter.name}
                            rows={3}
                            placeholder="JSON"
                            value={value}
                            onChange={({ value: next }) => field.onChange(next ?? '')}
                            {...error}
                        />
                    )
                }
                return (
                    <InputField
                        label={label}
                        helpText={help}
                        name={parameter.name}
                        required={parameter.required}
                        placeholder={
                            parameter.default !== null && parameter.default !== undefined
                                ? String(parameter.default)
                                : undefined
                        }
                        value={value}
                        onChange={({ value: next }) => field.onChange(next ?? '')}
                        {...error}
                    />
                )
            }}
        />
    )
}
