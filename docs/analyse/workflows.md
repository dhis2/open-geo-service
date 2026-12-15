# Workflows

A **workflow** is a series of analysis steps saved under a name, such as "monthly rainfall per
district" or "climate anomaly". Instead of building the same chain of processes every time,
you run the workflow by name with your own dataset and dates, from any openEO client, the
openEO Web Editor, or a pipeline that delivers the result to another system.

This page describes the workflows that ship with Open Geo Service and how to run them. To
write your own, see [Workflows](../extend/workflows.md) under Extend.

---

## Built-in workflows

Open Geo Service ships with ready-to-use workflows for aggregating **any published GeoZarr dataset** to a set of **GeoJSON features**, such as districts or health facility catchment areas, and sending the values on:

| Workflow | Output |
|---|---|
| `aggregate_to_dhis2_json` | DHIS2 `dataValueSet` JSON through a pipeline's [named export](../extend/exports.md), with a delivery manifest |
| `aggregate_to_chap_csv` | Chap wide CSV (`time_period`, `location`, one column per variable) |
| `aggregate_by_features` | The aggregated vector cube itself, saved by the caller; the workflow [pipelines](../automate/pipelines.md) use |
| `values_from_table` | A table dataset's stored values per feature and period, as the same vector cube, computed once already |

`values_from_table` reads the values a table dataset already stores per feature and period,
through `load_table`, so a pipeline can send them on, to DHIS2 for example, without aggregating
again. See [Table data sources](../extend/table-data-sources.md) for what a table holds and how it is kept
current.

The first two run `load_collection → aggregate_spatial_weighted → save_result`, and `aggregate_by_features` stops before `save_result`, so a pipeline or a process graph decides the format: they load the dataset over a time range, compute a spatial statistic of the variable within each feature, with each cell weighted by the share of it the feature covers, and emit one value per feature per time step. A point feature takes the value of the cell it falls in. Each value comes with its `coverage`, the share of the feature, from 0 to 1, with valid cells; a feature without valid cells has no value, for `sum` too, never 0. Each feature's GeoJSON `id` becomes the DHIS2 `orgUnit` (Chap `location`), and each time step becomes the DHIS2 `period` (Chap `time_period`).

### Parameters

| Name | Workflows | Default | Description |
|---|---|---|---|
| `dataset_id` | all four | — | Published collection to read (see `/datasets`); a table dataset for `values_from_table` |
| `temporal_extent` | all four | — | `[start, end]` ISO-8601 dates |
| `geometries` | all four | — | GeoJSON `FeatureCollection`; each feature's `id` is the org unit / location |
| `export` | `aggregate_to_dhis2_json` | — | ID of a pipeline whose destination is DHIS2; its named export is used |
| `method` | `aggregate_to_dhis2_json`, `aggregate_to_chap_csv`, `aggregate_by_features` | `mean` | Spatial aggregation method: `mean`, `min`, `max`, `sum`, or `median` |
| `period_type` | `aggregate_to_chap_csv` | `month` | Period type used to format each time step: `day`, `week`, `month`, `quarter`, `year` |

The DHIS2 workflow takes no data element or period type. The pipeline's named export supplies
the data element mapping, period type, and DHIS2 connection, so the workflow stays
the same on every instance. When the export declares `aggregation`, the workflow's
`method` must match it or the run fails.

> The period type **formats** each native time step into a DHIS2 period; it never aggregates in
> time, and neither do these workflows. The dataset must already be at the period you export:
> a daily dataset behind a monthly export is refused, not resampled. Derive the monthly dataset
> first, with `aggregate_temporal_period` in a graph that publishes it, or write a graph of your
> own with that step before `save_result`.

### Example

Mean monthly precipitation per district, as DHIS2 data values, delivered by the
`rainfall-monthly` pipeline created in
[Import to DHIS2 and Chap](../deliver/dhis2-and-chap.md#1-create-a-pipeline):

```json
{
  "process": {
    "process_graph": {
      "agg": {
        "process_id": "aggregate_to_dhis2_json",
        "arguments": {
          "dataset_id": "era5land_precipitation_monthly",
          "temporal_extent": ["2025-01-01", "2025-12-31"],
          "geometries": { "type": "FeatureCollection", "features": [ "...org units..." ] },
          "export": "rainfall-monthly",
          "method": "mean"
        },
        "result": true
      }
    }
  }
}
```

Submit it to `POST /result` to get the `dataValueSet` back directly. Submit it to
`POST /jobs` for a saved result with a delivery manifest, which can then be delivered
through `POST /exports/{export_id}`. For Chap CSV, call `aggregate_to_chap_csv` with
`period_type` in place of `export`.

To render a DHIS2 payload without a named export, write the graph yourself and pass
`data_element_id`, `org_unit_field`, and `period_type` to `save_result`. See
[Ad-hoc DHIS2 JSON](../deliver/dhis2-and-chap.md#ad-hoc-dhis2-json-without-a-named-export).

---

## Mapping change between two periods

`temporal_change` computes the per-pixel **net change** of a variable between the first and last time step in a range (`last − first`) and publishes it as a new single-band GeoZarr dataset — for example population change between two census years, or NDVI change between two dekads. Positive values are increases and negative values decreases, so the result suits a diverging colormap centred on zero.

It runs `load_collection → reduce_dimension → save_result`, reducing the time dimension away to a 2-D `(y, x)` raster. Only the earliest and latest time step in `temporal_extent` contribute; any steps in between are ignored.

### Parameters

| Name | Description |
|---|---|
| `dataset_id` | Published GeoZarr collection to load (see `/datasets`) |
| `output_dataset_id` | Id of the change dataset to publish (auto-registered if missing — see below) |
| `variable` | Variable/band name carried through to the published dataset |
| `temporal_extent` | `[start, end]` ISO-8601 dates; the change is `value(last) − value(first)` within this range |

When no dataset template exists for `output_dataset_id`, the first run registers one, a static template (`sync: {kind: static}`) with its metadata taken from the result and the source dataset. To control the name, units or colours instead, write the template first, in the built-in `plugins/rasters/` folder or an instance's `plugins_dir/rasters/`, with `sync: {kind: static}` and a `display` block. No ingestion plugin (`.py`) is needed: the data is produced by the workflow, not ingested. Open Geo Service bundles `worldpop_population_change` (a second entry in `worldpop.yaml`) for the population example below:

```yaml
- id: worldpop_population_change
  name: Population change (WorldPop Global2)
  short_name: Population change
  variable: pop_change
  period_type: yearly
  sync:
    kind: static
  units: people
  display:
    colormap: RdBu
    midpoint: 0
```

### Example

Zarr output cannot be produced synchronously, so submit it as a **batch job** (`POST /jobs`, then `POST /jobs/{id}/results`):

```json
{
  "process": {
    "process_graph": {
      "change": {
        "process_id": "temporal_change",
        "arguments": {
          "dataset_id": "worldpop_population_global2_100m",
          "output_dataset_id": "worldpop_population_change",
          "variable": "pop_change",
          "temporal_extent": ["2015-01-01", "2030-12-31"]
        },
        "result": true
      }
    }
  }
}
```

When the job finishes, the new change dataset appears under `/datasets` and on the map viewer.

## Climate normals

`climate_normal` computes a **climatological normal** — a WMO-style multi-year average of a variable for each **day-of-year** (1–366) or **month** (1–12) over a reference period (e.g. 1991–2020) — and publishes it as a new managed dataset. Use it to derive a "what's typical" baseline from a collection you have already ingested for the reference period; the anomaly workflow below then compares observations against it.

A variable that adds up over time, declared with `cell_methods: "time: sum"` (precipitation, for one), is a sum parameter in WMO-No. 1203: its monthly normal is the mean of monthly totals. Compute it from a dataset at the normal's period, a monthly one for `frequency: month`. On daily or dekadal totals it is refused, since averaging them gives a per-day or per-dekad amount rather than a monthly one. A variable averaged over time, such as temperature or NDVI, has no such limit: its monthly normal from daily data is the mean of the daily values.

### Parameters

| Name | Description |
|---|---|
| `dataset_id` | Published collection to load; must cover the reference period |
| `output_dataset_id` | Id of the normal dataset to publish (needs a static template — see below) |
| `variable` | Variable/band name carried through to the published dataset |
| `temporal_extent` | Reference period `[start, end]`, e.g. `["1991-01-01", "2020-12-31"]` |
| `frequency` | `dayofyear` (1–366, default) or `month` (1–12) |
| `smoothing_window` | Circular day-of-year smoothing window in days (0 disables, default 31; ignored for `month`) |

The `output_dataset_id` needs a **static dataset template** (`sync: {kind: static}`, `period_type: climatology`, a `display` block; no ingestion plugin) — auto-registered from the result and source metadata if none exists. Open Geo Service bundles the from-store monthly templates (`era5land_temperature_monthly_normal_1991_2020`, …) plus EDH-direct **day-of-year** ERA5-Land normals (`era5land_*_daily_normal_1991_2020`) that read the reference period straight from Earth Data Hub — no 30-year ingest needed. A template can record the run that makes its normal as a [recipe](../data/derived-datasets.md#keep-a-derived-dataset-current-with-a-recipe).

### Example

```json
{
  "process": {
    "process_graph": {
      "normal": {
        "process_id": "climate_normal",
        "arguments": {
          "dataset_id": "era5land_temperature_monthly",
          "output_dataset_id": "era5land_temperature_monthly_normal_1991_2020",
          "variable": "t2m",
          "temporal_extent": ["1991-01-01", "2020-12-31"],
          "frequency": "month"
        },
        "result": true
      }
    }
  }
}
```

## Climate anomalies

`climate_anomaly` computes an **anomaly** — how far observations depart from a climatological normal — and publishes it as a new managed dataset that keeps the observed time axis. Positive values are above-normal and negative below-normal, so the result suits a diverging colormap centred on zero.

### Parameters

| Name | Description |
|---|---|
| `observed_dataset_id` | Published observed collection (datetime axis), e.g. `era5land_temperature_daily` |
| `normal_dataset_id` | Published climatological normal (with a `dayofyear`/`month` axis) |
| `output_dataset_id` | Id of the anomaly dataset to publish (needs a static template — see below) |
| `variable` | Variable/band name carried through to the published dataset |
| `temporal_extent` | Observed range `[start, end]` |
| `method` | `absolute` (observed − normal, default) or `relative` (percent of normal — for ratio-scale variables like precipitation only, **not** temperature) |

The `output_dataset_id` needs a static template like the normals above (auto-registered if missing). Use a diverging colormap centred on zero (`display.midpoint: 0`), running the way the variable is read: `RdBu` for precipitation, where wet is blue and dry is red, and `rdbu_r` for temperature, where warm is red. Pair a **daily** observed dataset with a day-of-year normal, or a **monthly** observed dataset with a month normal — `compute_anomaly` aligns on the matching axis automatically.

The two methods publish **different units**, so a pre-registered template belongs to one of them:

| `method` | Published units | Suitable range |
|---|---|---|
| `absolute` | the observed variable's unit (e.g. `mm`) | none: the measured default, made symmetric about the midpoint |
| `relative` | `%` | `[-100, 100]`: it cannot fall below −100 % but has no upper bound, and a measured range would follow the tail where the normal is near zero |

An auto-registered template takes its units from the computed result, so it is correct either way. A pre-registered one is authoritative, and publishing a relative anomaly into a template declaring `mm` is **refused** rather than relabelled — otherwise 20 % of normal would be stored as 20 mm of rain, which is plausible enough that nothing downstream could catch it. The shipped templates come in both forms: `*_anomaly_1991_2020` declares the observed unit for `absolute`, and `*_relative_anomaly_1991_2020` declares `%` for `relative`. Target the one matching the `method` you pass — precipitation only, since a relative anomaly is refused for temperature.

The observed and normal cubes must be on the **same grid** — same cell count, same spacing, same positions — otherwise the anomaly is refused.

To keep an anomaly current as the observed dataset syncs, give its template a
[recipe](../data/derived-datasets.md#keep-a-derived-dataset-current-with-a-recipe) with `refresh_on`, as
the shipped anomaly templates do.

### Example

```json
{
  "process": {
    "process_graph": {
      "anomaly": {
        "process_id": "climate_anomaly",
        "arguments": {
          "observed_dataset_id": "era5land_temperature_daily",
          "normal_dataset_id": "era5land_temperature_daily_normal_1991_2020",
          "output_dataset_id": "era5land_temperature_daily_anomaly_1991_2020",
          "variable": "t2m",
          "temporal_extent": ["2026-01-01", "2026-06-24"],
          "method": "absolute"
        },
        "result": true
      }
    }
  }
}
```

When the job finishes, the normal/anomaly dataset appears under `/datasets` and on the map viewer.

## Relative humidity from daily dewpoint

`relative_humidity_from_daily_dewpoint` estimates daily relative humidity from a daily mean temperature dataset and a daily mean dewpoint dataset, using earthkit-meteo's `relative_humidity_from_dewpoint`, and publishes it as a new managed dataset in `%`.

Relative humidity from daily means is an estimate. Saturation vapour pressure is exponential in temperature, so it runs below the daily mean of hourly relative humidity, most where days are hot and nights cool. Against ERA5-Land's hourly-based `era5land_relative_humidity_daily`, it was about 2 to 5 percentage points low on average over a month in places with a large diurnal temperature range, and up to 10 to 20 points low on single days, which matters for threshold-based uses. Use the workflow where only daily inputs exist; where hourly inputs exist, prefer an hourly-based dataset.

### Parameters

| Name | Description |
|---|---|
| `temperature_dataset_id` | Published daily mean temperature, e.g. `era5land_temperature_daily` |
| `dewpoint_dataset_id` | Published daily mean dewpoint, e.g. `era5land_dewpoint_daily` |
| `output_dataset_id` | Id of the relative humidity dataset to publish, e.g. `era5land_relative_humidity_daily_estimated` (auto-registered if missing) |
| `variable` | Variable/band name of the published dataset, e.g. `rh` |
| `temporal_extent` | Range `[start, end]` |

Both inputs must be on the same grid and time axis, and their data sources must declare temperature units: they are converted to Kelvin from the declared units, and an input without units is refused. The output dataset is auto-registered on the first run, taking `%` from the result and the rest of its metadata from the dewpoint dataset. A run by hand replaces the whole published dataset. To keep it current as the inputs sync, give its template a [recipe](../data/derived-datasets.md#keep-a-derived-dataset-current-with-a-recipe), or re-run the workflow over the full range, from the original start to the new end.

### Example

```json
{
  "process": {
    "process_graph": {
      "rh": {
        "process_id": "relative_humidity_from_daily_dewpoint",
        "arguments": {
          "temperature_dataset_id": "era5land_temperature_daily",
          "dewpoint_dataset_id": "era5land_dewpoint_daily",
          "output_dataset_id": "era5land_relative_humidity_daily_estimated",
          "variable": "rh",
          "temporal_extent": ["2024-01-01", "2024-12-31"]
        },
        "result": true
      }
    }
  }
}
```

---

## Aggregating dekads to months or weeks

`aggregate_dekads_to_period` turns a published **dekadal** (10-daily) dataset into a monthly
or weekly one, weighting each dekad by the number of days it shares with the target period.

The weighting is the point. Dekads run day 1–10, 11–20, then 21 to the end of the month, so
the third is 8, 9, 10 or 11 days long. Three of them tile a calendar month exactly, but they
are not equal, so a plain `mean` over-weights a short third dekad — February's 8-day dekad by
4.8 percentage points, a 14% relative error on its contribution. The error is systematic
rather than noise: it always favours short dekads, so an unweighted monthly series carries a
seasonal artefact that follows month length.

Pick `method` by what the variable is:

| `method` | For | Result |
|---|---|---|
| `mean` (default) | a per-day **rate**, e.g. CLMS GPP in `gC/m²/day` | the target period's average daily value, same units |
| `sum` | a per-dekad **total** | the target period's total, conserved exactly regardless of dekad length |

Passing `sum` for a per-day rate is logged as a warning — adding daily rates does not produce
a total.

`period: week` exists but is rarely what you want: dekads and ISO weeks never align (36
against 52 or 53), so a weekly series has an effective resolution of about 10 days however it
is derived, and the weights must be recomputed per year. Monthly is exact by comparison.

**Not interpolation, deliberately.** Splining through dekad midpoints does not conserve the
annual total, invents sub-dekad structure the sensor never observed, and can undershoot below
zero for a non-negative quantity. If a smooth daily curve is ever genuinely needed, the
defensible route is mean-preserving interpolation, not a plain spline.

The output variable carries a `cell_methods` recording the weighting, so a consumer can tell a
day-weighted aggregate from an observation. A partially covered period at either end of the
record is computed from the dekads that exist rather than returning empty, and a dekad missing
over part of the grid is dropped from the weights *there* and the remainder renormalised.

### Parameters

| Name | Description |
|---|---|
| `dataset_id` | Published dekadal collection to load; its time steps must fall on the 1st, 11th and 21st |
| `output_dataset_id` | Id of the aggregated dataset to publish (auto-registered if missing) |
| `variable` | Variable/band name carried through to the published dataset |
| `temporal_extent` | Range of dekads `[start, end]` |
| `period` | `month` (default) or `week` |
| `method` | `mean` (default) or `sum`, as above |

### Example

Monthly NDVI from the dekadal CLMS product, submitted as a batch job since it publishes a
dataset. `clms_ndvi_v3_monthly` is a new id here, registered by the first run:

```json
{
  "process": {
    "process_graph": {
      "monthly": {
        "process_id": "aggregate_dekads_to_period",
        "arguments": {
          "dataset_id": "clms_ndvi_v3_dekadal",
          "output_dataset_id": "clms_ndvi_v3_monthly",
          "variable": "ndvi",
          "temporal_extent": ["2025-01-01", "2025-12-31"],
          "period": "month",
          "method": "mean"
        },
        "result": true
      }
    }
  }
}
```

---

## Using a workflow

Call a workflow by its id, with its parameters, like any openEO process. A workflow that
publishes a dataset (`temporal_change`, `climate_normal`, `climate_anomaly`,
`relative_humidity_from_daily_dewpoint`, `aggregate_dekads_to_period`) runs as a batch job, and
when authentication is on it needs the operator tier (see
[Authentication](../security/authentication.md#turning-it-on)). Never put a credential in a
workflow argument; see [what a process graph publishes](openeo.md#what-a-process-graph-publishes).

The examples below call the built-in `aggregate_to_chap_csv` over the districts of a registered
feature collection. A workflow of your own, such as `monthly_precipitation` under
[Extend](../extend/workflows.md#anatomy-of-a-workflow), is called the same way once it is stored
on the instance.

### Python (openEO client)

```python
import openeo

conn = openeo.connect("http://127.0.0.1:9000")

districts = conn.datacube_from_process("load_features", id="overture_divisions")
rainfall = conn.datacube_from_process(
    "aggregate_to_chap_csv",
    dataset_id="chirps3_precipitation_monthly",
    temporal_extent=["2025-01-01", "2025-12-31"],
    geometries=districts,
    method="mean",
    period_type="month",
)
conn.download(rainfall, "rainfall.csv")
```

### JavaScript (openEO JS client)

```javascript
import { OpenEO } from "@openeo/js-client";

const conn = await OpenEO.connect("http://127.0.0.1:9000");

const process = await conn.buildProcess((builder) => {
  const districts = builder.load_features("overture_divisions");
  return builder.aggregate_to_chap_csv(
    "chirps3_precipitation_monthly",
    ["2025-01-01", "2025-12-31"],
    districts,
    "mean",
    "month",
  );
});

const result = await conn.computeResult(process);
```

The JS client discovers available workflows via `GET /process_graphs` automatically, so they appear alongside standard openEO processes.

---

## Listing workflows

```bash
GET /process_graphs
```

Returns all available workflows: built-ins, instance plugins, and runtime-registered, merged together.
