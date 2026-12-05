import { CircularLoader } from '@dhis2/ui'
import { Suspense } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { useAccount } from '../api/queries'
import { useCatalog } from '../api/stac'
import { instanceUrl } from './config'
import { Logo } from './Logo'
import styles from './Layout.module.css'

// The app's own pages; the map viewer and the openEO editor stay pages of the instance.
const SECTIONS = [
    { to: '/', label: 'Overview', end: true },
    { to: '/datasets', label: 'Datasets' },
    { to: '/data-sources', label: 'Data sources' },
    { to: '/pipelines', label: 'Pipelines' },
    { to: '/workflows', label: 'Workflows' },
    { to: '/processes', label: 'Processes' },
]

/**
 * The frame every page has: the header with the instance's name and who is signed in, and the
 * sections on the left. DHIS2's own HeaderBar needs a DHIS2 server behind it, so this is its own.
 */
export function Layout() {
    // The catalog's title is the instance's name, as STAC readers see it.
    const name = useCatalog().data?.title ?? 'GeoService'
    return (
        <div className={styles.frame}>
            <header className={styles.header}>
                <Link className={styles.home} to="/">
                    <Logo />
                    <span>{name}</span>
                </Link>
                <Account />
            </header>
            <nav className={styles.rail} aria-label="Sections">
                <ul>
                    {SECTIONS.map(({ to, label, end }) => (
                        <li key={to}>
                            <NavLink to={to} end={end}>
                                {label}
                            </NavLink>
                        </li>
                    ))}
                    <li>
                        <a href={instanceUrl('/map')}>Map viewer</a>
                    </li>
                    <li>
                        <NavLink to="/api">API</NavLink>
                    </li>
                    {/* An application of its own that fills the window, so it opens in a new tab. */}
                    <li className={styles.gap}>
                        <a href={instanceUrl('/openeo/')} target="_blank" rel="noopener">
                            openEO editor
                        </a>
                    </li>
                </ul>
            </nav>
            <main className={styles.main}>
                <Suspense fallback={<CircularLoader small />}>
                    <Outlet />
                </Suspense>
            </main>
        </div>
    )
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
            <span>{data.label}</span>
            <button type="submit">Sign out</button>
        </form>
    )
}
