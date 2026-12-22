import { useQuery, type UseQueryResult } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, ApiError, unwrap, type Schemas } from '../../api/client'
import { useAccount, useDatasets, useDataSources, useExtent, useInfo } from '../../api/queries'
import { useStoredBytes } from '../../api/stac'
import { instanceUrl } from '../../app/config'
import { Actions, READER_NOTE } from '../../components/Actions'
import { Code, Facts, PageHeader, Section } from '../../components/Page'
import { bytes } from '../../format'
import { stacPath } from '../datasets/dataset'
import { GLOBE_HEIGHT, GLOBE_WIDTH, globe } from './globe'
import styles from './OverviewPage.module.css'

/** What this instance holds and how much of it, with the instance's extent, access and version. */
export function OverviewPage() {
    const datasets = useDatasets()
    const sources = useDataSources()
    const workflows = useQuery({
        queryKey: ['process_graphs'],
        queryFn: () => unwrap(api.GET('/process_graphs')),
    })
    return (
        <>
            <PageHeader
                title="Overview"
                lead="Climate and environmental data for this instance, ready to explore and use."
            />
            <div className={styles.stats}>
                <Stat to="/datasets" label="Datasets" value={figure(datasets, (d) => String(d.items?.length ?? 0))} />
                <Stat
                    to="/data-sources"
                    label="Data sources"
                    // The JSON lists every data source; the overview counts those this instance can fetch.
                    value={figure(sources, (list) => String(list.filter((s) => s.ingestable === true).length))}
                />
                <Stat to="/workflows" label="Workflows" value={figure(workflows, (w) => String(w.processes.length))} />
                <Stored datasets={datasets.data?.items} />
            </div>
            <Instance />
        </>
    )
}

function Stat({ to, label, value }: { to: string; label: string; value: string }) {
    return (
        <Link className={styles.stat} to={to}>
            <span className={styles.value}>{value}</span>
            <span className={styles.label}>{label}</span>
        </Link>
    )
}

/**
 * What the published datasets store, summed from their STAC collections' data assets. An
 * unpublished dataset is left out, as it is of the catalog.
 */
function Stored({ datasets }: { datasets: Schemas['DatasetRecord'][] | undefined }) {
    const paths = (datasets ?? []).flatMap((dataset) => stacPath(dataset) ?? [])
    const total = useStoredBytes(paths)
    const value = datasets === undefined || total === undefined ? '…' : total === null ? 'Unknown' : bytes(total)
    return <Stat to="/datasets" label="Data stored" value={value} />
}

function figure<T>(query: UseQueryResult<T>, show: (data: T) => string): string {
    if (query.data !== undefined) {
        return show(query.data)
    }
    return query.isError ? 'Unknown' : '…'
}

function Instance() {
    const extentQuery = useExtent()
    const info = useInfo()
    const account = useAccount()
    // 404 is how the API says no extent is configured; any other failure leaves the extent out.
    const noExtent = extentQuery.error instanceof ApiError && extentQuery.error.status === 404
    const extent = extentQuery.data
    const drawn = extent ? globe(extent.bbox) : null
    const reader = info.data?.role === 'reader'
    return (
        <Section title="Instance">
            <div className={styles.instance}>
                <div className={styles.facts}>
                    {/* Role and version are stated whether or not an extent is configured: an
                        instance without one is the one an operator is still setting up. */}
                    <Facts
                        rows={[
                            ['Extent', extent ? extent.name || 'Unnamed extent' : null],
                            ['Bounding box', extent ? <Code>{extent.bbox.map(coordinate).join(', ')}</Code> : null],
                            ['Role', reader ? 'Reader' : null],
                            ['Version', info.data ? <Code>{info.data.app_version}</Code> : null],
                        ]}
                    />
                    {noExtent && (
                        <p className={styles.note}>
                            No extent configured. Set <Code>extent:</Code> in <Code>GEOSERVICE_CONFIG</Code> — see{' '}
                            <a href={instanceUrl('/docs')}>API docs</a> for details.
                        </p>
                    )}
                    {reader ? (
                        <p className={styles.note}>{READER_NOTE}</p>
                    ) : (
                        account.data?.actions_closed === 'sign-in' && (
                            <div className={styles.note}>
                                <Actions action="ingest data, sync datasets and run pipelines">{null}</Actions>
                            </div>
                        )
                    )}
                </div>
                {extent && drawn && (
                    <svg
                        className={styles.globe}
                        viewBox={`0 0 ${GLOBE_WIDTH} ${GLOBE_HEIGHT}`}
                        width="264"
                        height="183"
                        role="img"
                        aria-label={`Map centred on ${extent.name || 'the configured extent'}`}
                    >
                        <rect className={styles.ocean} x="0" y="0" width={GLOBE_WIDTH} height={GLOBE_HEIGHT} />
                        <path className={styles.land} d={drawn.land} />
                        {drawn.extent && <path className={styles.extent} d={drawn.extent} />}
                    </svg>
                )}
            </div>
        </Section>
    )
}

/** A configured coordinate as Python writes a float: 10.0 rather than 10. */
function coordinate(value: number): string {
    return Number.isInteger(value) ? value.toFixed(1) : String(value)
}
