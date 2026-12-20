# JavaScript library

`open-geo-service` reads what an instance publishes, in the browser: its STAC catalog, its tables and feature collections, and what drawing its rasters and tables on a map takes. Open Geo Service's own map viewer is built on it, and other web apps can use it to show the same data the same way.

It reads only the published catalog and the files the catalog names, so it works the same against an instance, a copy of its catalog in a bucket, or a restricted dataset the signed-in reader may open. It calls no other API route, holds no UI components, and leaves drawing to the app, with any map library: it gives GeoJSON, colours, legends and where the data is, not layers. What MapLibre GL needs in its own shapes is in a separate entry, `open-geo-service/maplibre`.

The library is not on npm yet. It lives in the `app/packages/open-geo-service` folder of the repository, as an npm workspace of the web app, and is published once a second app uses it. Its functions may change until then.

It reads what is stored and computes nothing. A raster's value at a point, a time series or a statistic over an area comes from the instance's [openEO API](../analysis/openeo.md), for which there is the [openEO JavaScript client](https://openeo.org/documentation/1.0/javascript/): it lists collections and processes, builds process graphs and runs them as jobs. The two meet at the catalog: a result published as a dataset is read and drawn with this library like any other, and a collection from the openEO client is the same STAC document `readDataset` gives.

## Functions

```ts
--8<-- "read.ts:example"
```

Every function that reads takes `headers` in its last argument ([Restricted datasets](#restricted-datasets)). A document or file the server refuses throws `ReadError`, whose `status` is the HTTP status: 401 or 403 for a restricted dataset the reader may not open.

### open-geo-service

| Function | What it gives |
| --- | --- |
| `applyFilter(rows, columns, filter)` | The rows of the feature and period chosen; every row where none is chosen. |
| `choicesOf(rows, meanings)` | The choices a table's rows hold besides feature and period, such as its value columns or a class. |
| `classColormap(classes, colours)` | A colormap and value range that give each class code of a categorical raster its own colour. |
| `classNames(rasters)` | The class names of categorical rasters, by code. |
| `collectionIdFromHref(href)` | A dataset's id from its collection's address. |
| `columnMeanings(collection)` | A table's feature, period, value, unit and choice columns, found by what `table:columns` says they represent. |
| `columnOrder(row, columns)` | A row's columns in their display order. |
| `dimensionStates(dimensions)` | Each non-spatial axis of a collection's `cube:dimensions`, with its steps, whether it is a slider or a dropdown, and the step to start on. |
| `featureCollection(rows, names)` | Rows as a GeoJSON feature collection, with the columns named. |
| `featureIdProperty(features)` | The property a feature collection's features are identified by, in its tiles and its GeoParquet file. |
| `featureLabel(properties)` | The name a feature reads as. |
| `featureTiles(features)` | The address of a feature collection's vector tiles, a PMTiles archive. |
| `filterChoices(rows, columns, byFeature)` | The features and periods the rows hold. |
| `formatLegendValue(value)` | A number written for a legend. |
| `geometryOf(row)` | A row's geometry and bounding box. |
| `heading(name, columns)` | A column's heading: its name, and its unit where the collection declares one. |
| `hiddenColumns(rows, columns)` | The columns hidden by default: those the collection marks hidden, and those that tell no row from another. |
| `isInstanceFile(fileHref, href)` | Whether a file is the instance's copy rather than a bucket's. |
| `isMappable(meanings)` | Whether rows with these column meanings can be drawn on a map: each names a feature and a value. |
| `isMappableTable(href)` | The same for a table, read by its collection's address. |
| `legendGradient(colormap)` | A CSS gradient of a colormap. |
| `licenceOf(collection)` | The licence the data may be used under, with its address. |
| `onFirstCollection(rows, meanings)` | The feature collection the rows report on, and its rows. |
| `periodLabel(day, periodType)` | A period's name from its first day (`2026-01`, `2026-W01`), as Open Geo Service names it. |
| `periodsOf(rows, meanings)` | The periods the rows hold, in order, with their names. |
| `rasterSource(collection)` | Where a raster's data is: its Icechunk repository and the branch to read. |
| `rasterStyle(collection)` | A raster's variable, colours, value range, nodata and CRS. |
| `readCatalog(address)` | Every published dataset: its id, title, collection address and kind (`raster`, `vector` or `table`). `address` is the instance's (`https://example.org/geoservice`) or a catalog's, such as a copy in a bucket. |
| `readCollection(href)` | A STAC collection by its address, with its files' addresses made absolute. |
| `readDataset(address, id)` | One dataset's STAC collection, found by its id, with its files' addresses made absolute. |
| `represented(columns, meaning)` | The name of the column that represents a meaning, such as `feature_id`. |
| `sourceOf(collection)` | Who made the data. |
| `sourceRasters(collection)` | The rasters a table was computed from. |
| `stepDisplay(state, index)` | How one step of an axis reads (`2026-03`, `1–4`). |
| `stepIndices(states)` | The step chosen on each axis, by index. |
| `tableStyle(collection, rows)` | How to draw a table over its features: the choices its rows hold, as `dimensions`, and for the steps chosen each feature's value and colour, the value range, unit and a legend. |
| `toCsv(rows, names, label)` | Rows as the text of a CSV file. |
| `toGeoJson(rows, names)` | Rows as the text of a GeoJSON file. |
| `valueRange(rows, selection)` | The range of a value over every period. |
| `valuesByFeature(rows, meanings, selection)` | The values of one period and choice, by feature id. |
| `valueScale(colours, range)` | A continuous colour scale over a value range (chroma-js). |
| `valueUnit(collection, rows, meanings, value)` | A value column's unit. |
| `withAbsoluteHrefs(collection, url)` | A collection already fetched, with its files' and links' addresses made absolute. |

### open-geo-service/parquet

The Parquet reader, in its own entry so it loads only in apps or pages that read rows.

| Function | What it gives |
| --- | --- |
| `parquetRows(bytes, collection)` | Rows from a Parquet file already fetched. |
| `readFeatures(collection)` | A feature collection's features as GeoJSON, each with its bounding box as `bbox`. |
| `readRows(collection)` | A table's or feature collection's rows, each period named as Open Geo Service names it. Given the instance's address for the collection as `instanceHref`, it reads the instance's copy when a bucket's copy refuses. |

### open-geo-service/maplibre

What MapLibre GL takes in its own shapes ([With MapLibre GL](#with-maplibre-gl)).

| Function | What it gives |
| --- | --- |
| `colorExpression(idProperty, values, color, fallback)` | A MapLibre expression giving each feature the colour of its value. |
| `readFeatureStyle(collection)` | A feature collection's published MapLibre style, with the attribution its licence requires, its tiles pointed at the collection's PMTiles archive. |
| `selectorOf(states)` | `@carbonplan/zarr-layer`'s selector for the steps chosen. |
| `zarrLayerOptions(collection, states)` | `@carbonplan/zarr-layer`'s options for a raster at the steps chosen. |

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
