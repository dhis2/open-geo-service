import { Button, InputField, Modal, ModalContent, ModalTitle, NoticeBox } from '@dhis2/ui'
import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { api, ApiError } from '../../api/client'
import type { Dataset, Template } from './dataset'
import { useJobControl } from './job'
import styles from './Schedules.module.css'

/** Syncs a dataset now, up to a period or everything the source has. It closes once the job starts, which the page follows. */
export function SyncModal({
    dataset,
    template,
    onClose,
}: {
    dataset: Dataset
    template: Template
    onClose: () => void
}) {
    const id = dataset.dataset_id
    const published = dataset.publication.status === 'published'
    const [end, setEnd] = useState('')
    const { busy, follow } = useJobControl(id)
    const sync = useMutation({
        mutationFn: async () => {
            const { response, error } = await api.POST('/sync/{dataset_id}', {
                params: { path: { dataset_id: id }, header: { prefer: 'respond-async' } },
                body: { end: end.trim() || null, publish: published },
            })
            if (response.status !== 202) {
                throw new ApiError(response.status, error)
            }
        },
        onSuccess: () => {
            void follow()
            onClose()
        },
    })
    return (
        <Modal small position="middle" onClose={onClose}>
            <ModalTitle>Sync now</ModalTitle>
            <ModalContent className={styles.modal}>
                <form
                    onSubmit={(event) => {
                        event.preventDefault()
                        sync.mutate()
                    }}
                >
                    <InputField
                        label="Sync through (optional)"
                        // Not "end": the field's id is its name, and the form that ingests a range again has one.
                        name="sync_end"
                        value={end}
                        onChange={({ value }) => setEnd(value ?? '')}
                        placeholder={template.ingest?.format_hint || undefined}
                        helpText="Leave blank to sync through the latest available period."
                    />
                    <div className={styles.actions}>
                        <Button primary type="submit" disabled={sync.isPending || busy}>
                            Start sync
                        </Button>
                        <span className={styles.note}>
                            {published ? 'The dataset stays published.' : 'The dataset stays unpublished.'}
                        </span>
                    </div>
                    {sync.isError && (
                        <NoticeBox error title="The sync could not start">
                            {sync.error.message}
                        </NoticeBox>
                    )}
                </form>
            </ModalContent>
        </Modal>
    )
}
