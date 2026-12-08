import { Route } from 'react-router-dom'
import { lazyPage } from '../../app/lazyPage'

// Loaded on demand like every page, so MapLibre and the GeoZarr reader load with the map only.
const MapPage = lazyPage(() => import('./MapPage'), 'MapPage')

/** The map viewer, under /app/. */
export const mapRoutes = <Route path="map" element={<MapPage />} />
