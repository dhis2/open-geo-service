import { CircularLoader, NoticeBox } from '@dhis2/ui'
import type { UseQueryResult } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import styles from './Page.module.css'

type Crumb = { to: string; label: string }

/** A page's heading: where it sits (the pages above it, then `current`, the page's own id), its title with tags beside it, and a line about it. */
export function PageHeader({
    title,
    crumbs,
    current,
    tags,
    lead,
    actions,
}: {
    title: ReactNode
    crumbs?: Crumb[]
    current?: string
    tags?: ReactNode
    lead?: ReactNode
    actions?: ReactNode
}) {
    return (
        <div className={styles.header}>
            {crumbs && (
                <nav className={styles.crumbs} aria-label="Breadcrumb">
                    {crumbs.map((crumb) => (
                        <span key={crumb.to}>
                            <Link to={crumb.to}>{crumb.label}</Link> /{' '}
                        </span>
                    ))}
                    {current && <span aria-current="page">{current}</span>}
                </nav>
            )}
            <div className={styles.titleRow}>
                <h1 className={styles.title}>{title}</h1>
                {tags}
                {actions && <div className={styles.actions}>{actions}</div>}
            </div>
            {lead && <div className={styles.lead}>{lead}</div>}
        </div>
    )
}

/** A white card with an optional heading, the block the pages are built from. */
export function Section({ title, children, aside }: { title?: ReactNode; children: ReactNode; aside?: ReactNode }) {
    return (
        <section className={styles.section}>
            {(title || aside) && (
                <div className={styles.sectionHead}>
                    {title && <h2>{title}</h2>}
                    {aside}
                </div>
            )}
            {children}
        </section>
    )
}

/** Label and value pairs; a pair whose value is empty is left out. */
export function Facts({ rows }: { rows: [string, ReactNode][] }) {
    const shown = rows.filter(([, value]) => value !== null && value !== undefined && value !== '')
    return (
        <dl className={styles.facts}>
            {shown.map(([label, value]) => (
                <div key={label}>
                    <dt>{label}</dt>
                    <dd>{value}</dd>
                </div>
            ))}
        </dl>
    )
}

/** The main column and the side column of a detail page. */
export function Columns({ children, side }: { children: ReactNode; side: ReactNode }) {
    return (
        <div className={styles.columns}>
            <div className={styles.column}>{children}</div>
            <div className={styles.column}>{side}</div>
        </div>
    )
}

/**
 * A query's loading and error states, then its data: `<Loaded query={q}>{(data) => ...}</Loaded>`.
 * `what` completes "could not be loaded", as in "The datasets could not be loaded".
 */
export function Loaded<T>({
    query,
    what,
    children,
}: {
    query: UseQueryResult<T>
    what: string
    children: (data: T) => ReactNode
}) {
    if (query.isPending) {
        return <CircularLoader small />
    }
    if (query.isError) {
        return (
            <NoticeBox error title={`${capitalise(what)} could not be loaded`}>
                {query.error.message}
            </NoticeBox>
        )
    }
    return <>{children(query.data)}</>
}

export function Muted({ children }: { children: ReactNode }) {
    return <span className={styles.muted}>{children}</span>
}

/** Links in a side section, drawn as full-width buttons. Give the main one `className={primaryLink}`. */
export function LinkButtons({ children }: { children: ReactNode }) {
    return <div className={styles.links}>{children}</div>
}

export const primaryLink = styles.primaryLink

export function Code({ children }: { children: ReactNode }) {
    return <code className={styles.code}>{children}</code>
}

function capitalise(text: string): string {
    return text.charAt(0).toUpperCase() + text.slice(1)
}
