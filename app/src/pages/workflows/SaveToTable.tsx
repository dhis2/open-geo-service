import { Button, ButtonStrip, InputField, Modal, ModalContent, ModalTitle, NoticeBox } from '@dhis2/ui'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { Controller, useForm } from 'react-hook-form'
import { Link } from 'react-router-dom'
import { api, ApiError } from '../../api/client'
import { isFinished, isRunning, jobIdFrom, useJob } from '../../api/jobs'
import { JobProgress } from '../../components/JobProgress'
import { datasetPath } from '../datasets/dataset'
import { type ParameterField } from '../pipelines/api'
import { toArguments, type Values } from '../pipelines/formValues'
import styles from './Workflows.module.css'

/** The shape the server takes for a dataset id: it appears in URLs. */
const DATASET_ID = /^[a-z][a-z0-9_-]{0,127}$/

type Table = { dataset_id: string; name: string }

type Workflow = { id: string; fields: ParameterField[] }

type Run = { args: Values['args']; start: string; end: string }

/**
 * A button that opens a window to save a run's values to a table dataset, with `POST /tables`, as a
 * job. The workflow runs again with the run's inputs: the values shown live only in the browser. A
 * later save to the same table replaces what it covers, and the server refuses a table another
 * writer keeps. A save goes on with the window closed; opened again, the window shows it.
 */
export function SaveToTable({ workflow, run }: { workflow: Workflow; run: Run }) {
    const queryClient = useQueryClient()
    const [open, setOpen] = useState(false)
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
    const finished = isFinished(job.data)
    // Here and not in the window, which may be closed when the save ends.
    useEffect(() => {
        if (finished) {
            void queryClient.invalidateQueries({ queryKey: ['datasets'] })
        }
    }, [finished, queryClient])
    const form = (
        <form className={styles.save} onSubmit={handleSubmit((table) => save.mutate(table))} noValidate>
            <p className={styles.note}>
                Stores these results as a table under Datasets. The server computes them again with the same inputs, so
                it takes about as long as the run did.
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
                        helpText={replaces(run)}
                        placeholder="rainfall_by_district"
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
                        placeholder="Rainfall by district"
                    />
                )}
            />
            <ButtonStrip className={styles.saveAction}>
                <Button primary type="submit" loading={running} disabled={running}>
                    {running ? 'Saving' : 'Save'}
                </Button>
                <Button onClick={() => setOpen(false)}>Close</Button>
            </ButtonStrip>
            {save.isError && (
                <NoticeBox error title="The results could not be saved">
                    {save.error.message}
                </NoticeBox>
            )}
            {saved && (
                <div className={styles.saveProgress}>
                    <JobProgress key={saved.jobId} jobId={saved.jobId} />
                    {job.data?.status === 'successful' && (
                        <p>
                            <Link to={datasetPath(saved.datasetId)}>View the table</Link>
                        </p>
                    )}
                </div>
            )}
        </form>
    )
    return (
        <>
            <Button onClick={() => setOpen(true)}>Save results to a table</Button>
            {open && (
                <Modal small position="middle" onClose={() => setOpen(false)}>
                    <ModalTitle>Save results to a table</ModalTitle>
                    <ModalContent className={styles.window}>{form}</ModalContent>
                </Modal>
            )}
        </>
    )
}

/**
 * What a save with the run's dates replaces in a table saved before, as `POST /tables` does. The
 * run form gives From and To together or neither.
 */
function replaces({ start, end }: Run): string {
    return start
        ? `If you saved to this table before, its values for ${start} to ${end} are replaced and other periods are kept.`
        : 'If you saved to this table before, all its values are replaced, as no dates were given.'
}
