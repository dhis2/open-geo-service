import { CircularLoader } from '@dhis2/ui'
import { Suspense } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { useAccount } from '../api/queries'
import { useCatalog } from '../api/stac'
import { instanceUrl } from './config'
import { Logo } from './Logo'
import { PageBoundary } from './PageBoundary'
import styles from './Layout.module.css'

// The app's own pages; the openEO editor stays a page of the instance.
const SECTIONS = [
    { to: '/', label: 'Overview', end: true },
    { to: '/datasets', label: 'Datasets' },
    { to: '/data-sources', label: 'Data sources' },
    // The Schedules page is a tab of Pipelines, so the rail marks Pipelines there too.
    { to: '/pipelines', label: 'Pipelines', also: '/schedules' },
    { to: '/workflows', label: 'Workflows' },
    { to: '/processes', label: 'Processes' },
    { to: '/map', label: 'Map viewer' },
    { to: '/table', label: 'Table viewer' },
]

/**
 * The frame every page has: the header with the instance's name and who is signed in, and the
 * sections on the left. DHIS2's own HeaderBar needs a DHIS2 server behind it, so this is its own.
 */
export function Layout() {
    // The catalog's title is the instance's name, as STAC readers see it.
    const name = useCatalog().data?.title ?? 'GeoService'
    const { pathname } = useLocation()
    // The map and table viewers fill the page below the header, without scrolling; at `/map/` too.
    const fill = ['/map', '/table'].includes(pathname.replace(/\/$/, ''))
    return (
        <div className={fill ? `${styles.frame} ${styles.fill}` : styles.frame}>
            <header className={styles.header}>
                <Link className={styles.home} to="/">
                    <Logo />
                    <span>{name}</span>
                </Link>
                <Account />
            </header>
            <nav className={styles.rail} aria-label="Sections">
                <ul>
                    {SECTIONS.map(({ to, label, end, also }) => (
                        <li key={to}>
                            <Link to={to} aria-current={inSection(pathname, to, end, also) ? 'page' : undefined}>
                                {label}
                            </Link>
                        </li>
                    ))}
                    <li>
                        <NavLink to="/api">API</NavLink>
                    </li>
                    {/* An application of its own, set apart; its logo leads back here. */}
                    <li className={styles.gap}>
                        <a href={instanceUrl('/openeo/')}>openEO editor</a>
                    </li>
                </ul>
            </nav>
            <main className={fill ? styles.mainFill : styles.main}>
                <PageBoundary key={pathname}>
                    <Suspense fallback={<CircularLoader small />}>
                        <Outlet />
                    </Suspense>
                </PageBoundary>
            </main>
        </div>
    )
}

/** Whether the page at `pathname` belongs to the section at `to`, or at `also`. */
function inSection(pathname: string, to: string, end?: boolean, also?: string): boolean {
    const under = (path: string) => pathname === path || pathname.startsWith(`${path}/`)
    return end ? pathname === to : under(to) || (also !== undefined && under(also))
}

function Account() {
    const { data } = useAccount()
    const { pathname, search } = useLocation()
    if (!data?.authentication) {
        return null
    }
    if (!data.signed_in) {
        // Back to this page after signing in. The router's location leaves out its base.
        const next = encodeURIComponent(window.location.pathname + search)
        return (
            <a className={styles.signIn} href={instanceUrl(`/sign-in?next=${next}`)} key={pathname}>
                Sign in
            </a>
        )
    }
    // Sign-out is a form post, as the instance's sign-out route expects; it returns to the start page.
    return (
        <form className={styles.account} method="post" action={instanceUrl('/sign-out')}>
            <span>{data.name}</span>
            <button type="submit">Sign out</button>
        </form>
    )
}
