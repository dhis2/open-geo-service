import { InputField, SingleSelectField, SingleSelectOption, TextAreaField } from '@dhis2/ui'
import { Controller, type Control } from 'react-hook-form'
import { type FormChoices, type ParameterField } from '../api'
import { type Values } from '../formValues'
import styles from '../PipelineForm.module.css'
import { optionalNote, UNSET } from './fields'
import { type Workflow } from './submit'

/** Step 2: a field per parameter of the chosen workflow. */
export function WorkflowStep({
    control,
    workflow,
    choices,
}: {
    control: Control<Values>
    workflow: Workflow | undefined
    choices: FormChoices
}) {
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
                        choices={choices}
                    />
                ))}
            </div>
        </fieldset>
    )
}

function ParameterInput({
    control,
    parameter,
    choices,
}: {
    control: Control<Values>
    parameter: ParameterField
    choices: FormChoices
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
                            ? choices.datasets
                                  .filter((d) => d.item_type === parameter.item_type)
                                  .map((d) => ({
                                      value: d.id,
                                      label: `${d.name ?? d.id} (${d.cadence ?? ''}, ${d.coverage.start ?? ''} to ${d.coverage.end ?? ''})`,
                                  }))
                            : parameter.kind === 'features'
                              ? choices.collections.map((c) => ({
                                    value: c.id,
                                    label: `${c.name ?? c.id} (${c.feature_count ?? 0} features, ${(c.geometry_types ?? []).join(', ')})`,
                                }))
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
