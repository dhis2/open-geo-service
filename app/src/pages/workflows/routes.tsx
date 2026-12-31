import { Route } from 'react-router-dom'
import { lazyPage } from '../../app/lazyPage'

const WorkflowPage = lazyPage(() => import('./WorkflowPage'), 'WorkflowPage')
const WorkflowsPage = lazyPage(() => import('./WorkflowsPage'), 'WorkflowsPage')

/** The area's pages, under /app/. */
export const workflowRoutes = (
    <>
        <Route path="workflows" element={<WorkflowsPage />} />
        <Route path="workflows/:id" element={<WorkflowPage />} />
        {/* The processes, in a window over the workflows. */}
        <Route path="processes" element={<WorkflowsPage />} />
        <Route path="processes/:id" element={<WorkflowsPage />} />
    </>
)
