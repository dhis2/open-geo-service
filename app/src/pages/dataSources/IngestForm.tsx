import { zodResolver } from '@hookform/resolvers/zod'
import { Button, CheckboxField, InputField, NoticeBox } from '@dhis2/ui'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Controller, useForm } from 'react-hook-form'
import { Link } from 'react-router-dom'
import { z } from 'zod'
import { api, ApiError } from '../../api/client'
import { datasetPath } from '../datasets/dataset'
import { isRunning, jobIdFrom, useJob } from '../../api/jobs'
import { JobProgress } from '../../components/JobProgress'
import type { IngestForm as Defaults } from './dataSource'
import styles from './DataSourcePage.module.css'

type Values = { start: string; end: string; publish: boolean; overwrite: boolean }

/**
 * Ingests a raster or table data source for the instance's extent with `POST /ingestions`, as
 * a job, prefilled from the data source's `ingest` defaults. The server decides whether a start
 * is required; the form only asks for one when it is.
 */
export function IngestForm({ sourceId, defaults }: { sourceId: string; defaults: Defaults }) {
    const queryClient = useQueryClient()
    const [jobId, setJobId] = useState<string | null>(null)
    // The same query JobProgress follows, so it is asked for once.
    const job = useJob(jobId)
    const dated = defaults.direction !== 'static' && defaults.direction !== 'ordinal'
    const table = defaults.direction === 'table'
    const schema = z.object({
        start: defaults.start_required ? z.string().trim().min(1, 'A start period is required') : z.string(),
        end: z.string(),
        publish: z.boolean(),
        overwrite: z.boolean(),
    })
    const { control, handleSubmit } = useForm<Values>({
        resolver: zodResolver(schema),
        defaultValues: { start: defaults.start, end: defaults.end, publish: true, overwrite: false },
    })
    const ingest = useMutation({
        mutationFn: async (values: Values) => {
            const { response, error } = await api.POST('/ingestions', {
                headers: { Prefer: 'respond-async' },
                body: {
                    dataset_id: sourceId,
                    start: dated ? values.start.trim() || null : null,
                    end: dated ? values.end.trim() || null : null,
                    publish: values.publish,
                    overwrite: table ? false : values.overwrite,
                },
            })
            if (response.status !== 202) {
                throw new ApiError(response.status, error)
            }
            return jobIdFrom(response)
        },
        onSuccess: setJobId,
    })
    const running = ingest.isPending || (jobId !== null && isRunning(job))

    return (
        <form onSubmit={handleSubmit((values) => ingest.mutate(values))} noValidate>
            {defaults.direction === 'static' ? (
                <p className={styles.hint}>
                    No dates to choose: this dataset has no time axis, so it is ingested whole.
                </p>
            ) : defaults.direction === 'ordinal' ? (
                <p className={styles.hint}>
                    No dates to choose: this ingests the reference period the template declares.
                </p>
            ) : (
                <div className={styles.formGrid}>
                    <Controller
                        name="start"
                        control={control}
                        render={({ field, fieldState }) => (
                            <InputField
                                label={defaults.start_required ? 'Start' : 'Start (optional)'}
                                name="start"
                                value={field.value}
                                onChange={({ value }) => field.onChange(value ?? '')}
                                onBlur={() => field.onBlur()}
                                placeholder={defaults.format_hint || undefined}
                                required={defaults.start_required}
                                error={Boolean(fieldState.error)}
                                validationText={fieldState.error?.message}
                                helpText={startHint(defaults)}
                            />
                        )}
                    />
                    <Controller
                        name="end"
                        control={control}
                        render={({ field }) => (
                            <InputField
                                label="End (optional)"
                                name="end"
                                value={field.value}
                                onChange={({ value }) => field.onChange(value ?? '')}
                                onBlur={() => field.onBlur()}
                                placeholder={defaults.format_hint || undefined}
                                helpText={
                                    defaults.direction === 'spanning'
                                        ? 'Prefilled to the end of what the source covers.'
                                        : 'Blank means as far as the source goes.'
                                }
                            />
                        )}
                    />
                </div>
            )}
            <div className={styles.checks}>
                <Controller
                    name="publish"
                    control={control}
                    render={({ field }) => (
                        <CheckboxField
                            label="Publish after ingestion"
                            checked={field.value}
                            onChange={({ checked }) => field.onChange(checked)}
                        />
                    )}
                />
                {!table && (
                    <Controller
                        name="overwrite"
                        control={control}
                        render={({ field }) => (
                            <CheckboxField
                                label="Overwrite if already ingested"
                                checked={field.value}
                                onChange={({ checked }) => field.onChange(checked)}
                            />
                        )}
                    />
                )}
            </div>
            <div className={styles.formActions}>
                <Button primary type="submit" disabled={running}>
                    Ingest
                </Button>
                <span className={styles.note}>
                    Data is fetched for this instance&apos;s extent. This may take several minutes.
                </span>
            </div>
            {ingest.isError && (
                <NoticeBox error title="The ingestion could not start">
                    {ingest.error.message}
                </NoticeBox>
            )}
            {jobId && (
                <div className={styles.progress}>
                    <JobProgress
                        key={jobId}
                        jobId={jobId}
                        onFinished={() => {
                            void queryClient.invalidateQueries({ queryKey: ['datasets'] })
                            void queryClient.invalidateQueries({ queryKey: ['data-source', sourceId] })
                            void queryClient.invalidateQueries({ queryKey: ['data-sources'] })
                        }}
                    />
                    {job.data?.status === 'successful' && (
                        <p>
                            <Link to={datasetPath(sourceId)}>View the dataset</Link>
                        </p>
                    )}
                </div>
            )}
        </form>
    )
}

function startHint(defaults: Defaults): string | undefined {
    if (defaults.direction === 'future') {
        return 'Leave blank to ingest the full forecast window from now.'
    }
    if (defaults.direction === 'table') {
        return 'Leave blank to start from the first period the source has.'
    }
    return defaults.format_hint ? `Format ${defaults.format_hint}.` : undefined
}
