import { zodResolver } from '@hookform/resolvers/zod'
import { Button, CheckboxField, InputField, NoticeBox } from '@dhis2/ui'
import { useMutation } from '@tanstack/react-query'
import { Controller, useForm } from 'react-hook-form'
import { z } from 'zod'
import { api, ApiError } from '../../api/client'
import { useExtent } from '../../api/queries'
import { Code } from '../../components/Page'
import type { DataSource, IngestForm as Defaults } from './dataSource'
import { useJobControl } from './job'
import styles from './AddDataset.module.css'

type Values = { start: string; end: string; publish: boolean; overwrite: boolean }

/** The dataset a form fetches again. A published one stays published; an unpublished one can be published with it. */
export type Held = { published: boolean; start?: string | null; end?: string | null }

/**
 * Ingests a raster or table data source for the instance's extent, or says why it cannot be
 * ingested here. With `held`, the dataset exists already.
 */
export function Ingest({ source, held }: { source: DataSource; held?: Held }) {
    const extent = useExtent()
    if (source.ingestion_error) {
        return <p className={styles.note}>This dataset cannot be ingested here: {source.ingestion_error}.</p>
    }
    if (!source.ingestable || !source.ingest) {
        return <p className={styles.note}>This dataset is not fetched from a provider.</p>
    }
    if (extent.isPending) {
        return null
    }
    if (extent.isError) {
        return (
            <p className={styles.note}>
                No extent is configured for this instance. Set <Code>extent:</Code> in <Code>GEOSERVICE_CONFIG</Code>{' '}
                before ingesting data.
            </p>
        )
    }
    return <IngestForm sourceId={source.id} defaults={source.ingest} held={held} />
}

/**
 * Sends `POST /ingestions` as a job the page follows, prefilled from the data source's `ingest`
 * defaults. The server decides whether a start is required; the form only asks for one when it is.
 */
function IngestForm({ sourceId, defaults, held }: { sourceId: string; defaults: Defaults; held?: Held }) {
    const { busy, follow } = useJobControl(sourceId)
    const dated = defaults.direction !== 'static' && defaults.direction !== 'ordinal'
    const table = defaults.direction === 'table'
    const schema = z.object({
        start: defaults.start_required ? z.string().trim().min(1, 'A start period is required') : z.string(),
        end: z.string(),
        publish: z.boolean(),
        overwrite: z.boolean(),
    })
    // The range the dataset holds, so that fetching it again is a click away. Not for a forecast,
    // whose range is past by then: its blank start means from now.
    const forecast = defaults.direction === 'future'
    const range = held?.start && !forecast ? held : defaults
    const { control, handleSubmit } = useForm<Values>({
        resolver: zodResolver(schema),
        defaultValues: {
            start: range.start ?? '',
            end: range.end ?? '',
            publish: !held,
            // Without it the range the dataset holds has nothing to add, so nothing would be fetched.
            // A forecast from now on would lose the periods before it.
            overwrite: Boolean(held) && !table && !forecast,
        },
    })
    const ingest = useMutation({
        mutationFn: async (values: Values) => {
            const { response, error } = await api.POST('/ingestions', {
                headers: { Prefer: 'respond-async' },
                body: {
                    dataset_id: sourceId,
                    start: dated ? values.start.trim() || null : null,
                    end: dated ? values.end.trim() || null : null,
                    publish: held?.published || values.publish,
                    overwrite: values.overwrite,
                },
            })
            if (response.status !== 202) {
                throw new ApiError(response.status, error)
            }
        },
        onSuccess: follow,
    })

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
                                    defaults.direction === 'spanning' && !held
                                        ? 'Prefilled to the end of what the source covers.'
                                        : 'Blank means as far as the source goes.'
                                }
                            />
                        )}
                    />
                </div>
            )}
            {held && table && (
                <p className={styles.hint}>Replaces the rows of the periods it fetches and keeps the rest.</p>
            )}
            <div className={styles.checks}>
                {!held?.published && (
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
                )}
                {held && !table && (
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
                <Button primary={!held} type="submit" disabled={ingest.isPending || busy}>
                    {held ? 'Ingest again' : 'Add dataset'}
                </Button>
                <span className={styles.note}>
                    {held?.published && 'The dataset stays published. '}
                    Data is fetched for this instance&apos;s extent. This may take several minutes.
                </span>
            </div>
            {ingest.isError && (
                <NoticeBox error title="The ingestion could not start">
                    {ingest.error.message}
                </NoticeBox>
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
