import {
    DataTable,
    DataTableBody,
    DataTableCell,
    DataTableColumnHeader,
    DataTableHead,
    DataTableRow,
    NoticeBox,
    Tab,
    TabBar,
    Tag,
} from '@dhis2/ui'
import { Link, useNavigate } from 'react-router-dom'
import { useDatasets, useInfo } from '../../api/queries'
import { instanceUrl } from '../../app/config'
import { Actions, useMayOperate } from '../../components/Actions'
import { Code, Loaded, PageHeader, Section } from '../../components/Page'
import { capitalise, dateTime } from '../../format'
import { datasetPath, useSchedules, type Schedule, type ScheduleList } from './dataset'
import { ScheduleControls, scheduleState } from './ScheduleControls'
import styles from './Schedules.module.css'

/** Everything on the instance's clock, from GET /schedules, named from GET /datasets. */
export function SchedulesPage() {
    const navigate = useNavigate()
    const query = useSchedules()
    return (
        <>
            <TabBar>
                <Tab onClick={() => navigate('/pipelines')}>Pipelines</Tab>
                <Tab selected>Schedules</Tab>
            </TabBar>
            <div className={styles.tabPanel}>
                <Loaded query={query} what="the schedules">
                    {(status) => <Schedules status={status} />}
                </Loaded>
            </div>
        </>
    )
}

function clockLabel(status: ScheduleList): string {
    if (status.running) {
        return 'Scheduler running'
    }
    if (status.clock) {
        return 'Scheduler running in another process'
    }
    return status.enabled ? 'Scheduler not running' : 'Scheduler off'
}

function Schedules({ status }: { status: ScheduleList }) {
    const schedules = status.schedules ?? []
    const datasets = useDatasets()
    const names = new Map((datasets.data?.items ?? []).map((item) => [item.dataset_id, item.dataset_name]))
    const count = schedules.length
    return (
        <>
            <PageHeader
                title="Schedules"
                tags={
                    <>
                        <Tag>{`${count} schedule${count === 1 ? '' : 's'}`}</Tag>
                        <Tag positive={Boolean(status.clock)} neutral={!status.clock}>
                            {clockLabel(status)}
                        </Tag>
                    </>
                }
                lead="Everything on this instance's clock. A sync schedule submits a job at each check time; the job finds and ingests new source data, if any. Set one up or edit it from the dataset's own page."
            />
            <div className={styles.notices}>
                {status.reload_error && (
                    <NoticeBox error title="The last reload failed">
                        {status.reload_error}
                    </NoticeBox>
                )}
                {status.clock && !status.clock.here ? (
                    <NoticeBox title="The clock runs elsewhere">
                        The clock runs in another geoservice process on this data directory (last reported{' '}
                        {dateTime(status.clock.beat_at)}). Checks below are the ones it ran.
                    </NoticeBox>
                ) : (
                    !status.enabled && (
                        <NoticeBox title="Automatic checks are off">
                            To turn them on, set <Code>enabled: true</Code> under <Code>scheduler:</Code> in{' '}
                            <Code>geoservice.yaml</Code>, then restart the geoservice. Schedules can still be saved in
                            the meantime.
                        </NoticeBox>
                    )
                )}
            </div>
            {count === 0 ? (
                <Section title="No schedules yet">
                    <p className={styles.note}>Open a dataset and schedule automatic checks from its Sync panel.</p>
                    <Link to="/datasets">Datasets</Link>
                </Section>
            ) : (
                <>
                    {/* Says why the actions are missing; the table drops them for a visitor. */}
                    <Actions action="pause, resume or delete schedules">{null}</Actions>
                    <Table schedules={schedules} names={names} loaded={datasets.isSuccess} />
                </>
            )}
            <p className={styles.note}>
                Last checks are kept in the data directory, so they survive a restart and show on every geoservice
                process that shares it. Times use {status.timezone}.
            </p>
        </>
    )
}

function Table({ schedules, names, loaded }: { schedules: Schedule[]; names: Map<string, string>; loaded: boolean }) {
    const mayOperate = useMayOperate()
    const readOnly = useInfo().data?.read_only ?? false
    return (
        <DataTable>
            <DataTableHead>
                <DataTableRow>
                    <DataTableColumnHeader>Schedule</DataTableColumnHeader>
                    <DataTableColumnHeader>Target</DataTableColumnHeader>
                    <DataTableColumnHeader>Runs</DataTableColumnHeader>
                    <DataTableColumnHeader>Status</DataTableColumnHeader>
                    <DataTableColumnHeader>Next check</DataTableColumnHeader>
                    <DataTableColumnHeader>Last check</DataTableColumnHeader>
                    {!readOnly && <DataTableColumnHeader>Actions</DataTableColumnHeader>}
                </DataTableRow>
            </DataTableHead>
            <DataTableBody>
                {schedules.map((schedule) => {
                    const name = names.get(schedule.dataset_id)
                    // Until the datasets are listed, every target is taken to exist.
                    const exists = !loaded || names.has(schedule.dataset_id)
                    const state = scheduleState(schedule)
                    return (
                        <DataTableRow key={schedule.schedule_id}>
                            <DataTableCell>{capitalise(schedule.kind ?? 'sync')}</DataTableCell>
                            <DataTableCell>
                                {exists ? (
                                    <>
                                        <Link to={datasetPath(schedule.dataset_id)}>{name || schedule.dataset_id}</Link>
                                        {name && (
                                            <div>
                                                <small className={styles.mono}>{schedule.dataset_id}</small>
                                            </div>
                                        )}
                                    </>
                                ) : (
                                    <>
                                        <span className={styles.mono}>{schedule.dataset_id}</span>
                                        <div>
                                            <small>This dataset is no longer on the instance.</small>
                                        </div>
                                    </>
                                )}
                            </DataTableCell>
                            <DataTableCell>
                                {schedule.description ?? (
                                    <>
                                        <Code>{schedule.cron}</Code> ({schedule.timezone})
                                    </>
                                )}
                                <div>
                                    <small>
                                        {schedule.publish ? 'Publish after sync' : 'Do not publish after sync'}; up to{' '}
                                        {schedule.max_attempts} attempt{schedule.max_attempts === 1 ? '' : 's'}
                                    </small>
                                </div>
                            </DataTableCell>
                            <DataTableCell>
                                <Tag positive={state.positive} neutral={!state.positive}>
                                    {state.label}
                                </Tag>
                                {state.note && (
                                    <div>
                                        <small>{state.note}</small>
                                    </div>
                                )}
                            </DataTableCell>
                            <DataTableCell>{dateTime(schedule.next_check) ?? ''}</DataTableCell>
                            <DataTableCell>
                                {schedule.last_check ? (
                                    <>
                                        {dateTime(schedule.last_check)}
                                        <div>
                                            <small>
                                                {schedule.last_outcome}
                                                {schedule.last_job_id && (
                                                    <>
                                                        ,{' '}
                                                        <a
                                                            href={instanceUrl(
                                                                `/ingestions/jobs/${schedule.last_job_id}`,
                                                            )}
                                                        >
                                                            view job
                                                        </a>
                                                    </>
                                                )}
                                            </small>
                                        </div>
                                    </>
                                ) : (
                                    <span className={styles.note}>No checks yet</span>
                                )}
                            </DataTableCell>
                            {!readOnly && (
                                <DataTableCell>
                                    {mayOperate && (
                                        <div className={styles.rowActions}>
                                            {exists && (
                                                <Link to={`${datasetPath(schedule.dataset_id)}#schedule`}>Edit</Link>
                                            )}
                                            <ScheduleControls
                                                schedule={schedule}
                                                name={name || schedule.dataset_id}
                                                deleteLabel="Delete"
                                            />
                                        </div>
                                    )}
                                </DataTableCell>
                            )}
                        </DataTableRow>
                    )
                })}
            </DataTableBody>
        </DataTable>
    )
}
