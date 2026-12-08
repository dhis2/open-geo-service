import { Button, CheckboxField, NoticeBox } from '@dhis2/ui'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError } from '../../api/client'
import { datasetPath } from '../datasets/dataset'
import { isRunning, jobIdFrom, useJob } from '../../api/jobs'
import { JobProgress } from '../../components/JobProgress'
import styles from './DataSourcePage.module.css'

/** Fetches a feature collection from its template's provider with `POST /features/{id}/refresh`, as a job. */
export function FetchForm({ sourceId, fetched }: { sourceId: string; fetched: boolean }) {
    const queryClient = useQueryClient()
    const [publish, setPublish] = useState(true)
    const [jobId, setJobId] = useState<string | null>(null)
    const job = useJob(jobId)
    const refresh = useMutation({
        mutationFn: async () => {
            const { response, error } = await api.POST('/features/{collection_id}/refresh', {
                params: { path: { collection_id: sourceId }, query: { publish } },
                headers: { Prefer: 'respond-async' },
            })
            if (response.status !== 202) {
                throw new ApiError(response.status, error)
            }
            return jobIdFrom(response)
        },
        onSuccess: setJobId,
    })
    const running = refresh.isPending || (jobId !== null && isRunning(job))
    const submit = (event: FormEvent) => {
        event.preventDefault()
        refresh.mutate()
    }

    return (
        <form onSubmit={submit}>
            <div className={styles.checks}>
                <CheckboxField
                    label="Publish after fetching"
                    checked={publish}
                    onChange={({ checked }) => setPublish(checked)}
                />
            </div>
            <div className={styles.formActions}>
                <Button primary type="submit" disabled={running}>
                    {fetched ? 'Refresh' : 'Fetch'}
                </Button>
                <span className={styles.note}>
                    The provider decides what it fetches, for example the instance&apos;s extent.
                </span>
            </div>
            {refresh.isError && (
                <NoticeBox error title="The collection could not be fetched">
                    {refresh.error.message}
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
                        }}
                    />
                    {job.data?.status === 'successful' && (
                        <p>
                            <Link to={datasetPath(sourceId)}>View the collection</Link>
                        </p>
                    )}
                </div>
            )}
        </form>
    )
}
