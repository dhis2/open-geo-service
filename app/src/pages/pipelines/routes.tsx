import { Route } from 'react-router-dom'
import { lazyPage } from '../../app/lazyPage'

const PipelinePage = lazyPage(() => import('./page/PipelinePage'), 'PipelinePage')
const EditPipelinePage = lazyPage(() => import('./form/pages'), 'EditPipelinePage')
const NewPipelinePage = lazyPage(() => import('./form/pages'), 'NewPipelinePage')
const PipelinesPage = lazyPage(() => import('./PipelinesPage'), 'PipelinesPage')

/** The area's pages, under /app/. */
export const pipelineRoutes = (
    <>
        <Route path="pipelines" element={<PipelinesPage />} />
        {/* Not under pipelines/, where any name is a pipeline id. */}
        <Route path="new-pipeline" element={<NewPipelinePage />} />
        <Route path="pipelines/:pipelineId" element={<PipelinePage />} />
        <Route path="pipelines/:pipelineId/edit" element={<EditPipelinePage />} />
    </>
)
