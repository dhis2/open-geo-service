// Reading GeoService's published data in the browser, by what it means (CLIM-2344).
export {
    collectionIdFromHref,
    featureLabel,
    isInstanceFile,
    isMappableTable,
    licenceOf,
    readCatalog,
    readDataset,
    readCollection,
    ReadError,
    type ReadOptions,
    sourceOf,
    withAbsoluteHrefs,
    type WithFiles,
} from './catalog'
export type { CatalogEntry, ClassEntry, Collection, Dimension, Kind, Render, StacAsset, StacLink } from './stac'
export {
    classColormap,
    formatLegendValue,
    legendGradient,
    rasterStyle,
    valueScale,
    type LegendStyle,
    type RasterStyle,
} from './rasters/style'
export { rasterLayer, type RasterLayer } from './rasters/layer'
export { featureIdProperty, readFeatureStyle, type FeatureStyle } from './features'
export { tableMap, type TableMap, type TableValues } from './tables/map'
export { applyFilter, filterChoices, type Filter, type FilterChoices } from './tables/filters'
export { dimensionStates, selectorOf, stepDisplay, type DimensionState, type Steps } from './rasters/dimensions'
export {
    columnMeanings,
    isMappable,
    represented,
    type Cell,
    type Columns,
    type Meanings,
    type Row,
    type TableColumn,
    type WithColumns,
} from './tables/columns'
export { columnOrder, heading, hiddenColumns } from './tables/display'
export { featureCollection, toCsv, toGeoJson, type Feature, type FeatureCollection } from './tables/export'
export { periodLabel } from './tables/periods'
export { geometryOf, type Geometry, type Placed } from './tables/geometry'
export {
    choicesOf,
    classNames,
    colorExpression,
    onFirstCollection,
    periodsOf,
    sourceRasters,
    valueRange,
    valuesByFeature,
    valueUnit,
    type Choice,
    type Selection,
} from './tables/values'
