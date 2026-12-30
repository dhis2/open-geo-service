# Python client

The `GeoService` client reads what an instance publishes into Python: its catalog of datasets, rasters as lazy xarray datasets, and tables and feature collections as pandas and GeoPandas frames. It also runs process graphs on the instance's openEO API.

It reads only the published catalog and the files the catalog names, so it works the same against an instance, a copy of its catalog in a bucket, another Portolan catalog, or a restricted dataset the reader may open. It reads as the [JavaScript library](javascript.md) does, with the same method names: both find a dataset's files by their media type and role, walk any catalog, and send a token only to the instance.

It is the base install of the `open-geo-service` package; reading data takes an extra:

```bash
pip install open-geo-service             # the catalog and openEO
pip install open-geo-service[xarray]     # + rasters as xarray
pip install open-geo-service[tables]     # + tables and feature collections as (Geo)DataFrames
```

It has the same version as Open Geo Service, so version 0.3.0 reads what an Open Geo Service 0.3.0 instance publishes.

## Reading data

<!-- fmt: off -->
```python
--8<-- "read.py:example"
```
<!-- fmt: on -->

A `GeoService` is made from an address: the instance's (`https://example.org/geoservice`) or a catalog's, such as a copy in a bucket or another Portolan catalog. Without one, it takes `GEOSERVICE_BASE_URL`, else `http://127.0.0.1:9000`. It sends the headers it is given with every request to its address's origin, never to another host the catalog names ([Restricted datasets](#restricted-datasets)). A document or file the server refuses raises `httpx.HTTPStatusError` with the server's reason: 401 or 403 for a restricted dataset the reader may not open.

A dataset is given by its id, its entry in `datasets()`, or its collection, as `dataset` returns it.

| Method | What it gives |
| --- | --- |
| `datasets()` | Every dataset in the catalog and the catalogs under it: its `id`, `title`, collection address `href` and `kind` (`raster`, `vector` or `table`). A collection's kind is the one its catalog names, as an instance's catalogs do, else told from its files: an Icechunk repository is a raster; a Parquet file whose collection lists its columns but no geometry is a table, even though a table describes its key columns as a data cube's dimensions; any other data cube is a raster, even with a Parquet file beside it; and any other Parquet file is features. |
| `dataset(id)` | One dataset's STAC collection, found by its id. |
| `collection(href)` | A STAC collection by its address, such as a dataset's `href`, with its files' addresses made absolute. |
| `open_dataset(dataset)` | A raster as a lazy xarray `Dataset`, from its Icechunk repository, at the version the instance serves ([Rasters](#rasters)). |
| `tables(dataset)` | The tables computed from a dataset, such as a raster's values per org unit, by its `source_for` links. A table the reader may not open is left out. |
| `variants(dataset)` | A dataset and its [variants](../plugins/rasters.md#variants), the same variable at another period or with another statistic, by its `related` links, in order of title. Each has its `title`, `period` (the time step, such as `P1D`), `statistic` (the CF cell method over time, such as `maximum`) and `collection`. A variant the reader may not open is left out; a dataset without variants is the only one. |
| `rows(dataset)` | A table's or feature collection's rows as a pandas `DataFrame`, with each period's name as `period` (`2026-01`, `2026-W01`), as Open Geo Service names it. |
| `features(dataset)` | A feature collection's features as a GeoPandas `GeoDataFrame`, in the reference system its file declares. |
| `processes()` | The openEO processes the instance offers. |
| `workflows()` | The workflows stored on the instance, as openEO process graphs. |
| `execute(process_graph)` | Runs a process graph and returns its result: a dict for JSON, else the file's bytes, or the path it was written to ([openEO](#openeo)). |
| `set_headers(headers)` | Replaces the headers sent with every request, such as when a token is renewed. |
| `headers_for(url)` | The headers to send with a request to `url`: those given when it is on the address's origin, else none. |

## Restricted datasets

Give the `GeoService` the token the reader signed in with, to read the datasets they may open:

<!-- fmt: off -->
```python
--8<-- "token.py:example"
```
<!-- fmt: on -->

The token goes only to the address's origin: a public file the catalog names on a bucket is read without it. Open Geo Service takes the same tokens on its catalog's files as on its openEO API, so a token from the openEO Python client can be passed.

## Tables and feature collections

A table has no fixed schema: its collection lists its columns in `table:columns`, and its data cube fields say what each represents: the feature and period columns are dimensions in `cube:dimensions`, the values are data variables in `cube:variables`. A table reports on the features of a feature collection, by their id:

<!-- fmt: off -->
```python
--8<-- "table.py:example"
```
<!-- fmt: on -->

## Rasters

`open_dataset` opens a raster's Icechunk repository lazily: nothing is read until a value is asked for, and then only the chunks holding it.

<!-- fmt: off -->
```python
--8<-- "raster.py:example"
```
<!-- fmt: on -->

A raster has `x` and `y` axes and a data variable named after its variable (`precip` for CHIRPS, `t2m` for ERA5-Land temperature). A time series also has a `t` axis; a raster with no time axis, such as elevation, does not.

## openEO

`execute` runs a process graph on the instance and waits for its result, as openEO's `POST /result` does: a DHIS2 `dataValueSet` comes back as a dict, a CSV or GeoTIFF as bytes. To build process graphs, use the [openEO Python client](https://open-eo.github.io/openeo-python-client/) and pass its `flat_graph()`; see [openEO](../analysis/openeo.md).
