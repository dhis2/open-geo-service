import { Route } from 'react-router-dom'
import { lazyPage } from '../../app/lazyPage'

const DatasetPage = lazyPage(() => import('./DatasetPage'), 'DatasetPage')
const DatasetsPage = lazyPage(() => import('./DatasetsPage'), 'DatasetsPage')
const SchedulesPage = lazyPage(() => import('./SchedulesPage'), 'SchedulesPage')

/** The area's pages, under /app/. */
export const datasetRoutes = (
    <>
        <Route path="datasets" element={<DatasetsPage />} />
        <Route path="datasets/:id" element={<DatasetPage />} />
        <Route path="schedules" element={<SchedulesPage />} />
    </>
)
