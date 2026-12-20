# JavaScript library

`open-geo-service` reads what an instance publishes, in the browser: its STAC catalog, its tables and feature collections, and what drawing its rasters and tables on a map takes. Open Geo Service's own map viewer is built on it, and other web apps can use it to show the same data the same way.

It reads only the published catalog and the files the catalog names, so it works the same against an instance, a copy of its catalog in a bucket, or a restricted dataset the signed-in reader may open. It calls no other API route, holds no UI components, and leaves drawing to the app: it gives MapLibre styles and expressions and zarr-layer options, not layers.

The library is not on npm yet. It lives in the `app/packages/open-geo-service` folder of the repository, as an npm workspace of the web app, and is published once a second app uses it. Its functions may change until then.

## Start here

```ts
--8<-- "read.ts:example"
```

| Function | What it gives |
| --- | --- |
| `readCatalog(address)` | Every published dataset: its id, title, collection address and kind (`raster`, `vector` or `table`). `address` is the instance's (`https://example.org/geoservice`) or a catalog's, such as a copy in a bucket. |
| `readDataset(address, id)` | One dataset's STAC collection, found by its id, with its files' addresses made absolute. |
| `readFeatures(collection)` | A feature collection's features as GeoJSON, each with its bounding box as `bbox`. |
| `readRows(collection)` | A table's or feature collection's rows, each period named as Open Geo Service names it. |
| `rasterLayer(collection, states)` | What drawing a raster takes: its repository, and zarr-layer's options for the steps chosen ([Rasters](#rasters)). |
| `readFeatureStyle(collection)` | A feature collection's published MapLibre style, its tiles pointed at the collection's PMTiles archive. |
| `tableMap(collection, rows)` | A table on a map: its controls, and for the steps chosen each feature's value, colour and a legend ([Tables on a map](#tables-on-a-map)). |

`readRows` and `readFeatures` come from `open-geo-service/parquet`, so the Parquet reader loads only in apps or pages that read rows. A document or file the server refuses throws `ReadError`, whose `status` is the HTTP status: 401 or 403 for a restricted dataset the reader may not open.

It reads what is stored and computes nothing. A raster's value at a point, a time series or a statistic over an area comes from the instance's [openEO API](../analysis/openeo.md), for which there is the [openEO JavaScript client](https://openeo.org/documentation/1.0/javascript/): it lists collections and processes, builds process graphs and runs them as jobs. The two meet at the catalog: a result published as a dataset is read and drawn with this library like any other, and a collection from the openEO client is the same STAC document `readDataset` gives.

## Restricted datasets

Every function that reads takes `headers` in its last argument, sent with each request. Pass the token the reader signed in with to read the datasets they may open:

```ts
--8<-- "token.ts:example"
```

Open Geo Service takes the same tokens on its catalog's files as on its openEO API, so an app signed in with the openEO JavaScript client can pass that client's token. An app on another origin has to send a token this way: Open Geo Service does not accept cookies across origins. On Open Geo Service's own pages, the browser's session is enough. A raster's repository is opened by the app, so it passes the token to icechunk-js itself, as the example under [Rasters](#rasters) shows.

## Rasters

A raster is read from its Icechunk repository, named by the collection's `icechunk` asset. `rasterLayer` gives what drawing it takes; opening the repository and adding the layer is the app's part. With icechunk-js and `@carbonplan/zarr-layer`, as Open Geo Service's map viewer draws it:

```ts
--8<-- "raster.ts:example"
```

## Tables on a map

A table has no fixed schema: its collection's `table:columns` says what each column represents (a feature, a period, a value, a unit), and the functions find columns by that meaning, never by name. A table is drawn over the feature collection its rows report on, each feature coloured by its value:

```ts
--8<-- "table-map.ts:example"
```

`tableMap` gives the controls a reader steps through as `dimensions`: a period slider opening on the latest period (none for a table with no period), and a dropdown for each other choice the rows hold, such as the value column or a class. Pass them, with the steps chosen, to `values`.

## Building a viewer

The functions the ones above are built from, for an app that shows more than they do, as Open Geo Service's map viewer does.

| Function | What it gives |
| --- | --- |
| `readCollection(href)`, `withAbsoluteHrefs(collection, url)` | A STAC collection by its address, or one already fetched, with its assets' and links' addresses made absolute. |
| `isMappableTable(href)` | Whether a table's rows can be drawn on a map: each names a feature, a period and a value. |
| `collectionIdFromHref(href)` | A dataset's id from its collection's address. |
| `sourceOf`, `licenceOf` | Who made the data, and the licence it may be used under. |
| `isInstanceFile(fileHref, href)` | Whether a file is the instance's copy rather than a bucket's. `readRows` takes the instance's address for a collection as `instanceHref`, and reads the instance's copy when a bucket's copy refuses. |
| `rasterStyle(collection)` | A raster's variable, colours and value range (or its classes, for a categorical raster), units, nodata and CRS, as the instance decided them. |
| `dimensionStates(collection['cube:dimensions'])` | Each non-spatial axis a reader steps through, with its steps, a slider or dropdown, and the step to start on. |
| `stepDisplay(state, index)` | How one step reads (`2026-03`, `1–4`). |
| `selectorOf(states)` | The Zarr selector that pins every axis to its chosen step. |
| `legendGradient(colormap)`, `formatLegendValue(value)` | A CSS gradient and the numbers for a legend. |
| `featureIdProperty(features)` | The tile property a feature collection's features are identified by. |
| `featureLabel(properties)` | The name a feature reads as. |
| `classNames(rasters)`, `sourceRasters(collection)` | The class names of the categorical rasters a table was computed from, for `tableMap` to name a class by. |
| `colorExpression(idProperty, values, colour, fallback)` | A MapLibre expression colouring each feature by its value. |
| `columnMeanings(collection)`, `represented(columns, meaning)` | A table's feature, period, value, unit and choice columns. |
| `periodsOf`, `choicesOf`, `onFirstCollection` | The periods and choices a table's rows hold, and the feature collection they report on. |
| `valuesByFeature`, `valueRange`, `valueUnit` | The values of one period and choice by feature, their range over every period, and their unit. |
| `periodLabel(day, periodType)` | A period's name from its first day (`2026-01`, `2026-W01`). |
| `hiddenColumns`, `columnOrder`, `heading` | Which columns a viewer shows by default, in what order, and their headings with units. |
| `filterChoices`, `applyFilter` | The features and periods a table's rows hold, and the rows of the ones chosen. |
| `geometryOf(row)` | A row's geometry and bounding box. |
| `featureCollection(rows, names)`, `toGeoJson(rows, names)`, `toCsv(rows, names, label)` | Rows as GeoJSON, or as the text of a GeoJSON or CSV file, with the columns named. |
| `parquetRows(bytes, collection)` | Rows from a Parquet file already fetched. |

## Dependencies

It depends on [hyparquet](https://github.com/hyparam/hyparquet) for Parquet and [chroma-js](https://gka.github.io/chroma.js/) for colour scales. MapLibre GL is an optional peer dependency, for the type of `colorExpression`'s result.
