import { Button, CheckboxField, NoticeBox } from '@dhis2/ui'
import { useMutation } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { api, ApiError } from '../../api/client'
import type { Held } from './IngestForm'
import { useJobControl } from './job'
import styles from './AddDataset.module.css'

/**
 * Fetches a feature collection from its template's provider with `POST /features/{id}/refresh`, as
 * a job the page follows. With `held`, the collection exists already: fetching replaces it.
 */
export function FetchForm({ sourceId, held }: { sourceId: string; held?: Held }) {
    const [publish, setPublish] = useState(!held)
    const { busy, follow } = useJobControl(sourceId)
    const refresh = useMutation({
        mutationFn: async () => {
            const { response, error } = await api.POST('/features/{collection_id}/refresh', {
                params: { path: { collection_id: sourceId }, query: { publish: held?.published || publish } },
                headers: { Prefer: 'respond-async' },
            })
            if (response.status !== 202) {
                throw new ApiError(response.status, error)
            }
        },
        onSuccess: follow,
    })
    const submit = (event: FormEvent) => {
        event.preventDefault()
        refresh.mutate()
    }

    return (
        <form onSubmit={submit}>
            {!held?.published && (
                <div className={styles.checks}>
                    <CheckboxField
                        label="Publish after fetching"
                        checked={publish}
                        onChange={({ checked }) => setPublish(checked)}
                    />
                </div>
            )}
            <div className={styles.formActions}>
                <Button primary type="submit" disabled={refresh.isPending || busy}>
                    {held ? 'Refresh' : 'Add dataset'}
                </Button>
                <span className={styles.note}>
                    {held
                        ? 'Replaces the collection with what the provider returns now.'
                        : "The provider decides what it fetches, for example the instance's extent."}
                </span>
            </div>
            {refresh.isError && (
                <NoticeBox error title="The collection could not be fetched">
                    {refresh.error.message}
                </NoticeBox>
            )}
        </form>
    )
}
