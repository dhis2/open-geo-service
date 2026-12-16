import { Button, InputField, NoticeBox } from '@dhis2/ui'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Controller, useForm } from 'react-hook-form'
import { Link } from 'react-router-dom'
import { api, ApiError } from '../../api/client'
import { isRunning, jobIdFrom, useJob } from '../../api/jobs'
import { JobProgress } from '../../components/JobProgress'
import { datasetPath } from '../datasets/dataset'
import { type ParameterField } from '../pipelines/api'
import { toArguments, type Values } from '../pipelines/formValues'
import styles from './Workflows.module.css'

/** The shape the server takes for a dataset id: it appears in URLs. */
const DATASET_ID = /^[a-z][a-z0-9_-]{0,127}$/

type Table = { dataset_id: string; name: string }

/**
 * Saves a run's values to a table dataset once, with `POST /tables`, as a job. The workflow runs
 * again with the run's inputs: the values shown live only in the browser. A later save to the
 * same table replaces what it covers, and the server refuses a table another writer keeps.
 */
export function SaveToTable({
    workflow,
    run,
}: {
    workflow: { id: string; fields: ParameterField[] }
    run: { args: Values['args']; start: string; end: string }
}) {
    const queryClient = useQueryClient()
    const [saved, setSaved] = useState<{ jobId: string; datasetId: string } | null>(null)
    const job = useJob(saved?.jobId ?? null)
    const { control, handleSubmit } = useForm<Table>({ defaultValues: { dataset_id: '', name: '' } })
    const save = useMutation({
        mutationFn: async (table: Table) => {
            const interval = workflow.fields.find((f) => f.kind === 'interval')
            const fields = workflow.fields.filter((f) => f !== interval)
            const { response, error } = await api.POST('/tables', {
                headers: { Prefer: 'respond-async' },
                body: {
                    dataset_id: table.dataset_id,
                    name: table.name.trim() || null,
                    workflow: { id: workflow.id, arguments: toArguments(run.args, fields) },
                    start: run.start || null,
                    end: run.end || null,
                },
            })
            if (response.status !== 202) {
                throw new ApiError(response.status, error)
            }
            return { jobId: jobIdFrom(response), datasetId: table.dataset_id }
        },
        onMutate: () => setSaved(null),
        onSuccess: setSaved,
    })
    const running = save.isPending || (saved !== null && isRunning(job))
    return (
        <form className={styles.save} onSubmit={handleSubmit((table) => save.mutate(table))} noValidate>
            <p className={styles.note}>
                Runs the workflow again with these inputs and saves its values to a table dataset, created on the first
                save. Saved again, the values replace those of the same periods, or the whole table for a dataset with
                no time axis.
            </p>
            <div className={styles.runGrid}>
                <Controller
                    control={control}
                    name="dataset_id"
                    rules={{
                        required: 'Required',
                        pattern: {
                            value: DATASET_ID,
                            message: 'Lowercase letters, digits, _ and -, starting with a letter',
                        },
                    }}
                    render={({ field, fieldState }) => (
                        <InputField
                            label="Table id"
                            name="dataset_id"
                            required
                            value={field.value}
                            onChange={({ value }) => field.onChange(value ?? '')}
                            error={Boolean(fieldState.error)}
                            validationText={fieldState.error?.message}
                            placeholder="facility_elevation"
                        />
                    )}
                />
                <Controller
                    control={control}
                    name="name"
                    render={({ field }) => (
                        <InputField
                            label="Name (optional)"
                            name="name"
                            value={field.value}
                            onChange={({ value }) => field.onChange(value ?? '')}
                            placeholder="Elevation per facility"
                        />
                    )}
                />
            </div>
            <Button type="submit" loading={running} disabled={running}>
                Run and save to table
            </Button>
            {save.isError && (
                <NoticeBox error title="The values could not be saved">
                    {save.error.message}
                </NoticeBox>
            )}
            {saved && (
                <div className={styles.saveProgress}>
                    <JobProgress
                        key={saved.jobId}
                        jobId={saved.jobId}
                        onFinished={() => void queryClient.invalidateQueries({ queryKey: ['datasets'] })}
                    />
                    {job.data?.status === 'successful' && (
                        <p>
                            <Link to={datasetPath(saved.datasetId)}>View the table</Link>
                        </p>
                    )}
                </div>
            )}
        </form>
    )
}
