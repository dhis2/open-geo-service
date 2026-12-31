import {
    Button,
    Card,
    DataTable,
    DataTableBody,
    DataTableCell,
    DataTableColumnHeader,
    DataTableHead,
    DataTableRow,
    Input,
    Modal,
    ModalActions,
    ModalContent,
    ModalTitle,
    SingleSelect,
    SingleSelectOption,
    Tag,
} from '@dhis2/ui'
import { useMemo } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { Loaded, Muted } from '../../components/Page'
import { showing, ViewSwitch } from '../../components/ViewSwitch'
import { collapse } from './description'
import { ORIGINS, originOf, useProcesses, type Origin, type Process } from './model'
import { ProcessDetail } from './ProcessDetail'
import styles from './Workflows.module.css'

const PAGE_SIZE = 24
const ORDER = Object.keys(ORIGINS) as Origin[]

type Row = { id: string; summary: string; origin: Origin; categories: string[]; search: string }

/**
 * The processes to look up, over the Workflows page: the catalogue this instance loaded (GET /processes),
 * grouped by where each comes from, or the process with the `id`. The catalogue's filters and page are kept in
 * the address, on a process too, so the way back leads to the same place in it.
 */
export function ProcessesModal({ id, onClose }: { id?: string; onClose: () => void }) {
    const query = useProcesses()
    const { search } = useLocation()
    return (
        <Modal large position="middle" className={styles.modal} onClose={onClose}>
            <ModalTitle>{id === undefined ? 'Processes' : <code>{id}</code>}</ModalTitle>
            <ModalContent className={styles.window}>
                {id === undefined ? (
                    <>
                        <p className={styles.lead}>
                            The building blocks workflows are made of. Look one up when writing a workflow in the openEO
                            editor.
                        </p>
                        <Loaded query={query} what="the processes">
                            {(data) =>
                                data.processes.length ? (
                                    <Browser processes={data.processes} />
                                ) : (
                                    <Muted>No processes could be loaded.</Muted>
                                )
                            }
                        </Loaded>
                    </>
                ) : (
                    <>
                        <p className={styles.back}>
                            <Link to={{ pathname: '/processes', search }}>All processes</Link>
                        </p>
                        <ProcessDetail id={id} />
                    </>
                )}
            </ModalContent>
            <ModalActions>
                <Button onClick={onClose}>Close</Button>
            </ModalActions>
        </Modal>
    )
}

function Browser({ processes }: { processes: Process[] }) {
    const [params, setParams] = useSearchParams()
    const text = params.get('q') ?? ''
    const origin = params.get('origin') ?? 'all'
    const view = params.get('view') === 'list' ? 'list' : 'tiles'
    const page = Math.max(0, Math.trunc(Number(params.get('page') ?? 1)) - 1) || 0
    const set = (key: string, value: string, empty: string) =>
        setParams(
            (current) => {
                // Another filter starts from the first page.
                current.delete('page')
                if (value === empty) current.delete(key)
                else current.set(key, value)
                return current
            },
            { replace: true },
        )
    const setPage = (next: number) => set('page', String(next + 1), '1')

    const rows = useMemo(
        () =>
            processes
                .map((p): Row => {
                    const summary = collapse(p.summary)
                    return {
                        id: p.id,
                        summary,
                        origin: originOf(p),
                        categories: p.categories ?? [],
                        search: `${p.id} ${summary}`.toLowerCase(),
                    }
                })
                // GeoService's own first, openEO core last.
                .sort((a, b) => ORDER.indexOf(a.origin) - ORDER.indexOf(b.origin) || a.id.localeCompare(b.id)),
        [processes],
    )
    const matched = rows.filter(
        (r) =>
            (!text || r.search.includes(text.toLowerCase())) &&
            (origin === 'all' || (origin === '!core' ? r.origin !== 'core' : r.origin === origin)),
    )
    const pages = Math.max(1, Math.ceil(matched.length / PAGE_SIZE))
    const current = Math.min(page, pages - 1)
    const start = current * PAGE_SIZE
    const shown = matched.slice(start, start + PAGE_SIZE)

    return (
        <>
            <div className={styles.toolbar}>
                <div className={styles.search} role="search" aria-label="Search processes">
                    <Input
                        dense
                        initialFocus
                        type="search"
                        placeholder="Name or description"
                        value={text}
                        onChange={({ value }) => set('q', value ?? '', '')}
                    />
                </div>
                <div className={styles.select} role="group" aria-label="Origin">
                    <SingleSelect dense selected={origin} onChange={({ selected }) => set('origin', selected, 'all')}>
                        <SingleSelectOption value="all" label="All origins" />
                        <SingleSelectOption value="!core" label="All except openEO core" />
                        {ORDER.map((key) => (
                            <SingleSelectOption key={key} value={key} label={ORIGINS[key]} />
                        ))}
                    </SingleSelect>
                </div>
                <ViewSwitch
                    selected={view}
                    onChange={(next) => set('view', next, 'tiles')}
                    options={[
                        { label: 'Tiles', value: 'tiles' },
                        { label: 'List', value: 'list' },
                    ]}
                />
                <span className={styles.count} aria-live="polite">
                    {showing(start, shown.length, matched.length)}
                </span>
            </div>
            {matched.length === 0 ? (
                <Muted>No processes match.</Muted>
            ) : view === 'tiles' ? (
                <Tiles rows={shown} />
            ) : (
                <List rows={shown} />
            )}
            {pages > 1 && (
                <div className={styles.pager}>
                    <Button small disabled={current === 0} onClick={() => setPage(current - 1)}>
                        Previous
                    </Button>
                    <Button small disabled={current >= pages - 1} onClick={() => setPage(current + 1)}>
                        Next
                    </Button>
                </div>
            )}
        </>
    )
}

/** A process's address, with the catalogue's filters for the way back. */
function useHref(): (id: string) => string {
    const { search } = useLocation()
    return (id) => `/processes/${encodeURIComponent(id)}${search}`
}

function Tiles({ rows }: { rows: Row[] }) {
    const href = useHref()
    return (
        <div className={styles.tiles}>
            {rows.map((r) => (
                <Card key={r.id}>
                    <Link className={styles.tile} to={href(r.id)}>
                        <h3>
                            <code>{r.id}</code>
                        </h3>
                        {r.summary && <p className={styles.summary}>{r.summary}</p>}
                        <Chips row={r} />
                    </Link>
                </Card>
            ))}
        </div>
    )
}

function List({ rows }: { rows: Row[] }) {
    const href = useHref()
    return (
        <DataTable>
            <DataTableHead>
                <DataTableRow>
                    <DataTableColumnHeader>Process</DataTableColumnHeader>
                    <DataTableColumnHeader>Summary</DataTableColumnHeader>
                    <DataTableColumnHeader>Origin</DataTableColumnHeader>
                </DataTableRow>
            </DataTableHead>
            <DataTableBody>
                {rows.map((r) => (
                    <DataTableRow key={r.id}>
                        <DataTableCell>
                            <Link to={href(r.id)}>
                                <code>{r.id}</code>
                            </Link>
                        </DataTableCell>
                        <DataTableCell>{r.summary}</DataTableCell>
                        <DataTableCell>{ORIGINS[r.origin]}</DataTableCell>
                    </DataTableRow>
                ))}
            </DataTableBody>
        </DataTable>
    )
}

function Chips({ row }: { row: Row }) {
    return (
        <span className={styles.chips}>
            {row.origin === 'geoservice' ? <Tag positive>{ORIGINS[row.origin]}</Tag> : <Tag>{ORIGINS[row.origin]}</Tag>}
            {row.categories.map((category) => (
                <Tag key={category}>{category}</Tag>
            ))}
        </span>
    )
}
