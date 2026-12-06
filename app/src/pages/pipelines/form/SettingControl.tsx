import { CheckboxField, InputField, SingleSelectField, SingleSelectOption, TextAreaField } from '@dhis2/ui'
import { type SettingField } from '../api'
import { LookupInput } from '../LookupInput'
import styles from '../PipelineForm.module.css'
import { optionalNote, UNSET } from './fields'

export type Context = () => { settings: Record<string, unknown>; row?: Record<string, unknown> | null }

/** One setting, by the widget its plugin asks for. Used for a top-level setting and for a column of a row. */
export function SettingControl({
    setting,
    id,
    value,
    onChange,
    error,
    plugin,
    knownLabel,
    context,
}: {
    setting: SettingField
    id: string
    value: string | boolean | undefined
    onChange: (value: string | boolean) => void
    error?: string
    plugin: string
    knownLabel?: string
    context: Context
}) {
    const label = `${setting.title}${optionalNote(setting.required)}`
    const help = setting.description || undefined
    const text = typeof value === 'string' ? value : ''
    const errors = { error: Boolean(error), validationText: error }
    if (setting.widget === 'select') {
        return (
            <SingleSelectField
                label={label}
                helpText={help}
                required={setting.required}
                selected={(setting.options ?? []).some((o) => String(o.value) === text) ? text : UNSET}
                onChange={({ selected }) => onChange(selected === UNSET ? '' : selected)}
                {...errors}
            >
                {[
                    { value: UNSET, label: setting.required ? '(select)' : '(not set)' },
                    ...(setting.options ?? []).map((o) => ({ value: String(o.value), label: o.label })),
                ].map((option) => (
                    <SingleSelectOption key={option.value} value={option.value} label={option.label} />
                ))}
            </SingleSelectField>
        )
    }
    if (setting.widget === 'checkbox') {
        return (
            <CheckboxField
                label={setting.title}
                helpText={help}
                name={id}
                checked={value === true}
                onChange={({ checked }) => onChange(checked)}
            />
        )
    }
    if (setting.widget === 'json' || setting.widget === 'textarea') {
        return (
            <TextAreaField
                className={styles.wide}
                label={label}
                helpText={help}
                name={id}
                rows={3}
                placeholder="JSON"
                value={text}
                onChange={({ value: next }) => onChange(next ?? '')}
                {...errors}
            />
        )
    }
    if (setting.widget === 'lookup' && setting.lookup) {
        return (
            <LookupInput
                id={id}
                label={label}
                help={help}
                required={setting.required}
                plugin={plugin}
                lookup={setting.lookup}
                value={text}
                knownLabel={knownLabel}
                onChange={onChange}
                context={context}
                error={error}
            />
        )
    }
    return (
        <InputField
            label={label}
            helpText={help}
            name={id}
            required={setting.required}
            type={setting.kind === 'integer' || setting.kind === 'number' ? 'number' : 'text'}
            step={setting.kind === 'number' ? 'any' : undefined}
            value={text}
            onChange={({ value: next }) => onChange(next ?? '')}
            {...errors}
        />
    )
}
