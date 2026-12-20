# JavaScript library

`@dhis2/open-geo-service` reads what an instance publishes, in the browser: its STAC catalog, its rasters' styles and dimensions, and its tables and feature collections, by what their columns mean. GeoService's own map viewer is built on it, and other web apps can use it to show the same data the same way.

It reads only the published catalog and the files the catalog names, so it works the same against an instance, a copy of its catalog in a bucket, or a restricted dataset the signed-in reader may open. It calls no other API route, holds no UI components, and leaves drawing to the app: it gives MapLibre expressions and Zarr selectors, not layers.

It does not compute anything. To run processes and workflows from JavaScript, use the [openEO JavaScript client](https://openeo.org/documentation/1.0/javascript/) against the instance's [openEO API](../analysis/openeo.md): it lists collections and processes, builds process graphs and runs them as jobs. The two meet at the catalog: a result published as a dataset is read and drawn with this library like any other.

The library is not on npm yet. It lives in the `app/packages/open-geo-service` folder of the repository, as an npm workspace of the web app, and is published once a second app uses it. Its functions may change until then.

## Reading the catalog

```ts
import { readCatalog, readCollection, type Collection } from '@dhis2/open-geo-service'

const entries = await readCatalog('https://example.org/stac/catalog.json')
// [{ id: 'chirps3_precipitation_daily', title: 'CHIRPS3 daily precipitation', href: '…/collection.json', kind: 'raster' }, …]
const collection = await readCollection<Collection>(entries[0].href)
```

| Function | What it gives |
| --- | --- |
| `readCatalog(root)` | Every published dataset: its id, title, collection address and kind (`raster`, `vector` or `table`). |
| `readCollection(href)` | A STAC collection, with its assets' and links' addresses made absolute. |
| `withAbsoluteHrefs(collection, url)` | The same for a collection already fetched. |
| `isMappableTable(href)` | Whether a table's rows can be drawn on a map: each names a feature, a period and a value. |
| `collectionIdFromHref(href)` | A dataset's id from its collection's address. |
| `sourceOf`, `licenceOf` | Who made the data, and the licence it may be used under. |
| `isInstanceFile(fileHref, href)` | Whether a file is the instance's copy rather than a bucket's. |

A document the server refuses throws `ReadError`, whose `status` is the HTTP status: 401 or 403 for a restricted dataset the reader may not open.

## Restricted datasets

Every function that reads takes `headers` in its last argument, sent with each request. Pass the token the reader signed in with to read the datasets they may open:

```ts
const headers = { Authorization: `Bearer ${token}` }
const entries = await readCatalog(root, { headers })
const rows = await readRows(collection, { headers })
```

GeoService takes the same tokens on its catalog's files as on its openEO API, so an app signed in with the openEO JavaScript client can pass that client's token. An app on another origin has to send a token this way: GeoService does not accept cookies across origins. On GeoService's own pages, the browser's session is enough.

## Rasters

A raster is read from its Icechunk repository, named by the collection's `icechunk` asset. The library gives what drawing it needs; opening the repository and adding the layer is the app's part. With `icechunk-js` and `@carbonplan/zarr-layer`, as GeoService's map viewer draws it:

```ts
import { dimensionStates, rasterLayer, selectorOf } from '@dhis2/open-geo-service'

const dimensions = dimensionStates(collection['cube:dimensions'])
const { repository, branch, options, style } = rasterLayer(collection, dimensions)
const store = await IcechunkStore.open(repository, { branch })
const layer = new ZarrLayer({ id: 'raster', store, ...options })
map.addLayer(layer)
// When the reader moves a slider:
await layer.setSelector(selectorOf(dimensions))
```

| Function | What it gives |
| --- | --- |
| `rasterLayer(collection, states)` | The repository and branch to open, zarr-layer's options for the steps chosen, and the raster's style. |
| `rasterStyle(collection)` | The variable to draw, its colours and value range (or its classes, for a categorical raster), units, nodata and CRS, as the instance decided them. |
| `dimensionStates(collection['cube:dimensions'])` | Each non-spatial axis a reader steps through, with its steps, a slider or dropdown, and the step to start on. |
| `stepDisplay(state, index)` | How one step reads (`2026-03`, `1–4`). |
| `selectorOf(states)` | The Zarr selector that pins every axis to its chosen step. |
| `legendGradient(colormap)`, `formatLegendValue(value)` | A CSS gradient and the numbers for a legend. |

## Tables and feature collections

A table has no fixed schema: its collection's `table:columns` says what each column represents (a feature, a period, a value, a unit). The functions find columns by that meaning, never by name.

A table is drawn over the feature collection its rows report on, each feature coloured by its value. `tableMap` gives the controls a reader steps through (a period slider, a dropdown for each other choice) and, for the steps chosen, the values to colour by:

```ts
import { colorExpression, featureIdProperty, readCollection, readFeatureStyle, tableMap } from '@dhis2/open-geo-service'
import { readRows } from '@dhis2/open-geo-service/parquet'

const table = tableMap(collection, await readRows(collection))
// The feature collection it reports on, from the catalog (`readCatalog`), drawn with its own style.
const features = await readCollection(entries.find((e) => e.kind === 'vector' && e.id === table.collection).href)
const { sources, layers } = await readFeatureStyle(features)
// … add the sources and layers to the map, with the pmtiles protocol registered.
const { byFeature, colour, legend } = table.values(table.dimensions)
map.setPaintProperty('features-fill', 'fill-color', colorExpression(featureIdProperty(features), byFeature, colour, 'transparent'))
```

`readRows` comes from `@dhis2/open-geo-service/parquet`, so the Parquet reader loads only in apps or pages that read rows. Given the instance's address for the collection as `instanceHref`, it reads the instance's copy when a bucket's copy refuses.

| Function | What it gives |
| --- | --- |
| `readRows(collection, { instanceHref?, headers? })` | The rows of a collection's Parquet file, each period named as GeoService names it. |
| `parquetRows(bytes, collection)` | The same, from a file already fetched. |
| `tableMap(collection, rows, classNames?)` | A table's controls, and for the steps chosen its values by feature, their range over every period, their unit, a colour per value and a legend. |
| `readFeatureStyle(collection)` | A feature collection's published style, its tiles pointed at the collection's PMTiles archive. |
| `featureIdProperty(features)` | The tile property a feature collection's features are identified by. |
| `filterChoices`, `applyFilter` | The features and periods a table's rows hold, and the rows of the ones chosen. |
| `columnMeanings(collection)`, `represented(columns, meaning)` | The feature, period, value, unit and choice columns. |
| `periodsOf`, `choicesOf`, `onFirstCollection` | The periods and choices a table's rows hold, and the feature collection they report on. |
| `valuesByFeature`, `valueRange`, `valueUnit` | The values of one period and choice by feature, their range over every period, and their unit. |
| `colorExpression(idProperty, values, colour, fallback)` | A MapLibre expression colouring each feature by its value. |
| `classNames(rasters)`, `sourceRasters(collection)` | The class names of the categorical rasters a table was computed from, for `tableMap` to name a class by. |
| `hiddenColumns`, `columnOrder`, `heading` | Which columns a viewer shows by default, in what order, and their headings with units. |
| `geometryOf(row)`, `featureLabel(properties)` | A row's geometry and bounding box, and the name a feature reads as. |
| `toCsv(rows, names, label)`, `toGeoJson(rows, names)` | Rows as a CSV or GeoJSON file. |
| `periodLabel(day, periodType)` | A period's name from its first day (`2026-01`, `2026-W01`). |

## Dependencies

It depends on [hyparquet](https://github.com/hyparam/hyparquet) for Parquet and [chroma-js](https://gka.github.io/chroma.js/) for colour scales. MapLibre GL is an optional peer dependency, for the type of `colorExpression`'s result.
