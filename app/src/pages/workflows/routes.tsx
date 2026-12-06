import { Route } from 'react-router-dom'
import { lazyPage } from '../../app/lazyPage'

const ProcessesPage = lazyPage(() => import('./ProcessesPage'), 'ProcessesPage')
const ProcessPage = lazyPage(() => import('./ProcessPage'), 'ProcessPage')
const WorkflowPage = lazyPage(() => import('./WorkflowPage'), 'WorkflowPage')
const WorkflowsPage = lazyPage(() => import('./WorkflowsPage'), 'WorkflowsPage')

/** The area's pages, under /app/. */
export const workflowRoutes = (
    <>
        <Route path="workflows" element={<WorkflowsPage />} />
        <Route path="workflows/:id" element={<WorkflowPage />} />
        <Route path="processes" element={<ProcessesPage />} />
        <Route path="processes/:id" element={<ProcessPage />} />
    </>
)
