import {
    Button,
    ButtonStrip,
    DataTable,
    DataTableBody,
    DataTableCell,
    DataTableColumnHeader,
    DataTableHead,
    DataTableRow,
    InputField,
    NoticeBox,
} from '@dhis2/ui'
import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { Controller, useForm, type Control } from 'react-hook-form'
import { useNavigate } from 'react-router-dom'
import { useAccount } from '../../api/queries'
import { instanceUrl } from '../../app/config'
import { useMayOperate } from '../../components/Actions'
import { LinkButtons, Section } from '../../components/Page'
import { type ParameterField } from '../pipelines/api'
import { ParameterInput, useInputs } from '../pipelines/form/WorkflowStep'
import { toArguments, type Values } from '../pipelines/formValues'
import { type Prefill } from '../pipelines/form/submit'
import { keepPath, keepsInTable, parseCsv, runForCsv, runGraph, useFeatureNames } from './run'
import { SaveToTable } from './SaveToTable'
import styles from './Workflows.module.css'

/** The rows shown on the page, at first and after Show more; the CSV holds them all. */
const FIRST = 10
const SHOWN = 100

/** A run's values, and its inputs, which a save to a table runs the workflow with again. */
type Run = { csv: string; args: Values['args']; start: string; end: string }

/**
 * Runs a workflow a pipeline can run (GET /pipelines/workflows describes its fields) over a
 * chosen range with `POST /result`, and shows its values per area as a table with the CSV to
 * download. Nothing is stored until asked: `SaveToTable` saves a run's values once. Create pipeline,
 * for an operator, opens the pipeline form with the inputs filled in, with or without a run.
 */
export function RunSection({ workflow }: { workflow: { id: string; fields: ParameterField[] } }) {
    const account = useAccount().data
    if (!account) {
        return null
    }
    // POST /result takes a signed-in user when authentication is on.
    if (account.authentication && !account.signed_in) {
        const next = encodeURIComponent(window.location.pathname + window.location.search)
        return (
            <Section>
                <p>
                    <a href={instanceUrl(`/sign-in?next=${next}`)}>Sign in</a> to run this workflow.
                </p>
            </Section>
        )
    }
    return (
        <Section>
            <RunForm workflow={workflow} />
        </Section>
    )
}

type Form = Pick<Values, 'args'> & { start: string; end: string }

function RunForm({ workflow }: { workflow: { id: string; fields: ParameterField[] } }) {
    const inputs = useInputs()
    const interval = workflow.fields.find((f) => f.kind === 'interval')
    const fields = workflow.fields.filter((f) => f !== interval)
    const [run, setRun] = useState<Run | null>(null)
    const { control, getValues, handleSubmit, setError } = useForm<Form>({
        defaultValues: { args: {}, start: '', end: '' },
    })
    const navigate = useNavigate()
    const keeps = useMayOperate() && keepsInTable(workflow)
    // With the inputs as they stand, complete or not: the pipeline form asks for the rest.
    const createPipeline = () => {
        const prefill: Prefill = { args: getValues('args') }
        void navigate(keepPath(workflow.id), { state: prefill })
    }
    const execute = useMutation({
        mutationFn: async (values: Form) => {
            const args = toArguments(values.args, fields)
            if (interval && values.start) {
                // The end reaches load_collection as midnight, so later steps that day are left out;
                // CLIM-2275 makes the end exclusive, and the form then sends the day after To.
                args[interval.name] = [values.start, values.end]
            }
            const csv = await runForCsv(runGraph(workflow.id, args))
            return { csv, args: values.args, start: values.start, end: values.end }
        },
        onMutate: () => setRun(null),
        onSuccess: setRun,
    })
    const submit = handleSubmit((values) => {
        let missing = false
        for (const field of fields) {
            if (field.required && !values.args[field.name]?.trim()) {
                setError(`args.${field.name}`, { message: 'Required' })
                missing = true
            }
        }
        // An optional interval is left out whole, for a dataset with no time axis; never half.
        const dated = interval?.required || values.start || values.end
        for (const name of interval && dated ? (['start', 'end'] as const) : []) {
            if (!values[name]) {
                setError(name, { message: interval?.required ? 'Required' : 'Give From and To together' })
                missing = true
            }
        }
        if (!missing) {
            execute.mutate(values)
        }
    })
    return (
        <>
            <form onSubmit={submit} noValidate>
                <p className={styles.note}>
                    Computes the values while you wait, and stores nothing. A long range over a fine grid takes a while:
                    start with a few periods. A period is dated by its first day, so a range takes the periods that
                    start in it: for monthly values, start on the first of the month.
                    {interval && !interval.required && ' Leave From and To empty for a dataset with no time axis.'}
                </p>
                <div className={styles.runGrid}>
                    {interval && (
                        <>
                            <DateInput control={control} name="start" label="From" required={interval.required} />
                            <DateInput control={control} name="end" label="To" required={interval.required} />
                        </>
                    )}
                    {fields.map((parameter) => (
                        <ParameterInput key={parameter.name} control={control} parameter={parameter} inputs={inputs} />
                    ))}
                </div>
                <ButtonStrip>
                    <Button primary type="submit" loading={execute.isPending} disabled={execute.isPending}>
                        {execute.isPending ? 'Running' : 'Run'}
                    </Button>
                    {keeps && <Button onClick={createPipeline}>Create pipeline</Button>}
                </ButtonStrip>
                {keeps && (
                    <p className={styles.note}>
                        Run computes the values once and shows them here. A pipeline computes them again each time the
                        dataset is updated; its form opens with the inputs above.
                    </p>
                )}
            </form>
            {execute.isError && (
                <NoticeBox error title="The run failed">
                    {execute.error.message}
                </NoticeBox>
            )}
            {run && <RunValues workflow={workflow} run={run} />}
        </>
    )
}

function DateInput({
    control,
    name,
    label,
    required,
}: {
    control: Control<Form>
    name: 'start' | 'end'
    label: string
    required: boolean
}) {
    return (
        <Controller
            control={control}
            name={name}
            render={({ field, fieldState }) => (
                <InputField
                    type="date"
                    label={required ? label : `${label} (optional)`}
                    name={name}
                    required={required}
                    value={field.value}
                    onChange={({ value }) => field.onChange(value ?? '')}
                    error={Boolean(fieldState.error)}
                    validationText={fieldState.error?.message}
                />
            )}
        />
    )
}

function RunValues({ workflow, run }: { workflow: { id: string; fields: ParameterField[] }; run: Run }) {
    const mayOperate = useMayOperate()
    const { columns, rows } = parseCsv(run.csv)
    const [more, setMore] = useState(false)
    const count = Math.min(rows.length, more ? SHOWN : FIRST)
    // The values carry each feature's id (`feature_id`); its name goes beside it.
    const collection = workflow.fields.find((f) => f.kind === 'features' && run.args[f.name])
    const names = useFeatureNames(collection ? (run.args[collection.name] ?? null) : null)
    const idColumn = columns.indexOf('feature_id')
    const shownColumns: { label: string; cell: (row: string[]) => string }[] = columns.flatMap((label, index) => {
        // An id is text, though it may look like a number: `00123` is not `123`.
        const column = {
            label,
            cell: (row: string[]) => (index === idColumn ? (row[index] ?? '') : shown(row[index] ?? '')),
        }
        if (index !== idColumn || Object.keys(names).length === 0) {
            return [column]
        }
        return [column, { label: 'name', cell: (row: string[]) => names[row[index] ?? ''] ?? '' }]
    })
    const keeps = mayOperate && keepsInTable(workflow)
    const download = `data:text/csv;charset=utf-8,${encodeURIComponent(run.csv)}`
    return (
        <div className={styles.values}>
            <div className={styles.valuesHead}>
                <span className={styles.note}>
                    {rows.length === 0
                        ? 'The run returned no values.'
                        : count < rows.length
                          ? `The first ${count} of ${rows.length} rows; the CSV holds them all.`
                          : `${rows.length} ${rows.length === 1 ? 'row' : 'rows'}.`}
                </span>
                <div className={styles.valuesActions}>
                    <LinkButtons>
                        <a href={download} download={`${workflow.id}.csv`}>
                            Download CSV
                        </a>
                    </LinkButtons>
                    {keeps && rows.length > 0 && <SaveToTable workflow={workflow} run={run} />}
                </div>
            </div>
            {rows.length > 0 && (
                <>
                    <DataTable>
                        <DataTableHead>
                            <DataTableRow>
                                {shownColumns.map((column) => (
                                    <DataTableColumnHeader key={column.label}>{column.label}</DataTableColumnHeader>
                                ))}
                            </DataTableRow>
                        </DataTableHead>
                        <DataTableBody>
                            {rows.slice(0, count).map((row, index) => (
                                <DataTableRow key={index}>
                                    {shownColumns.map((column) => (
                                        <DataTableCell key={column.label}>{column.cell(row)}</DataTableCell>
                                    ))}
                                </DataTableRow>
                            ))}
                        </DataTableBody>
                    </DataTable>
                    {!more && rows.length > FIRST && (
                        <div className={styles.pager}>
                            <Button small onClick={() => setMore(true)}>
                                Show more
                            </Button>
                        </div>
                    )}
                </>
            )}
        </div>
    )
}

/** A number to three decimals, as a person reads it; the CSV keeps every digit. Text as it is. */
function shown(cell: string): string {
    const value = Number(cell)
    return cell.trim() !== '' && Number.isFinite(value)
        ? value.toLocaleString(undefined, { maximumFractionDigits: 3 })
        : cell
}
