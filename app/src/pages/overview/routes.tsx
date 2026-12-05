import { Route } from 'react-router-dom'
import { lazyPage } from '../../app/lazyPage'

const ApiPage = lazyPage(() => import('./ApiPage'), 'ApiPage')
const OverviewPage = lazyPage(() => import('./OverviewPage'), 'OverviewPage')

/** The area's pages, under /app/. */
export const overviewRoutes = (
    <>
        <Route index element={<OverviewPage />} />
        <Route path="api" element={<ApiPage />} />
    </>
)
