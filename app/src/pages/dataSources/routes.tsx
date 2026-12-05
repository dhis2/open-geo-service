import { Route } from 'react-router-dom'
import { lazyPage } from '../../app/lazyPage'

const DataSourcePage = lazyPage(() => import('./DataSourcePage'), 'DataSourcePage')
const DataSourcesPage = lazyPage(() => import('./DataSourcesPage'), 'DataSourcesPage')

/** The area's pages, under /app/. */
export const dataSourceRoutes = (
    <>
        <Route path="data-sources" element={<DataSourcesPage />} />
        <Route path="data-sources/:id" element={<DataSourcePage />} />
    </>
)
