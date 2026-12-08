# User Guide

This guide shows how to discover and access data from a running Open Geo Service instance. It assumes the API is running locally at `http://127.0.0.1:9000` and that at least one dataset has been ingested and published.

For configuring a new instance for your country, see the [instance guide](instance_guide.md). To browse datasets visually instead of through code, use the built-in [map viewer](app.md#the-map-viewer-appmap). For the full ingestion and sync API reference, see [managed_data_api_guide.md](managed_data_api_guide.md).

## Discovering datasets

The STAC catalog is the starting point for data discovery. It is titled with the instance's name and lists every published dataset as a STAC Collection: rasters as GeoZarr stores, vector datasets as GeoParquet.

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
      "href": "./chirps3_precipitation_daily.icechunk/",
      "type": "application/vnd.zarr+icechunk",
      "xarray:open_kwargs": { "zarr_format": 3, "consolidated": false }
    }
  }
}
```

The Python client below opens it; so do the Icechunk libraries in Python and JavaScript.

## The Python client

`open_geo_service` ships a lightweight `GeoService` client. The base install
needs only `httpx` and `pystac`; opening datasets as xarray adds the `xarray` extra:

```bash
pip install open-geo-service            # client only — talk to an instance over HTTP
pip install open-geo-service[xarray]    # + open published datasets as xarray
```

```python
from open_geo_service import GeoService

service = GeoService("http://127.0.0.1:9000")

# Discover published datasets (STAC catalog)
for link in service.datasets():
    print(link["id"], "—", link["title"])

# List the processes and reusable workflows the instance exposes
service.processes()  # standard openEO processes
service.workflows()  # stored workflows / UDPs (e.g. aggregate_to_dhis2_json)

# Run a process graph synchronously. JSON results (e.g. a DHIS2 dataValueSet) come
# back as a dict; file results (CSV, GeoJSON, GeoTIFF) come back as bytes.
data_value_set = service.execute(
    {
        "agg": {
            "process_id": "aggregate_to_dhis2_json",
            "arguments": {
                "dataset_id": "era5land_temperature_monthly",
                "temporal_extent": ["2025-01-01", "2025-12-31"],
                "geometries": {"type": "FeatureCollection", "features": [...]},  # your org units
                "export": "temperature-monthly",  # the id of a pipeline that delivers to DHIS2
                "method": "mean",
            },
            "result": True,
        }
    }
)
```

## Opening a dataset with xarray

`open_dataset` opens the Icechunk repository advertised in the dataset's STAC collection and returns a lazy `xarray.Dataset` (requires the `xarray` extra):

```python
from open_geo_service import GeoService

service = GeoService("http://127.0.0.1:9000")

datasets = service.datasets()
ds = service.open_dataset(datasets[0]["id"])  # open whichever dataset is published first
print(ds)
```

A dataset that needs sign-in opens with a token: an API token's secret or an OpenID Connect
access token. Where the instance issues credentials for its bucket, the client reads the data
from there rather than through the instance:

```python
service = GeoService("https://geoservice.example.org", token=os.environ["GEOSERVICE_TOKEN"])
ds = service.open_dataset("rasters/household_survey")
```

The `base_url` defaults to the `GEOSERVICE_BASE_URL` environment variable (falling back to `http://127.0.0.1:9000`), so module-level functions work without any argument when the env var is set:

```python
from open_geo_service.client import list_datasets, open_dataset  # reads GEOSERVICE_BASE_URL

dataset_id = list_datasets()[0]["id"]
ds = open_dataset(dataset_id)
```

Each dataset has a `t` dimension (time), `x` and `y` spatial dimensions, and a data variable matching the variable (e.g. `precip` for CHIRPS, `t2m` for ERA5-Land temperature).

Select the first time step:

```python
snapshot = ds.isel(t=0)
print(snapshot)
```

Select a spatial point by sampling the centre of the domain:

```python
variable = list(ds.data_vars)[0]  # precip, t2m, tp, or pop_total depending on the dataset
centre_y = ds.y.mean().item()
centre_x = ds.x.mean().item()
point = ds.sel(y=centre_y, x=centre_x, method="nearest")
print(point[variable].values)
```

Compute the spatial mean over the first 10 time steps (slicing first avoids reading the full dataset over HTTP):

```python
spatial_mean = ds[variable].isel(t=slice(10)).mean(dim=["y", "x"])
print(spatial_mean.to_dataframe())
```

## What's next

- **Process data** — run temporal aggregations, spatial filters, and custom calculations via openEO process graphs. See [openeo.md](openeo.md) and [`examples/openeo_process_graph.py`](https://github.com/dhis2/open-geo-service/blob/main/examples/openeo_process_graph.py).
- **Built-in datasets** — coverage, units, and sync behaviour of each source. See [built_in_datasets.md](built_in_datasets.md).
- **Discovery scripts** — [`examples/stac_discover_and_open.py`](https://github.com/dhis2/open-geo-service/blob/main/examples/stac_discover_and_open.py) and [`examples/zarr_direct_access.py`](https://github.com/dhis2/open-geo-service/blob/main/examples/zarr_direct_access.py).
- **Admin API** — ingestion, sync, and publication reference. See [managed_data_api_guide.md](managed_data_api_guide.md).
