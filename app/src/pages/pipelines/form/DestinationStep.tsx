import { Button } from '@dhis2/ui'
import { Controller, useWatch, type Control, type UseFormReturn } from 'react-hook-form'
import { type SettingField } from '../api'
import { rowSoFar, settingsSoFar, type Row, type Values } from '../formValues'
import styles from '../PipelineForm.module.css'
import { SettingControl, type Context } from './SettingControl'
import { type Destination } from './submit'

/** Step 3: the chosen destination's settings, section by section. */
export function DestinationStep({
    form,
    destination,
    fields,
    labels,
}: {
    form: UseFormReturn<Values>
    destination: Destination | undefined
    fields: SettingField[]
    labels: Record<string, Record<string, string>>
}) {
    const allRows = useWatch({ control: form.control, name: 'rows' })
    return (
        <fieldset className={styles.step}>
            <legend>
                <span>3</span> Configure {destination?.form.title}
            </legend>
            {destination?.form.description && <p className={styles.note}>{destination.form.description}</p>}
            {destination?.form.sections.map((section, index) => (
                <section key={`${destination.id}.${index}`} className={styles.settingsSection}>
                    {section.title && <h3>{section.title}</h3>}
                    {section.description && <p className={styles.note}>{section.description}</p>}
                    <div className={styles.grid}>
                        {section.fields.map((setting) =>
                            setting.kind === 'rows' ? (
                                <RowsInput
                                    key={setting.name}
                                    setting={setting}
                                    plugin={destination.id}
                                    labels={labels}
                                    context={(row) => ({
                                        settings: settingsSoFar(
                                            form.getValues('settings'),
                                            form.getValues('rows'),
                                            fields,
                                        ),
                                        row: rowSoFar(row),
                                    })}
                                    rows={allRows[setting.name] ?? []}
                                    setRows={(rows) => form.setValue(`rows.${setting.name}`, rows)}
                                />
                            ) : (
                                <SettingInput
                                    key={setting.name}
                                    control={form.control}
                                    setting={setting}
                                    name={`settings.${setting.name}`}
                                    plugin={destination.id}
                                    knownLabels={labels[setting.name]}
                                    context={() => ({
                                        settings: settingsSoFar(
                                            form.getValues('settings'),
                                            form.getValues('rows'),
                                            fields,
                                        ),
                                    })}
                                />
                            ),
                        )}
                    </div>
                </section>
            ))}
        </fieldset>
    )
}

function SettingInput({
    control,
    setting,
    name,
    plugin,
    knownLabels,
    context,
}: {
    control: Control<Values>
    setting: SettingField
    name: `settings.${string}`
    plugin: string
    knownLabels?: Record<string, string>
    context: Context
}) {
    return (
        <Controller
            control={control}
            name={name}
            render={({ field, fieldState }) => (
                <SettingControl
                    setting={setting}
                    id={name}
                    value={field.value}
                    onChange={field.onChange}
                    error={fieldState.error?.message}
                    plugin={plugin}
                    knownLabel={typeof field.value === 'string' ? knownLabels?.[field.value] : undefined}
                    context={context}
                />
            )}
        />
    )
}

/** A list setting: one line of fields per row, and a button for one more. */
function RowsInput({
    setting,
    rows,
    setRows,
    plugin,
    labels,
    context,
}: {
    setting: SettingField
    rows: Row[]
    setRows: (rows: Row[]) => void
    plugin: string
    labels: Record<string, Record<string, string>>
    context: (row: Row) => ReturnType<Context>
}) {
    const update = (index: number, column: string, value: string | boolean) =>
        setRows(rows.map((row, i) => (i === index ? { ...row, [column]: value } : row)))
    return (
        <div className={`${styles.wide} ${styles.rows}`}>
            <strong>{setting.title}</strong>
            {rows.map((row, index) => (
                <div key={index} className={styles.row} aria-label={`${setting.title} row ${index + 1}`}>
                    {(setting.columns ?? []).map((column) => {
                        const value = row[column.name]
                        return (
                            <SettingControl
                                key={column.name}
                                setting={column}
                                id={`${setting.name}.${index}.${column.name}`}
                                value={value}
                                onChange={(next) => update(index, column.name, next)}
                                plugin={plugin}
                                knownLabel={
                                    typeof value === 'string'
                                        ? labels[`${setting.name}.${column.name}`]?.[value]
                                        : undefined
                                }
                                context={() => context(row)}
                            />
                        )
                    })}
                </div>
            ))}
            <div>
                <Button small onClick={() => setRows([...rows, {}])}>
                    Add a row
                </Button>
            </div>
            {setting.description && <p className={styles.note}>{setting.description}</p>}
        </div>
    )
}
