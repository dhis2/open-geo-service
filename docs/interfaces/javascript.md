# JavaScript library

`open-geo-service` reads what an instance publishes, in the browser: its STAC catalog, its tables and feature collections, and what drawing its rasters and tables on a map takes. Open Geo Service's own map viewer is built on it, and other web apps can use it to show the same data the same way.

It reads only the published catalog and the files the catalog names, so it works the same against an instance, a copy of its catalog in a bucket, or a restricted dataset the signed-in reader may open. It calls no other API route, holds no UI components, and leaves drawing to the app, with any map library: it gives GeoJSON, colours, legends and where the data is, not layers. What MapLibre GL needs in its own shapes is in a separate entry, `open-geo-service/maplibre`.

The library is not on npm yet. It lives in the `app/packages/open-geo-service` folder of the repository, as an npm workspace of the web app, and is published once a second app uses it. Its functions may change until then.

It reads what is stored and computes nothing. A raster's value at a point, a time series or a statistic over an area comes from the instance's [openEO API](../analysis/openeo.md), for which there is the [openEO JavaScript client](https://openeo.org/documentation/1.0/javascript/): it lists collections and processes, builds process graphs and runs them as jobs. The two meet at the catalog: a result published as a dataset is read and drawn with this library like any other, and a collection from the openEO client is the same STAC document `readDataset` gives.

## Functions

```ts
--8<-- "read.ts:example"
```

| Function | Import from | What it gives |
| --- | --- | --- |
| `applyFilter(rows, columns, filter)` | `open-geo-service` | The rows of the feature and period chosen; every row where none is chosen. |
| `choicesOf(rows, meanings)` | `open-geo-service` | The choices a table's rows hold besides feature and period, such as its value columns or a class. |
| `classColormap(classes, colours)` | `open-geo-service` | A colormap and value range that give each class code of a categorical raster its own colour. |
| `classNames(rasters)` | `open-geo-service` | The class names of categorical rasters, by code. |
| `collectionIdFromHref(href)` | `open-geo-service` | A dataset's id from its collection's address. |
| `colorExpression(idProperty, values, color, fallback)` | `open-geo-service/maplibre` | A MapLibre expression giving each feature the colour of its value. |
| `columnMeanings(collection)` | `open-geo-service` | A table's feature, period, value, unit and choice columns, found by what `table:columns` says they represent. |
| `columnOrder(row, columns)` | `open-geo-service` | A row's columns in their display order. |
| `dimensionStates(dimensions)` | `open-geo-service` | Each non-spatial axis of a collection's `cube:dimensions`, with its steps, whether it is a slider or a dropdown, and the step to start on. |
| `featureCollection(rows, names)` | `open-geo-service` | Rows as a GeoJSON feature collection, with the columns named. |
| `featureIdProperty(features)` | `open-geo-service` | The property a feature collection's features are identified by, in its tiles and its GeoParquet file. |
| `featureLabel(properties)` | `open-geo-service` | The name a feature reads as. |
| `featureTiles(features)` | `open-geo-service` | The address of a feature collection's vector tiles, a PMTiles archive. |
| `filterChoices(rows, columns, byFeature)` | `open-geo-service` | The features and periods the rows hold. |
| `formatLegendValue(value)` | `open-geo-service` | A number written for a legend. |
| `geometryOf(row)` | `open-geo-service` | A row's geometry and bounding box. |
| `heading(name, columns)` | `open-geo-service` | A column's heading: its name, and its unit where the collection declares one. |
| `hiddenColumns(rows, columns)` | `open-geo-service` | The columns hidden by default: those the collection marks hidden, and those that tell no row from another. |
| `isInstanceFile(fileHref, href)` | `open-geo-service` | Whether a file is the instance's copy rather than a bucket's. |
| `isMappable(meanings)` | `open-geo-service` | Whether rows with these column meanings can be drawn on a map: each names a feature and a value. |
| `isMappableTable(href)` | `open-geo-service` | The same for a table, read by its collection's address. |
| `legendGradient(colormap)` | `open-geo-service` | A CSS gradient of a colormap. |
| `licenceOf(collection)` | `open-geo-service` | The licence the data may be used under, with its address. |
| `onFirstCollection(rows, meanings)` | `open-geo-service` | The feature collection the rows report on, and its rows. |
| `parquetRows(bytes, collection)` | `open-geo-service/parquet` | Rows from a Parquet file already fetched. |
| `periodLabel(day, periodType)` | `open-geo-service` | A period's name from its first day (`2026-01`, `2026-W01`), as Open Geo Service names it. |
| `periodsOf(rows, meanings)` | `open-geo-service` | The periods the rows hold, in order, with their names. |
| `rasterSource(collection)` | `open-geo-service` | Where a raster's data is: its Icechunk repository and the branch to read. |
| `rasterStyle(collection)` | `open-geo-service` | A raster's variable, colours, value range, nodata and CRS. |
| `readCatalog(address)` | `open-geo-service` | Every published dataset: its id, title, collection address and kind (`raster`, `vector` or `table`). `address` is the instance's (`https://example.org/geoservice`) or a catalog's, such as a copy in a bucket. |
| `readCollection(href)` | `open-geo-service` | A STAC collection by its address, with its files' addresses made absolute. |
| `readDataset(address, id)` | `open-geo-service` | One dataset's STAC collection, found by its id, with its files' addresses made absolute. |
| `readFeatures(collection)` | `open-geo-service/parquet` | A feature collection's features as GeoJSON, each with its bounding box as `bbox`. |
| `readFeatureStyle(collection)` | `open-geo-service/maplibre` | A feature collection's published MapLibre style, with the attribution its licence requires, its tiles pointed at the collection's PMTiles archive. |
| `readRows(collection)` | `open-geo-service/parquet` | A table's or feature collection's rows, each period named as Open Geo Service names it. Given the instance's address for the collection as `instanceHref`, it reads the instance's copy when a bucket's copy refuses. |
| `represented(columns, meaning)` | `open-geo-service` | The name of the column that represents a meaning, such as `feature_id`. |
| `selectorOf(states)` | `open-geo-service/maplibre` | `@carbonplan/zarr-layer`'s selector for the steps chosen. |
| `sourceOf(collection)` | `open-geo-service` | Who made the data. |
| `sourceRasters(collection)` | `open-geo-service` | The rasters a table was computed from. |
| `stepDisplay(state, index)` | `open-geo-service` | How one step of an axis reads (`2026-03`, `1–4`). |
| `stepIndices(states)` | `open-geo-service` | The step chosen on each axis, by index. |
| `tableStyle(collection, rows)` | `open-geo-service` | How to draw a table over its features: the choices its rows hold, as `dimensions`, and for the steps chosen each feature's value and colour, the value range, unit and a legend. |
| `toCsv(rows, names, label)` | `open-geo-service` | Rows as the text of a CSV file. |
| `toGeoJson(rows, names)` | `open-geo-service` | Rows as the text of a GeoJSON file. |
| `valueRange(rows, selection)` | `open-geo-service` | The range of a value over every period. |
| `valuesByFeature(rows, meanings, selection)` | `open-geo-service` | The values of one period and choice, by feature id. |
| `valueScale(colours, range)` | `open-geo-service` | A continuous colour scale over a value range (chroma-js). |
| `valueUnit(collection, rows, meanings, value)` | `open-geo-service` | A value column's unit. |
| `withAbsoluteHrefs(collection, url)` | `open-geo-service` | A collection already fetched, with its files' and links' addresses made absolute. |
| `zarrLayerOptions(collection, states)` | `open-geo-service/maplibre` | `@carbonplan/zarr-layer`'s options for a raster at the steps chosen. |

The package has three entries. `open-geo-service/parquet` holds the Parquet reader, so it loads only in apps or pages that read rows; `open-geo-service/maplibre` holds what MapLibre GL takes in its own shapes. Every function that reads also takes `headers` in its last argument ([Restricted datasets](#restricted-datasets)). A document or file the server refuses throws `ReadError`, whose `status` is the HTTP status: 401 or 403 for a restricted dataset the reader may not open.

## Restricted datasets

Every function that reads takes `headers` in its last argument, sent with each request. Pass the token the reader signed in with to read the datasets they may open:

```ts
--8<-- "token.ts:example"
```

Open Geo Service takes the same tokens on its catalog's files as on its openEO API, so an app signed in with the openEO JavaScript client can pass that client's token. An app on another origin has to send a token this way: Open Geo Service does not accept cookies across origins. On Open Geo Service's own pages, the browser's session is enough. A raster's repository is opened by the app, so it passes the token to its Zarr reader itself, as the example under [Rasters](#rasters) shows for icechunk-js.

## Tables on a map

A table has no fixed schema: its collection's `table:columns` says what each column represents (a feature, a period, a value, a unit), and the functions find columns by that meaning, never by name. A table is drawn over the feature collection its rows report on, each feature coloured by its value. With any map library:

```ts
--8<-- "table-features.ts:example"
```

`tableStyle` gives the controls a reader steps through as `dimensions`: a period slider opening on the latest period (none for a table with no period), and a dropdown for each other choice the rows hold, such as the value column or a class. Pass them, with the steps chosen, to `values`, which gives each feature's colour (`colourOf`), its value (`byFeature`) and a legend. A large feature collection draws faster from its vector tiles, a PMTiles archive (`featureTiles`), which MapLibre GL, deck.gl and OpenLayers can read.

## Rasters

A raster is read from its Icechunk repository: `rasterSource` gives its address and the branch to read, which an Icechunk reader opens, such as icechunk-js, whose store zarrita and other Zarr libraries read. `rasterStyle` gives how the instance colours it, `dimensionStates` its non-spatial axes such as time, and `stepIndices` the step chosen on each axis, by index, which picks the 2-D slice to draw.

## With MapLibre GL

`open-geo-service/maplibre` gives what MapLibre GL takes in its own shapes: an expression to colour features by, a feature collection's published style, and the options of `@carbonplan/zarr-layer`, a MapLibre custom layer that draws a raster on the GPU. Open Geo Service's map viewer draws with these.

A table over its features:

```ts
--8<-- "table-map.ts:example"
```

A raster, with icechunk-js and zarr-layer:

```ts
--8<-- "raster.ts:example"
```

## Dependencies

It depends on [hyparquet](https://github.com/hyparam/hyparquet) for Parquet and [chroma-js](https://gka.github.io/chroma.js/) for colour scales. MapLibre GL is an optional peer dependency, for the types of `open-geo-service/maplibre`; the rest of the package does not use it.
