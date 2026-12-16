# Project overview

## Why it exists

Climate change and extreme weather threaten health and livelihoods in low- and middle-income
countries, but the data needed to analyse those threats is spread across many providers, each
with its own API, file format and access rules. Bringing it into the systems where decisions are
made takes specialised work for every source.

Open Geo Service is an open-source service that does that work once. It fetches climate, earth
observation and population data for a country, keeps it current, stores it in open formats, and
delivers it to the tools people already use. It is developed by the HISP Centre at the University
of Oslo with HISP groups in the countries that use it, alongside DHIS2 and the Chap Modelling
Platform, but it runs on its own and can serve any sector that needs harmonised climate and
environmental data: health, agriculture, land management and others.

Countries keep control of their data. An instance runs on a laptop, a national server or a cloud
of the country's choosing, with no dependency on proprietary services, and every dataset is
stored in open formats that other tools read without it.

## What it does

- **Fetches data** from upstream data sources for the instance's area and a time range, and
  **keeps it current** on a schedule, adding only the periods that are new. The built-in data
  sources are listed in [Built-in data sources](../datasets/sources/index.md); an instance can add its
  own through plugins ([Extend Open Geo Service](../plugins/index.md)).
- **Analyses it** with processes and workflows, run on demand through [openEO](../analysis/openeo.md), or to
  make [derived datasets](../datasets/derived-datasets.md) such as an anomaly or a climate normal.
- **Delivers results** through [pipelines](../automation/pipelines.md): values per area, sent to DHIS2, Chap or
  other systems through an export.
- **Publishes it** in a [catalog](../interfaces/stac-catalog.md) that any STAC tool reads, and serves the data to
  Python, GIS tools, the built-in [web interface](../interfaces/web-interface.md) and AI assistants ([MCP](../interfaces/mcp.md)).

## Data kinds

| Kind | Stored as | Examples |
| --- | --- | --- |
| Rasters | Zarr v3 stores with GeoZarr metadata, each an Icechunk repository; multiscale pyramids for large grids | rainfall, temperature, population, land cover |
| Feature collections | GeoParquet, with PMTiles for maps | administrative boundaries, facilities |
| Tables | Parquet | values per area and period |

Rasters are stored in the source's own CRS, without reprojection. See
[Zarr and GeoZarr](../reference/zarr-and-geozarr.md) for the store format.

## Extent, storage and catalog

Each instance is configured with one spatial **extent**: a bounding box (`bbox`), with an
optional `name` and an optional `country_code`. Every dataset is fetched for that extent; it is
not chosen per request.

Datasets are kept in `catalog/` in the instance's data folder, on the local disk or in an
S3-compatible bucket ([Data folder layout](../reference/data-folder-layout.md),
[Run on an S3 bucket](../setup/s3-bucket.md)). The service's own state, such as records, jobs and
schedules, is kept beside it in a SQLite database.

The **catalog** describes every published dataset in STAC documents, in the shape of a Portolan
catalog, written as files beside the data, so a tool can read the catalog and the data whether
the service runs or not.

## Standards

- [GeoZarr](https://geozarr.org) and [Icechunk](https://icechunk.io) for rasters, GeoParquet
  and Parquet for features and tables.
- [STAC](https://stacspec.org) and [Portolan](https://portolan.dev) for the catalog.
- [openEO](https://openeo.org) for processing.
- CF conventions for variable metadata.

The REST endpoints are listed in the [API reference](../reference/api.md).

## Related work

| Resource | Link |
| --- | --- |
| Open Geo Service on GitHub | <https://github.com/dhis2/open-geo-service> |
| DHIS2 climate data | <https://dhis2.org/climate/climate-data/> |
| Chap Modelling Platform | <https://chap.dhis2.org/> |
