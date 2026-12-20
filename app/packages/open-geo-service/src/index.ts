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
export { rasterSource, stepIndices } from './rasters/source'
export { featureIdProperty, featureTiles } from './features'
export { tableStyle, type TableStyle, type TableValues } from './tables/style'
export { applyFilter, filterChoices, type Filter, type FilterChoices } from './tables/filters'
export { dimensionStates, stepDisplay, type DimensionState, type Steps } from './rasters/dimensions'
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
    onFirstCollection,
    periodsOf,
    sourceRasters,
    valueRange,
    valuesByFeature,
    valueUnit,
    type Choice,
    type Selection,
} from './tables/values'
