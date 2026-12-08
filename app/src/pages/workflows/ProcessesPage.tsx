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
    SingleSelect,
    SingleSelectOption,
    Tag,
} from '@dhis2/ui'
import { useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Loaded, Muted, PageHeader } from '../../components/Page'
import { showing, ViewSwitch } from '../../components/ViewSwitch'
import { collapse } from './description'
import { ORIGINS, originOf, useProcesses, type Origin, type Process } from './model'
import styles from './Workflows.module.css'

const PAGE_SIZE = 24
const ORDER = Object.keys(ORIGINS) as Origin[]

type Row = { id: string; summary: string; origin: Origin; categories: string[]; search: string }

/** The process catalogue this instance loaded (GET /processes), grouped by where each comes from. */
export function ProcessesPage() {
    const query = useProcesses()
    return (
        <>
            <PageHeader
                title="Processes"
                lead="The building blocks this instance can run inside workflows and openEO process graphs."
            />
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
    )
}

function Browser({ processes }: { processes: Process[] }) {
    const [params, setParams] = useSearchParams()
    const text = params.get('q') ?? ''
    const origin = params.get('origin') ?? 'all'
    const [view, setView] = useState<'tiles' | 'list'>('tiles')
    const [page, setPage] = useState(0)
    const set = (key: string, value: string, empty: string) => {
        setPage(0)
        setParams(
            (current) => {
                if (value === empty) current.delete(key)
                else current.set(key, value)
                return current
            },
            { replace: true },
        )
    }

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
                    onChange={setView}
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

function href(id: string): string {
    return `/processes/${encodeURIComponent(id)}`
}

function Tiles({ rows }: { rows: Row[] }) {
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
