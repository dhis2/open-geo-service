import { type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Facts, Muted } from '../../../components/Page'
import { dateTime } from '../../../format'
import { type Pipeline } from '../api'
import styles from '../Pipelines.module.css'
import { delivery } from '../words'
import { Fold } from './Fold'

export function Definition({ pipeline }: { pipeline: Pipeline }) {
    const spec = pipeline.spec
    const destination = pipeline.destination
    const validation = pipeline.validation
    const settingsJson = JSON.stringify(spec.destination.settings ?? {}, null, 2)
    const schedule = validation?.checks.find((check) => check.id === 'schedule')?.message ?? 'not checked yet'
    const runs =
        delivery(spec).policy === 'on_update'
            ? 'after each update of a source dataset, over the updated interval'
            : 'only when run by hand'
    return (
        <Fold
            id="about"
            heading="Definition"
            summary={
                <Muted>
                    {spec.workflow.id} to {destination.title}, revision {pipeline.revision}, created{' '}
                    {dateTime(pipeline.created_at)}
                </Muted>
            }
        >
            <Facts
                rows={[
                    [
                        'Workflow',
                        <Link to={`/workflows/${encodeURIComponent(spec.workflow.id)}`}>{spec.workflow.id}</Link>,
                    ],
                    ...Object.entries(spec.workflow.arguments ?? {}).map(([name, value]): [string, ReactNode] => [
                        name,
                        <span className={styles.mono}>
                            {typeof value === 'string' ? value : JSON.stringify(value)}
                        </span>,
                    ]),
                    ['Source kept current', schedule],
                    [
                        'Runs',
                        pipeline.automation_since
                            ? `${runs}; updates since ${dateTime(pipeline.automation_since)}`
                            : runs,
                    ],
                    ['Destination', destination.title],
                    ['Revision', String(pipeline.revision)],
                    ['Created', dateTime(pipeline.created_at)],
                ]}
            />
            <h3>Destination settings</h3>
            {destination.settings.length ? (
                <>
                    <Facts
                        rows={destination.settings.map((item): [string, ReactNode] => [
                            item.title,
                            item.rows ? (
                                item.rows.length ? (
                                    <ul className={styles.settingsRows}>
                                        {item.rows.map((row, index) => (
                                            <li key={index}>
                                                {row.map((cell) => (
                                                    <span key={cell.name}>
                                                        <Muted>{cell.title}</Muted> <SettingValue item={cell} />
                                                    </span>
                                                ))}
                                            </li>
                                        ))}
                                    </ul>
                                ) : (
                                    <Muted>none</Muted>
                                )
                            ) : (
                                <SettingValue item={item} />
                            ),
                        ])}
                    />
                    <p className={styles.note}>
                        Names were read from the destination at the last validation; the ids are what the pipeline
                        stores.
                    </p>
                    <details>
                        <summary>Settings as JSON</summary>
                        <pre className={styles.pre}>{settingsJson}</pre>
                    </details>
                </>
            ) : (
                <pre className={styles.pre}>{settingsJson}</pre>
            )}
            {validation?.export && (
                <>
                    <h3>Export definition</h3>
                    <p className={styles.note}>
                        Compiled by the destination plugin at the last validation. Runs save, and deliveries send,
                        through this export, named after the pipeline.
                    </p>
                    <pre className={styles.pre}>{JSON.stringify(validation.export, null, 2)}</pre>
                </>
            )}
        </Fold>
    )
}

function SettingValue({ item }: { item: { value?: unknown; label?: string | null } }) {
    const text =
        item.value === null || item.value === undefined
            ? ''
            : typeof item.value === 'object'
              ? JSON.stringify(item.value)
              : String(item.value)
    if (item.label) {
        return (
            <>
                {item.label} <span className={`${styles.mono} ${styles.note}`}>{text}</span>
            </>
        )
    }
    return <span className={styles.mono}>{text}</span>
}
