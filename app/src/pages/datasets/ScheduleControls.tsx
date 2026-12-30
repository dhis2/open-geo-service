import { Button, ButtonStrip, Modal, ModalActions, ModalContent, ModalTitle, NoticeBox } from '@dhis2/ui'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, ApiError } from '../../api/client'
import type { Schedule } from './dataset'
import styles from './Schedules.module.css'

/**
 * Pause or resume a sync schedule, and delete it after a confirmation, through the
 * /schedules/sync/{id} routes. `name` is the dataset's, for the confirmation.
 */
export function ScheduleControls({
    schedule,
    name,
    deleteLabel = 'Delete schedule',
    onDeleted,
}: {
    schedule: Schedule
    name: string
    deleteLabel?: string
    onDeleted?: () => void
}) {
    const queryClient = useQueryClient()
    const [confirming, setConfirming] = useState(false)
    const path = { dataset_id: schedule.dataset_id }
    const change = useMutation({
        mutationFn: async (action: 'pause' | 'resume' | 'delete') => {
            const { response, error } =
                action === 'delete'
                    ? await api.DELETE('/schedules/sync/{dataset_id}', { params: { path } })
                    : action === 'pause'
                      ? await api.POST('/schedules/sync/{dataset_id}/pause', { params: { path } })
                      : await api.POST('/schedules/sync/{dataset_id}/resume', { params: { path } })
            if (!response.ok) {
                throw new ApiError(response.status, error)
            }
        },
        onSuccess: (_, action) => action === 'delete' && onDeleted?.(),
        onSettled: () => {
            setConfirming(false)
            // A refused change can still have been saved (409, saved but not applied).
            void queryClient.invalidateQueries({ queryKey: ['schedules'] })
        },
    })
    return (
        <>
            <div className={styles.actions}>
                {schedule.enabled ? (
                    <Button small disabled={change.isPending} onClick={() => change.mutate('pause')}>
                        Pause
                    </Button>
                ) : (
                    <Button small disabled={change.isPending} onClick={() => change.mutate('resume')}>
                        Resume
                    </Button>
                )}
                <Button small destructive secondary disabled={change.isPending} onClick={() => setConfirming(true)}>
                    {deleteLabel}
                </Button>
            </div>
            {change.isError && (
                <NoticeBox error title="The schedule could not be changed">
                    {change.error.message}
                </NoticeBox>
            )}
            {confirming && (
                <Modal small onClose={() => setConfirming(false)}>
                    <ModalTitle>Delete this schedule?</ModalTitle>
                    <ModalContent>
                        <strong>{name}</strong> will no longer be checked for updates. Existing data and sync jobs
                        remain available, and you can still sync it manually.
                    </ModalContent>
                    <ModalActions>
                        <ButtonStrip end>
                            <Button onClick={() => setConfirming(false)}>Cancel</Button>
                            <Button destructive disabled={change.isPending} onClick={() => change.mutate('delete')}>
                                Delete schedule
                            </Button>
                        </ButtonStrip>
                    </ModalActions>
                </Modal>
            )}
        </>
    )
}

/** A schedule's state as the Schedules page words it. */
export function scheduleState(schedule: Schedule): { label: string; positive: boolean; note?: string } {
    if (!schedule.enabled) {
        return { label: 'Paused', positive: false }
    }
    if (schedule.registered) {
        return { label: 'Scheduled', positive: true }
    }
    if (schedule.next_check) {
        return { label: 'Scheduled in another process', positive: true }
    }
    if (schedule.last_outcome === 'error') {
        return { label: 'Cannot run', positive: false, note: schedule.last_message ?? undefined }
    }
    return { label: 'Not running', positive: false }
}
