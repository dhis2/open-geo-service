# Accessing data

This guide shows how to discover and access data from a running Open Geo Service instance. It assumes the API is running locally at `http://127.0.0.1:9000` and that at least one dataset has been ingested and published.

For configuring a new instance for your country, see the [instance guide](../setup/instance-guide.md). To browse datasets visually instead of through code, use the built-in [map viewer](web-interface.md#the-map-viewer-appmap). For the full ingestion and sync API reference, see the [API reference](../reference/api.md).

## Discovering datasets

The STAC catalog is the starting point for data discovery. It is titled with the instance's name and lists every published dataset as a STAC Collection: rasters as GeoZarr stores in Icechunk repositories, feature collections as GeoParquet, and tables as Parquet.

```bash
curl -s http://127.0.0.1:9000/stac/catalog.json | jq
```

Each entry in `links` with `"rel": "child"` points to a sub-catalog of one kind of dataset: `rasters`, `vectors` or `tables`. Each child of a sub-catalog is one dataset collection. Use the `href`s to fetch them:

```bash
curl -s http://127.0.0.1:9000/stac/rasters/catalog.json | jq
# Replace {dataset_id} with any id from the sub-catalog above, e.g. chirps3_precipitation_daily
curl -s http://127.0.0.1:9000/stac/rasters/{dataset_id}/collection.json | jq
```

A raster collection's `assets.icechunk` links the dataset's Icechunk repository, relative to the
collection, with everything needed to open it:

```json
{
  "assets": {
    "icechunk": {
      "href": "./data.icechunk/",
      "type": "application/vnd.zarr+icechunk",
      "xarray:open_kwargs": { "zarr_format": 3, "consolidated": false }
    }
  }
}
```

Any Icechunk library opens it, in Python or JavaScript.

## Clients

Two clients read the catalog and the files it names, the same way and with the same method names:

- The [Python client](python.md): rasters as xarray, tables and feature collections as pandas and GeoPandas frames, and process graphs run on the instance.
- The [JavaScript library](javascript.md): rows, features and raster values in a web app, and what drawing them on a map takes.

## What's next

- **Process data** — run temporal aggregations, spatial filters, and custom calculations via openEO process graphs. See [openeo.md](../analysis/openeo.md) and [`examples/openeo_process_graph.py`](https://github.com/dhis2/open-geo-service/blob/main/examples/openeo_process_graph.py).
- **Built-in data sources** — coverage, units, and sync behaviour of each source. See [Built-in data sources](../datasets/sources/index.md).
- **Discovery scripts** — [`examples/stac_discover_and_open.py`](https://github.com/dhis2/open-geo-service/blob/main/examples/stac_discover_and_open.py) and [`examples/zarr_direct_access.py`](https://github.com/dhis2/open-geo-service/blob/main/examples/zarr_direct_access.py).
- **Admin API** — ingestion, sync, and publication reference. See the [API reference](../reference/api.md).
