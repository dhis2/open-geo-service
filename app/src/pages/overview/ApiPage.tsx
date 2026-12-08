import {
    DataTable,
    DataTableBody,
    DataTableCell,
    DataTableColumnHeader,
    DataTableHead,
    DataTableRow,
    NoticeBox,
    Tag,
} from '@dhis2/ui'
import { useQuery } from '@tanstack/react-query'
import { ApiError } from '../../api/client'
import { useInfo } from '../../api/queries'
import { instanceUrl, mount } from '../../app/config'
import { Code, Loaded, PageHeader, Section } from '../../components/Page'
import { API_GROUP_NOTES, ENTRY_POINTS } from './apiGroups'
import styles from './ApiPage.module.css'

type Operation = {
    tags?: string[]
    summary?: string
    description?: string
    // Set by the server (reader.py) on what a reader refuses.
    'x-closed-on-reader'?: boolean
}
type OpenApi = { paths?: Record<string, Record<string, unknown>> }
type Endpoint = { method: string; path: string; summary: string; closed: boolean }
type Group = { name: string; note: string; endpoints: Endpoint[] }

const METHODS = new Set(['get', 'put', 'post', 'delete', 'options', 'head', 'patch', 'trace'])
const ORDER = Object.keys(API_GROUP_NOTES)

/**
 * The instance's endpoints, from its OpenAPI document. Built from the served document rather than
 * a written list, so the page shows the routes this instance has, including those a plugin adds.
 */
export function ApiPage() {
    // Not one of the API's typed paths: the document that describes them.
    const schema = useQuery({
        queryKey: ['openapi'],
        queryFn: async () => {
            const response = await globalThis.fetch(`${window.location.origin}${mount}/openapi.json`, {
                headers: { Accept: 'application/json' },
            })
            if (!response.ok) {
                throw new ApiError(response.status, null)
            }
            return (await response.json()) as OpenApi
        },
        staleTime: Infinity,
    })
    const reader = useInfo().data?.role === 'reader'
    return (
        <>
            <PageHeader
                title="API"
                lead="Everything the interface shows is also available over HTTP. These are the endpoints this instance serves."
            />
            <div className={styles.cards}>
                {ENTRY_POINTS.map((entry) => (
                    <a key={entry.path} className={styles.card} href={instanceUrl(entry.path)}>
                        <span className={styles.cardTitle}>{entry.title}</span>
                        <span className={styles.note}>{entry.note}</span>
                    </a>
                ))}
            </div>
            {reader && (
                <div className={styles.notice}>
                    <NoticeBox>
                        This server is a reader of data another process writes. Endpoints marked{' '}
                        <Tag neutral>closed</Tag> refuse with 503; everything else answers normally.
                    </NoticeBox>
                </div>
            )}
            <Loaded query={schema} what="the API description">
                {(document) =>
                    groups(document, reader).map((group) => (
                        <Section key={group.name} title={group.name}>
                            {group.note && <p className={styles.groupNote}>{group.note}</p>}
                            <Endpoints endpoints={group.endpoints} />
                        </Section>
                    ))
                }
            </Loaded>
        </>
    )
}

function Endpoints({ endpoints }: { endpoints: Endpoint[] }) {
    return (
        <DataTable>
            <DataTableHead>
                <DataTableRow>
                    <DataTableColumnHeader width="96px">Method</DataTableColumnHeader>
                    <DataTableColumnHeader>Path</DataTableColumnHeader>
                    <DataTableColumnHeader>What it does</DataTableColumnHeader>
                </DataTableRow>
            </DataTableHead>
            <DataTableBody>
                {endpoints.map((endpoint) => (
                    <DataTableRow key={`${endpoint.method} ${endpoint.path}`}>
                        <DataTableCell>
                            <span className={styles.method}>
                                <Code>{endpoint.method}</Code>
                            </span>
                        </DataTableCell>
                        <DataTableCell>
                            <span className={styles.path}>
                                <Code>{endpoint.path}</Code>
                                {endpoint.closed && <Tag neutral>closed</Tag>}
                            </span>
                        </DataTableCell>
                        <DataTableCell>{endpoint.summary}</DataTableCell>
                    </DataTableRow>
                ))}
            </DataTableBody>
        </DataTable>
    )
}

/** The operations grouped by their first tag, in the notes' order, each sorted by path and method. */
function groups(document: OpenApi, reader: boolean): Group[] {
    const byTag = new Map<string, Endpoint[]>()
    for (const [path, item] of Object.entries(document.paths ?? {})) {
        for (const [method, value] of Object.entries(item)) {
            if (!METHODS.has(method) || !value || typeof value !== 'object') {
                continue
            }
            const operation = value as Operation
            const name = operation.tags?.[0] ?? 'Other'
            const endpoints = byTag.get(name) ?? []
            endpoints.push({
                method: method.toUpperCase(),
                path,
                summary: summary(operation),
                closed: reader && operation['x-closed-on-reader'] === true,
            })
            byTag.set(name, endpoints)
        }
    }
    const rank = (name: string) => (ORDER.includes(name) ? ORDER.indexOf(name) : ORDER.length)
    return [...byTag.entries()]
        .sort(([a], [b]) => rank(a) - rank(b))
        .map(([name, endpoints]) => ({
            name,
            note: API_GROUP_NOTES[name] ?? '',
            endpoints: endpoints.sort((a, b) => compare(a.path, b.path) || compare(a.method, b.method)),
        }))
}

/**
 * The docstring's first line, or the generated summary. FastAPI derives `summary` from the
 * function name ("Read Index"); the docstring says something.
 */
function summary(operation: Operation): string {
    const description = (operation.description ?? '').trim()
    if (description) {
        return (description.split('\n')[0] ?? '').trim()
    }
    return operation.summary ?? ''
}

// By code point, as the server-rendered page sorted, not by locale.
function compare(a: string, b: string): number {
    return a < b ? -1 : a > b ? 1 : 0
}
