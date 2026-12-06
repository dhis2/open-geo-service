import { SingleSelectField, SingleSelectOption } from '@dhis2/ui'
import { Controller, type Control } from 'react-hook-form'
import { type Values } from '../formValues'
import styles from '../PipelineForm.module.css'

/** Step 4: whether the pipeline runs after each source update or only by hand. */
export function RunModeStep({ control }: { control: Control<Values> }) {
    return (
        <fieldset className={styles.step}>
            <legend>
                <span>4</span> Decide when it runs
            </legend>
            <p className={styles.note}>
                The pipeline never fetches data. Keeping a source dataset current is its sync schedule; the pipeline
                reacts to its updates.
            </p>
            <div className={styles.grid}>
                <Controller
                    control={control}
                    name="policy"
                    render={({ field }) => (
                        <SingleSelectField
                            label="Run"
                            selected={field.value}
                            onChange={({ selected }) => field.onChange(selected)}
                            helpText="A run after an update covers the updated interval. A scheduled release is not available yet."
                        >
                            <SingleSelectOption value="on_update" label="After each source dataset update" />
                            <SingleSelectOption value="manual" label="Only when run by hand" />
                        </SingleSelectField>
                    )}
                />
            </div>
        </fieldset>
    )
}
