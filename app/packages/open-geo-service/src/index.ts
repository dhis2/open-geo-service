// Reading Open Geo Service's published data in the browser (CLIM-2344). Only what an app outside
// Open Geo Service needs is exported; the modules behind it are free to change.
export { GeoService } from './client'
export { ReadError } from './catalog'
export type { CatalogEntry, ClassEntry, Collection, Kind } from './stac'
export { parquetAsset, styleAsset } from './assets'
export { featureIdProperty, featureTiles } from './features'
export { rasterSource, stepIndices } from './rasters/source'
export { rasterStyle, type LegendStyle, type RasterStyle } from './rasters/style'
export { stepLabel, type DimensionState, type Steps } from './rasters/dimensions'
export { isMappableTable, type Cell, type Row, type TableColumn } from './tables/columns'
export { type Feature, type FeatureCollection } from './tables/export'
export { type Geometry } from './tables/geometry'
export { type TableStyle, type TableValues } from './tables/style'
