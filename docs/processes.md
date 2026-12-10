# Processes

A process is one step of analysis: sum daily rainfall by month, compute a heat index from
temperature and humidity, average a raster over each district. Chained together in a process
graph, processes are how everything on Open Geo Service is analysed: from the openEO Web
Editor, an openEO client in Python, R or JavaScript, a [workflow](workflows.md), a
[derived dataset](derived_datasets.md) or a pipeline that delivers to DHIS2. Every process
below is listed at `GET /processes` and called by its id.

## What ships

**Standard openEO processes.** More than 120, from loading and filtering data to arithmetic,
reductions, and aggregation over time and space (`aggregate_temporal_period`,
`aggregate_spatial`, `reduce_dimension`). They are what every openEO client and tutorial
already speaks, so use one when it covers the step. See [openEO](openeo.md#available-processes).

**Climate indices.** The peer-reviewed indicators of xclim, such as SPI, SPEI, heat-wave and
growing-season indices, each a process. See [Climate indices](climate_indices.md).

**Meteorological calculations.** The thermodynamic functions of earthkit-meteo, such as
relative humidity, dewpoint and wet-bulb temperature, with their units checked. See
[Derived meteorological variables](climate_indices.md#derived-meteorological-variables-earthkit-meteo).

**Open Geo Service processes.** Steps openEO does not name, for working with health and
administrative data:

| Process | What it does |
|---|---|
| `aggregate_spatial_weighted` | Statistics of a raster within each feature, each cell weighted by the share of it the feature covers, with the coverage of each value |
| `aggregate_spatial_classes` | Per class of a categorical raster, such as land cover, within each feature: the share of its area, the majority class, or a total such as population per class |
| `aggregate_dekads` | Dekadal data to months or ISO weeks, weighted by day overlap |
| `climatological_normal` | The multi-year average for each day or month of the year |
| `compute_anomaly` | Observations minus a climatological normal |
| `amount2rate`, `rate2amount` | Precipitation totals to rates and back (see [Precipitation totals and rates](climate_indices.md#precipitation-totals-and-rates)) |
| `load_features` | A registered feature collection, such as districts, to aggregate over |
| `load_table` | A table dataset's values per feature and period |

When the process you need is not here, add it: see [Processes](writing_processes.md) under
Extend.

## Use a process

> A process that writes a dataset is published with it, in its STAC collection. Never put a token,
> password or other credential in a process argument, and reference a large or restricted feature
> collection by id (`load_features`, or `{"from_features": id}` in a pipeline) rather than inline.
> See [what is published](workflow_automation.md#updates-from-derived-datasets).

Processes run in a process graph, synchronously or as a batch job; see [openEO](openeo.md) for
connecting a client and running one. The example below is the most common first step.

## Temporal resampling

Temporal resampling (e.g. daily → monthly, hourly → daily) is handled by the standard openEO `aggregate_temporal_period` process:

```json
{
  "process_graph": {
    "load": {
      "process_id": "load_collection",
      "arguments": { "id": "era5land_temperature_hourly" }
    },
    "resample": {
      "process_id": "aggregate_temporal_period",
      "arguments": {
        "data": { "from_node": "load" },
        "period": "day",
        "reducer": {
          "process_graph": {
            "mean": {
              "process_id": "mean",
              "arguments": { "data": { "from_parameter": "data" } },
              "result": true
            }
          }
        }
      },
      "result": true
    }
  }
}
```

See the [openEO guide](openeo.md) and the [openEO process specification](https://processes.openeo.org/#aggregate_temporal_period) for the full parameter reference.
