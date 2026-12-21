import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { dataSourceRoutes } from '../pages/dataSources/routes'
import { datasetRoutes } from '../pages/datasets/routes'
import { mapRoutes } from '../pages/map/routes'
import { NotFoundPage } from '../pages/NotFoundPage'
import { overviewRoutes } from '../pages/overview/routes'
import { pipelineRoutes } from '../pages/pipelines/routes'
import { tableRoutes } from '../pages/table/routes'
import { workflowRoutes } from '../pages/workflows/routes'
import { basename } from './config'
import { Layout } from './Layout'

export function App() {
    return (
        <BrowserRouter basename={basename}>
            <AppRoutes />
        </BrowserRouter>
    )
}

/** The app's pages, under /app/. Each area lists its own. */
export function AppRoutes() {
    return (
        <Routes>
            <Route element={<Layout />}>
                {overviewRoutes}
                {datasetRoutes}
                {dataSourceRoutes}
                {pipelineRoutes}
                {workflowRoutes}
                {mapRoutes}
                {tableRoutes}
                <Route path="*" element={<NotFoundPage />} />
            </Route>
        </Routes>
    )
}
