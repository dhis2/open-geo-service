import { Tab, TabBar } from '@dhis2/ui'
import { useNavigate } from 'react-router-dom'
import styles from './Pipelines.module.css'

/** The tabs the Pipelines and Schedules pages share, above each page's own heading. */
export function AutomationTabs({ current }: { current: 'pipelines' | 'schedules' }) {
    const navigate = useNavigate()
    return (
        <div className={styles.automationTabs}>
            <TabBar>
                <Tab selected={current === 'pipelines'} onClick={() => navigate('/pipelines')}>
                    Pipelines
                </Tab>
                <Tab selected={current === 'schedules'} onClick={() => navigate('/schedules')}>
                    Schedules
                </Tab>
            </TabBar>
        </div>
    )
}
