# Data

Open Geo Service brings geospatial data for a country into one place and keeps it up to date:
climate and weather, earth observation, population, land cover, boundaries and facilities, and
figures already counted per area. Each dataset is stored as open files with a description in a
catalog, so any tool can read it, with or without the service.

<div class="grid cards" markdown>

-   :material-database-search:{ .lg .middle } **Built-in data sources**

    ---

    The sources the service can fetch out of the box: rainfall, temperature, heat stress,
    population, land cover, elevation, vegetation and administrative boundaries.

    [:octicons-arrow-right-24: Built-in data sources](built_in_datasets.md)

-   :material-weather-partly-rainy:{ .lg .middle } **ERA5-Land**

    ---

    Temperature, precipitation and humidity from the ERA5-Land reanalysis, daily and
    monthly, and how to choose between them.

    [:octicons-arrow-right-24: ERA5-Land datasets](era5_land_datasets.md)

-   :material-update:{ .lg .middle } **Derived datasets**

    ---

    Datasets computed from others by a workflow, such as a rainfall anomaly or a climate
    normal: computed once, or kept current with their source.

    [:octicons-arrow-right-24: Derived datasets](derived_datasets.md)

-   :material-calendar-sync:{ .lg .middle } **Keeping data up to date**

    ---

    Schedules that check each source and fetch what is new, with alerts when a check
    fails.

    [:octicons-arrow-right-24: Scheduled synchronization](scheduled_sync.md)

-   :material-download-network:{ .lg .middle } **Accessing data**

    ---

    Find datasets in the catalog, read them with Python and xarray, or open them in
    [GeoLibre](geolibre_plugin.md).

    [:octicons-arrow-right-24: Accessing data](user_guide.md)

</div>

## Data sources and datasets

A **data source** is data the service can fetch, such as daily rainfall from CHIRPS or district
boundaries from a health information system. It is described by a dataset template, and the
service lists every data source it has a template for.

A **dataset** is what the service holds once it has fetched a data source for the instance's
area and a range of time. It is what you view on the map, analyse and share. Most datasets are
fetched; [derived datasets](derived_datasets.md), such as rainfall anomalies, are computed
from others.

Datasets come in three kinds:

| Kind | Holds | Stored as |
|---|---|---|
| Raster | Values on a grid over time, such as daily rainfall | Zarr in an Icechunk repository |
| Vector | Boundaries and points, such as districts or facilities | GeoParquet |
| Table | Values per area and period, such as monthly rainfall per district | Parquet |

## How data comes in and stays current

1. **Ingest.** Choose a data source and a time range, from its page in the
   [web app](app.md#ingesting-and-syncing-data) or through the API. The service fetches it for
   the instance's area and stores it as a dataset.
2. **Publish.** A published dataset is listed in the catalog and on the map; an unpublished
   one stays out of sight until it is published.
3. **Sync.** A sync fetches only what the source has added since, by hand or on a
   [schedule](scheduled_sync.md). A derived dataset with a recipe is computed again when its
   source updates.

## Where data is stored

Every dataset lives in the instance's data folder, on a laptop, a server or a cloud bucket the
country controls, as open file formats beside a [catalog](catalog.md) that describes them
([STAC](https://stacspec.org), in the shape of a [Portolan](https://portolan.dev) catalog).
Tools that read STAC, Zarr or GeoParquet read the data straight from the files, so moving the
data is copying a folder. See [Data folder layout](data_folder_layout.md).

Data is public by default. A private instance can require everyone to sign in, and an operator
can restrict any dataset to named readers, so others see only its name. See
[Authentication](authentication.md#private-data).

## Add your own

A national source, your own boundaries or a spreadsheet of figures can be added as a data
source: see [Extend](extensibility.md).
