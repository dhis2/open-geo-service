import { Modal, ModalContent, ModalTitle } from '@dhis2/ui'
import { Link } from 'react-router-dom'
import { instanceUrl } from '../../app/config'
import { Code } from '../../components/Page'
import { dateTime } from '../../format'
import type { Dataset, Schedule } from './dataset'
import { ScheduleControls } from './ScheduleControls'
import { ScheduleForm } from './ScheduleForm'
import styles from './Schedules.module.css'

/** Sets up a dataset's sync schedule, or changes, pauses or deletes the stored one. `off` says no scheduler runs it. */
export function ScheduleModal({
    dataset,
    schedule,
    timezone,
    off,
    onClose,
}: {
    dataset: Dataset
    schedule: Schedule | undefined
    timezone: string
    off: boolean
    onClose: () => void
}) {
    return (
        <Modal position="middle" onClose={onClose}>
            <ModalTitle>Sync schedule</ModalTitle>
            <ModalContent className={styles.modal}>
                <p className={styles.status}>
                    {schedule ? (
                        <Checks schedule={schedule} timezone={timezone} />
                    ) : (
                        'Not synced on a schedule. Set one up to check the source for new data automatically.'
                    )}
                </p>
                {off && (
                    <p className={styles.hint}>
                        The scheduler is off on this instance, so no schedule runs until an operator enables it in
                        geoservice.yaml and restarts the geoservice.
                    </p>
                )}
                <ScheduleForm
                    key={schedule ? `${schedule.cron}-${schedule.enabled}-${schedule.max_attempts}` : 'new'}
                    dataset={dataset}
                    stored={schedule}
                    timezone={timezone}
                    onDone={onClose}
                />
                {schedule && (
                    <ScheduleControls
                        schedule={schedule}
                        name={dataset.dataset_name || dataset.dataset_id}
                        onDeleted={onClose}
                    />
                )}
                <p className={styles.allSchedules}>
                    <Link to="/schedules">All schedules</Link>
                </p>
            </ModalContent>
        </Modal>
    )
}

/** When the schedule checks, and how the last check went. */
function Checks({ schedule, timezone }: { schedule: Schedule; timezone: string }) {
    const cron = (
        <>
            <Code>{schedule.cron}</Code> ({timezone})
        </>
    )
    if (!schedule.enabled) {
        return <>Checks on {cron} are paused.</>
    }
    return (
        <>
            Checked on {cron}
            {schedule.next_check && `, next ${dateTime(schedule.next_check)}`}.
            {schedule.last_check && (
                <>
                    {' '}
                    Last check {dateTime(schedule.last_check)}: {schedule.last_outcome}
                    {schedule.last_job_id && (
                        <>
                            , <a href={instanceUrl(`/ingestions/jobs/${schedule.last_job_id}`)}>view job</a>
                        </>
                    )}
                    .
                </>
            )}
        </>
    )
}
