import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { UPDATES } from '../../components/Display'
import { isDerived, releaseLabel, type DataSource } from '../dataSources/dataSource'

/** A fact as a link: an app page for a path, the address itself for a URL. */
export function linked(value: string, href: string | null | undefined): ReactNode {
    if (!value || !href) {
        return value
    }
    return href.startsWith('http') ? <a href={href}>{value}</a> : <Link to={href}>{value}</Link>
}

/** The organisations that made or serve the data, each linked to its own page; empty for none. */
export function providerLinks(providers: { name?: string; url?: string | null }[] | null | undefined): ReactNode {
    const named = (providers ?? []).filter((provider) => provider.name)
    if (named.length === 0) {
        return ''
    }
    return named.map(({ name = '', url }, index) => (
        <span key={name}>
            {index > 0 && ', '}
            {linked(name, url)}
        </span>
    ))
}

/** How the source updates its data, and the release read. A derived dataset has no source to update from. */
export function updateFacts(template: DataSource): [string, ReactNode][] {
    const kind = template.sync?.kind ?? ''
    return [
        ['Updates', isDerived(template) ? '' : (UPDATES[kind] ?? kind)],
        ['Release', releaseLabel(template)],
    ]
}
