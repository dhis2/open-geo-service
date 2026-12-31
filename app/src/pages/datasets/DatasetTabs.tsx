import { SectionTabs } from '../../components/SectionTabs'

const TABS = [
    { to: '/datasets', label: 'Datasets', also: '/add-dataset' },
    { to: '/schedules', label: 'Schedules' },
]

/** The tabs of Datasets: the datasets, and the schedules that keep them current. */
export function DatasetTabs() {
    return <SectionTabs tabs={TABS} />
}
