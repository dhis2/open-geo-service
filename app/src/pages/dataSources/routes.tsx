import { Navigate, Route, useParams } from 'react-router-dom'
import { lazyPage } from '../../app/lazyPage'
import { datasetPath } from '../datasets/dataset'

const DataSourcesPage = lazyPage(() => import('./DataSourcesPage'), 'DataSourcesPage')

/** A data source and its dataset share an id and a page, so its own old address leads there. */
function ToDataset() {
    const { id = '' } = useParams()
    return <Navigate to={datasetPath(id)} replace />
}

/** The area's pages, under /app/. */
export const dataSourceRoutes = (
    <>
        <Route path="data-sources" element={<DataSourcesPage />} />
        <Route path="data-sources/:id" element={<ToDataset />} />
    </>
)
