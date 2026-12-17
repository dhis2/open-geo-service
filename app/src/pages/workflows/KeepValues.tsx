import { Button, InputField, NoticeBox } from '@dhis2/ui'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Controller, useForm } from 'react-hook-form'
import { Link, useNavigate } from 'react-router-dom'
import { api, ApiError } from '../../api/client'
import { isRunning, jobIdFrom, useJob } from '../../api/jobs'
import { JobProgress } from '../../components/JobProgress'
import { datasetPath } from '../datasets/dataset'
import { type ParameterField } from '../pipelines/api'
import { type Prefill } from '../pipelines/form/submit'
import { toArguments, type Values } from '../pipelines/formValues'
import { keepPath } from './run'
import styles from './Workflows.module.css'

/** The shape the server takes for a dataset id: it appears in URLs. */
const DATASET_ID = /^[a-z][a-z0-9_-]{0,127}$/

type Table = { dataset_id: string; name: string }

type Workflow = { id: string; fields: ParameterField[] }

type Run = { args: Values['args']; start: string; end: string }

/**
 * The two ways to keep a run's values, side by side: saved once to a table dataset
 * (`POST /tables`), or kept up to date by a pipeline, whose form opens with the run's inputs.
 */
export function KeepValues({ workflow, run }: { workflow: Workflow; run: Run }) {
    const navigate = useNavigate()
    const prefill: Prefill = { args: run.args }
    return (
        <section className={styles.keep} aria-labelledby="keep-values">
            <h3 id="keep-values" className={styles.subhead}>
                Keep these values
            </h3>
            <div className={styles.keepWays}>
                <SaveToTable workflow={workflow} run={run} />
                <div>
                    <h4 className={styles.wayHead}>Keep it up to date</h4>
                    <p className={styles.note}>
                        A pipeline computes the values of each new period as the source is updated, and writes them to a
                        table or sends them on, such as to DHIS2.
                    </p>
                    <Button onClick={() => navigate(keepPath(workflow.id), { state: prefill })}>
                        Keep it up to date
                    </Button>
                </div>
            </div>
        </section>
    )
}

/**
 * Saves a run's values to a table dataset once, with `POST /tables`, as a job. The workflow runs
 * again with the run's inputs: the values shown live only in the browser. A later save to the
 * same table replaces what it covers, and the server refuses a table another writer keeps.
 */
function SaveToTable({ workflow, run }: { workflow: Workflow; run: Run }) {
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
        <form onSubmit={handleSubmit((table) => save.mutate(table))} noValidate>
            <h4 className={styles.wayHead}>Save once to a table</h4>
            <p className={styles.note}>
                Runs the workflow again with these inputs and saves its values to a table dataset, created on the first
                save. {replaces(run)}
            </p>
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
            <div className={styles.wayAction}>
                <Button type="submit" loading={running} disabled={running}>
                    Run and save to table
                </Button>
            </div>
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

/**
 * What a save with the run's dates replaces in a table saved before, as `POST /tables` does. The
 * run form gives From and To together or neither.
 */
function replaces({ start, end }: Run): string {
    return start
        ? `Saved again, its values replace the periods wholly inside ${start} to ${end}; a period the dates cover in part gets its values and keeps only the rows the run lacks.`
        : 'Saved again, it replaces the whole table, as no dates were given.'
}
