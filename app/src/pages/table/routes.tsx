import { Route } from 'react-router-dom'
import { lazyPage } from '../../app/lazyPage'

// Loaded on demand like every page, so the Parquet reader and the table load with the viewer only.
const TablePage = lazyPage(() => import('./TablePage'), 'TablePage')

/** The table viewer, under /app/. */
export const tableRoutes = <Route path="table" element={<TablePage />} />
