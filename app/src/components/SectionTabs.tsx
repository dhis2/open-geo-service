import { Tab, TabBar } from '@dhis2/ui'
import { useLocation, useNavigate } from 'react-router-dom'
import styles from './SectionTabs.module.css'

/** The tabs of a menu item that holds several pages, above each page's own heading. */
export function SectionTabs({ tabs }: { tabs: { to: string; label: string; also?: string }[] }) {
    const navigate = useNavigate()
    const { pathname } = useLocation()
    return (
        <div className={styles.tabs}>
            <TabBar>
                {tabs.map(({ to, label, also }) => (
                    <Tab key={to} selected={pathname === to || pathname === also} onClick={() => navigate(to)}>
                        {label}
                    </Tab>
                ))}
            </TabBar>
        </div>
    )
}
