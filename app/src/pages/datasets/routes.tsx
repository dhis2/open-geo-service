import { Navigate, Route, useParams } from 'react-router-dom'
import { lazyPage } from '../../app/lazyPage'
import { datasetPath } from './dataset'

const DatasetPage = lazyPage(() => import('./DatasetPage'), 'DatasetPage')
const DatasetsPage = lazyPage(() => import('./DatasetsPage'), 'DatasetsPage')
const SchedulesPage = lazyPage(() => import('./SchedulesPage'), 'SchedulesPage')

/** A data source and its dataset share an id and a page, so its own old address leads there. */
function ToDataset() {
    const { id = '' } = useParams()
    return <Navigate to={datasetPath(id)} replace />
}

/** The area's pages, under /app/. */
export const datasetRoutes = (
    <>
        <Route path="datasets" element={<DatasetsPage />} />
        <Route path="datasets/:id" element={<DatasetPage />} />
        {/* The catalog over the list. Not under datasets/, where a dataset may have the id. */}
        <Route path="add-dataset" element={<DatasetsPage />} />
        <Route path="data-sources" element={<Navigate to="/add-dataset" replace />} />
        <Route path="data-sources/:id" element={<ToDataset />} />
        <Route path="schedules" element={<SchedulesPage />} />
    </>
)
