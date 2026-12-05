import { Tag } from '@dhis2/ui'
import { Link, useParams } from 'react-router-dom'
import { instanceUrl } from '../../app/config'
import { Code, Columns, LinkButtons, Loaded, Muted, PageHeader, Section } from '../../components/Page'
import { collapse, Description, descriptionBlocks, Inline } from './description'
import { Parameters } from './Parameters'
import {
    ORIGINS,
    originOf,
    parameterType,
    useProcess,
    useWorkflows,
    workflowTitle,
    usesProcess,
    type Process,
} from './model'
import styles from './Workflows.module.css'

/**
 * One process (GET /processes/{id}): what it does, its parameters and return value, and the
 * workflows that use it (GET /process_graphs).
 */
export function ProcessPage() {
    const { id = '' } = useParams()
    const process = useProcess(id)
    return (
        <Loaded query={process} what="the process">
            {(p) => <Detail process={p} />}
        </Loaded>
    )
}

function Detail({ process }: { process: Process }) {
    const summary = collapse(process.summary)
    // A docstring's first line is its summary: left out of the description, so it is not said twice.
    let description = process.description ?? ''
    const cut = description.indexOf('\n\n')
    const first = cut === -1 ? description : description.slice(0, cut)
    if (summary && collapse(first) === summary) {
        description = cut === -1 ? '' : description.slice(cut + 2)
    }
    const blocks = descriptionBlocks(description)
    const returnsType = parameterType(process.returns?.schema)
    const returnsText = collapse(process.returns?.description)
    const links = (process.links ?? []).filter((l) => /^https?:\/\//.test(l.href ?? ''))
    return (
        <>
            <PageHeader
                title={<code>{process.id}</code>}
                crumbs={[{ to: '/processes', label: 'Processes' }]}
                current={process.id}
                tags={
                    <>
                        <Tag>{ORIGINS[originOf(process)]}</Tag>
                        {(process.categories ?? []).map((category) => (
                            <Tag key={category}>{category}</Tag>
                        ))}
                        {process.experimental && <Tag neutral>experimental</Tag>}
                        {process.deprecated && <Tag neutral>deprecated</Tag>}
                    </>
                }
            />
            <Columns
                side={
                    <>
                        <Section title="Returns">
                            {returnsType && (
                                <p>
                                    <Code>{returnsType}</Code>
                                </p>
                            )}
                            {returnsText && (
                                <Muted>
                                    <Inline text={returnsText} />
                                </Muted>
                            )}
                            {!returnsType && !returnsText && <Muted>No return value is described.</Muted>}
                        </Section>
                        <UsedBy processId={process.id} />
                        <Section title="Links">
                            <LinkButtons>
                                {links.map((l) => (
                                    <a key={l.href} href={l.href}>
                                        {l.title || l.href}
                                    </a>
                                ))}
                                <a href={instanceUrl(`/processes/${encodeURIComponent(process.id)}`)}>
                                    Process description (JSON)
                                </a>
                            </LinkButtons>
                        </Section>
                    </>
                }
            >
                <Section title="Description">
                    {summary && <p className={styles.lead}>{summary}</p>}
                    {blocks.length > 0 ? (
                        <Description blocks={blocks} />
                    ) : (
                        !summary && <Muted>No description has been provided for this process.</Muted>
                    )}
                </Section>
                <Parameters parameters={process.parameters ?? []} what="process" />
            </Columns>
        </>
    )
}

function UsedBy({ processId }: { processId: string }) {
    const workflows = useWorkflows()
    return (
        <Section title="Used by workflows">
            <Loaded query={workflows} what="the workflows">
                {(data) => {
                    const users = data.processes
                        .filter((w) => usesProcess(w.process_graph, processId))
                        .sort((a, b) => a.id.localeCompare(b.id))
                    if (users.length === 0) {
                        return <Muted>No workflow on this instance uses this process.</Muted>
                    }
                    return (
                        <ul className={styles.plain}>
                            {users.map((w) => (
                                <li key={w.id}>
                                    <Link to={`/workflows/${encodeURIComponent(w.id)}`}>{workflowTitle(w.id)}</Link>
                                </li>
                            ))}
                        </ul>
                    )
                }}
            </Loaded>
        </Section>
    )
}
