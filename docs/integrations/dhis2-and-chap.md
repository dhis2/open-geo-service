# Import to DHIS2 and Chap

This guide shows the full round-trip: pull organisation unit boundaries from DHIS2, aggregate a published dataset to those org units with Open Geo Service, and import the result back into DHIS2 as data values.

The DHIS2 mapping (data elements, their category and attribute option combos, the period and the connection) is a pipeline's destination. A pipeline owns the named export under its own id, and the built-in [`aggregate_to_dhis2_json`](../analysis/workflows.md#built-in-workflows) workflow saves its result through it. Because each org unit's GeoJSON `id` is its DHIS2 UID, the result imports without any remapping.

Rendering a DHIS2 payload and delivering it are separate operations. Passing a pipeline id to a
workflow uses that pipeline's validated destination mapping; it does not run the pipeline or
contact DHIS2. The workflow must read the dataset declared by the pipeline. Server-side delivery
always goes through a pipeline, while a client can import a synchronously rendered payload itself.

There are three ways to get the values into DHIS2:

- **Automated delivery.** Let the pipeline run on each update of its dataset and deliver the result. See [Automated delivery with a pipeline](#automated-delivery-with-a-pipeline).
- **Client import.** Run the workflow synchronously with the pipeline's id as its mapping, then import the returned `dataValueSet` with a DHIS2 client. For a one-off payload without a pipeline, use an [ad-hoc `save_result`](#ad-hoc-dhis2-json-without-a-named-export) mapping instead.
- **Server delivery of one batch job.** Run the workflow as a batch job and submit the saved result to the pipeline's export. See [Deliver one batch job](#deliver-one-batch-job).

## Prerequisites

- A running Open Geo Service instance with the dataset published (see [Accessing data](../interfaces/accessing-data.md)).
- A DHIS2 instance whose organisation units have geometry, plus a data element to import into. The data element referenced in the payload must already exist in DHIS2 — see the DHIS2 Climate Tools [Prepare metadata](https://climate-tools.dhis2.org/guides/import-data/prepare-metadata/) guide for creating it.
- A named DHIS2 connection in the instance's configuration, with its token in the server's
  environment. The pipeline in step 1 uses it to look up data elements and to deliver. See
  [Named connections](#named-connections-for-server-side-plugins).
- The two clients, installed together through the `dhis2` extra:

  ```bash
  pip install "open-geo-service[dhis2]>=0.2.0"
  ```

  `open-geo-service` ships the `GeoService` client; the extra adds
  [dhis2-client](https://pypi.org/project/dhis2-client/), which handles the DHIS2 Web API calls.
  From a checkout of this repository, use `uv run --extra dhis2` for a client-side script.

## 1. Create a pipeline

On the **Pipelines** page of the web interface (`/app/pipelines`; see [Pipelines](../automation/pipelines.md)), create a
pipeline with id `rainfall-monthly` that aggregates `era5land_precipitation_monthly` over your
org units and delivers to DHIS2. Its DHIS2 settings name the
[connection](#named-connections-for-server-side-plugins), an optional data set, and one row per
series: the data element, searched in the connected DHIS2 and narrowed to the data set, and
optionally a category option combo, offered from that data element's disaggregations, and an
attribute option combo, offered from the data set's attribute. When the data set gives the data
element another category combo, its option combos are the ones offered. The DHIS2 period is the
dataset's own: monthly data imports as monthly periods.

Validation asks DHIS2 whether the settings line up. Each category option combo is checked against
its data element, with or without a data set. The data set's period type, its organisation units
and the attribute option combo are checked only when the pipeline names one.

Once the pipeline validates, its named export `rainfall-monthly` resolves, for the pipeline's own
runs and for any process graph that saves through it. A pipeline that fails validation, or is
deleted, takes its export with it.

## 2. Fetch organisation units from DHIS2

Pull the org unit boundaries as GeoJSON. Each feature's `id` is the org unit UID, which the workflow uses as the `orgUnit`.

!!! tip
    On a running instance, let Open Geo Service fetch and store them instead, with the built-in `dhis2` feature provider: see [DHIS2 organisation units](../datasets/sources/dhis2-org-units.md). A workflow then takes them as a `load_collection` node passed as `geometries`, or, in a pipeline, as `{from_features: districts}`. The collection id on its own is not geometry, so it cannot replace `org_units` in the example below.

```python
from dhis2_client import DHIS2Client
from dhis2_client.settings import ClientSettings

dhis2 = DHIS2Client(
    settings=ClientSettings(
        base_url="https://my-dhis2.example.org",
        username="admin",
        password="district",
    )
)

org_units = dhis2.get_org_units_geojson(level=2)
print(len(org_units["features"]), "org units")
```

!!! note
    `admin` / `district` are the public DHIS2 demo credentials, shown for illustration — point the client at your own instance and credentials.

## 3. Aggregate on Open Geo Service

Run the `aggregate_to_dhis2_json` workflow with `GeoService.execute()`. It loads the dataset over the time range, aggregates it within each org-unit polygon, and returns the `dataValueSet` rendered by the named export.

```python
from open_geo_service import GeoService

service = GeoService("http://127.0.0.1:9000")

data_value_set = service.execute(
    {
        "agg": {
            "process_id": "aggregate_to_dhis2_json",
            "arguments": {
                "dataset_id": "era5land_precipitation_monthly",  # a published collection
                "temporal_extent": ["2025-01-01", "2025-12-31"],
                "geometries": org_units,
                "export": "rainfall-monthly",  # the pipeline from step 1
                "method": "mean",  # mean (default), min, max, sum, or median
            },
            "result": True,
        }
    }
)

print(len(data_value_set["dataValues"]), "data values")
```

The export fills in `orgUnit`, `period`, `value`, and `dataElement` for every cell — a valid DHIS2 `dataValueSet`, ready to import as-is. Every feature's `id` must be its DHIS2 organisation unit UID. Features with a missing, duplicate, or non-UID `id` are rejected before aggregation starts.

To write the graph yourself rather than call the workflow, end it with a `save_result` node that
names the pipeline's export; `aggregate` must be a preceding node in the full graph:

```json
{
  "process_id": "save_result",
  "arguments": {
    "data": {"from_node": "aggregate"},
    "format": "DHIS2JSON",
    "options": {"export": "rainfall-monthly"}
  },
  "result": true
}
```

A named export accepts only the `export` option. Edit the pipeline's destination to change its
target or fields; per-request overrides are rejected.

## 4. Import into DHIS2

```python
report = dhis2.post_data_value_set(data_value_set)
print(report["response"]["importCount"])
```

## Automated delivery with a pipeline

A pipeline delivers its own results. Dry-run it first: the run renders the payload, has DHIS2
validate it without storing anything, and shows a sample of the values by name. Then switch it to
live, and set its policy to run on each update of its dataset. From then on a sync that appends a
month runs the pipeline over that month and imports it, with each run, its delivery and its
outcome recorded on the pipeline page. See
[Pipelines](../automation/pipelines.md) for modes, run history and
recovery, and [Dataset-update automation](../automation/dataset-updates.md) for how updates reach it. The
server process needs the connection's token in its environment, for example
`DHIS2_IMPORT_TOKEN`.

## Deliver one batch job

To deliver a result computed outside the pipeline's own runs, run the workflow as a batch job and
submit the saved result to the pipeline's export.

Submit the same process graph to `POST /jobs` and start it with
`POST /jobs/{job_id}/results`:

```json
{
  "process": {
    "process_graph": {
      "agg": {
        "process_id": "aggregate_to_dhis2_json",
        "arguments": {
          "dataset_id": "era5land_precipitation_monthly",
          "temporal_extent": ["2025-01-01", "2025-12-31"],
          "geometries": { "type": "FeatureCollection", "features": ["...org units..."] },
          "export": "rainfall-monthly",
          "method": "mean"
        },
        "result": true
      }
    }
  }
}
```

The finished job exposes the payload and a delivery manifest as result assets.
The manifest binds the payload to the export mapping, renderer version, DHIS2
target, observed dataset, and executed aggregation method. A synchronous
`POST /result` returns the same payload without a manifest, so its result cannot be
delivered by the server.

Submit the finished job to the export. Start with a dry run:

```http
POST /exports/rainfall-monthly
Idempotency-Key: rainfall-2025-dry-run
Content-Type: application/json

{"job_id": "<job_id>", "dry_run": true}
```

The response is `202 Accepted` with a delivery job ID and status URL. When the
dry-run report's `outcome` is `dry_run`, repeat the request with `"dry_run": false`
and a new idempotency key.

Delivery refuses a result if its payload, mapping, renderer, or target has changed
since the job ran. Re-run the workflow after changing the pipeline's destination.
[Deliver a saved export](../plugins/exports.md#deliver-a-saved-export) describes idempotency keys and
reports, and [Delivery in chunks](#delivery-in-chunks) how a DHIS2 import is split and recovered.

## Ad-hoc DHIS2 JSON without a named export

To render a payload without a pipeline, write the graph yourself and pass the mapping as
`save_result` options:

```json
{
  "load": {
    "process_id": "load_collection",
    "arguments": {"id": "era5land_precipitation_monthly", "temporal_extent": ["2025-01-01", "2025-12-31"]}
  },
  "zonal": {
    "process_id": "aggregate_spatial_weighted",
    "arguments": {
      "data": {"from_node": "load"},
      "geometries": {"type": "FeatureCollection", "features": ["...org units..."]},
      "reducer": "mean"
    }
  },
  "save": {
    "process_id": "save_result",
    "arguments": {
      "data": {"from_node": "zonal"},
      "format": "DHIS2JSON",
      "options": {"data_element_id": "BXgDHhPdFVU", "org_unit_field": "feature_id", "period_type": "month"}
    },
    "result": true
  }
}
```

This is the aggregation the built-in workflows run: each cell is weighted by the share of it
an org unit covers. openEO's standard `aggregate_spatial`, with a reducer process such as
`mean`, counts a cell wholly or not at all instead. This is a lower-level escape hatch for
experiments and one-off imports. The payload
is downloadable but has no delivery manifest, so Open Geo Service cannot deliver it.

## Producing a Chap CSV instead

To feed the [Chap Modeling Platform](https://chap.dhis2.org/chap-modeling-platform/) rather than DHIS2 data values, use the companion [`aggregate_to_chap_csv`](../analysis/workflows.md#built-in-workflows) workflow — same call, but pass `period_type` instead of `export`; it needs no named export and returns a Chap-ready CSV instead of a `dataValueSet`. Pass `path=` to write it to disk:

```python
csv_path = service.execute(
    {
        "agg": {
            "process_id": "aggregate_to_chap_csv",
            "arguments": {
                "dataset_id": "era5land_precipitation_monthly",
                "temporal_extent": ["2025-01-01", "2025-12-31"],
                "geometries": org_units,
                "method": "mean",
                "period_type": "month",
            },
            "result": True,
        }
    },
    path="climate-monthly.csv",
)
```

Like the DHIS2 export, the CSV names each location by its feature id (`feature_id`).

## Named connections for server-side plugins

A pipeline delivering to DHIS2, and the `dhis2` feature provider, reach DHIS2 through a named
connection. Configure it in the file referenced by `GEOSERVICE_CONFIG`:

```yaml
dhis2_connections:
  - id: national-hmis
    url: https://hmis.example.org/dhis
    token_env: DHIS2_IMPORT_TOKEN
    timeout: 30
    connect_timeout: 10
    retries: 3
```

Use the instance URL, including its deployment path if any, without appending `/api`. The
timeout fields are positive seconds; `retries` is an integer from 0 to 10. The shown values are
defaults. TLS verification is enabled. Connection ids must be unique and contain letters,
digits, underscores, or hyphens.

Put the raw personal access token in the server process's `DHIS2_IMPORT_TOKEN` environment
variable. Connection fields are literal: use `token_env: DHIS2_IMPORT_TOKEN`, not
`token_env: ${DHIS2_IMPORT_TOKEN}`. Embedded credentials, token or password fields, and URLs
with query strings or fragments are rejected. A configuration file with this section must be
valid YAML before environment substitution; quote placeholders in other sections when
necessary.

The connection needs the `dhis2` extra, `dhis2-client>=0.3.2`. The official Docker image
installs it. An instance managed with uv names the extra beside `server` in its dependency,
`open-geo-service[server,dhis2]`, and re-locks; without it, a named connection fails when used,
with a `RuntimeError` naming the extra.

A plugin of your own can use the same connection without reading the configuration or
handling the token itself:

```python
from contextlib import closing

from open_geo_service.exports.dhis2 import get_connection

with closing(get_connection("national-hmis")) as dhis2:
    org_units = dhis2.get_org_units_geojson(level=2)
```

Each call creates a client and reads the current token, so a new call picks up a rotated token.
Close the client when done; `contextlib.closing` also closes it if the operation fails.
Creating a client sends no request. `get_connection_config(id)` returns only the settings that
are not secret, and works without the client installed or a token set. The client retries GET
requests that get a server error; it does not retry POST requests or transport errors. The
helper does not check access: the plugin or route calling it must.

## How the DHIS2 export maps values

This section describes the mapping the built-in `dhis2` export plugin renders from. A pipeline
compiles it from its DHIS2 settings; for the plugin contract itself, see
[Export plugins](../plugins/exports.md).

### The mapping

A pipeline delivering to DHIS2 compiles a mapping like this one:

```yaml
id: rainfall-monthly          # the pipeline's id
plugin: dhis2
dataset: era5land_precipitation_monthly
connection: national-hmis
period_type: monthly          # the dataset's own cadence
series:
  - select: {}
    data_element: BXgDHhPdFVU
    category_option_combo: FemaleCOC01   # optional
```

The pipeline's DHIS2 settings fill the connection, and per series the data element and the
optional category and attribute option combos. The dataset and the period come from the
workflow the pipeline binds. Fields no pipeline setting fills (`org_unit_field`,
`period_field`, `temporal_aggregation`, `incomplete_periods`, `aggregation` and a `select`
naming a variable) keep their defaults.

`org_unit_field: feature_id`, the default, reads each value's organisation unit from the
feature ids a spatial aggregation keeps beside its geometries. Geometries are never used as
ids: a result that has shapes but no `feature_id` is refused, so give each GeoJSON Feature an
`id`.

### Select series

Each series selects one value series. `select: {}` requires an unambiguous value column. To
select a variable from a result with several variables, use `select: {variable: precip}`.
Other dimensions such as quantile can be selected with
`select: {variable: precip, quantile: 0.1}`; any other dimension, such as ensemble member, must
be reduced upstream.

The mapping takes one entry per output series, so several variables need no merged cube:

```yaml
series:
  - select: {variable: temperature}
    data_element: TEMP0000001
  - select: {variable: precipitation}
    data_element: PREC0000001
```

Replace these example UIDs with your own. Wide DataFrames, multi-variable xarray aggregates and
merged aggregate cubes are supported. A pipeline's series rows all use `select: {}`, so a
pipeline delivers one value series to several data elements or disaggregations; selecting by
variable has no pipeline setting. Several datasets can be delivered through separate
pipelines.

A series may also set `category_option_combo` and `attribute_option_combo`. When several series
target the same data element, set each combo on every series or on none: mixing implicit and
explicit defaults is rejected, because the renderer cannot look up target metadata without a
network request. Explicit duplicate destination keys are always rejected.

### Identifiers and values

All destination and organisation unit ids must have DHIS2 UID syntax. Positional labels such as
`0`, missing ids, duplicate organisation unit and period keys, and invalid calendar periods are
rejected. Named DHIS2 graphs, including workflow calls, check that the GeoJSON feature ids are
unique DHIS2 UIDs before spatial aggregation. Zero values are kept; missing values are left out
and counted per series. Values that are not finite or not numbers are rejected.

### The export's period must be reachable from the dataset's cadence

Supported output periods are daily, weekly (ISO), monthly, quarterly and yearly. An export
exports what exists: `period_type` labels the prepared values, and nothing on the export path
aggregates them. So the export has to say how its period relates to the dataset it declares,
and Open Geo Service checks it twice: when the pipeline validates, from the dataset template's
`period_type`, and at render time, from the spacing of the data being exported.

| Dataset cadence | Export `period_type` | Outcome |
| --- | --- | --- |
| the same | the same | Pass-through. No `temporal_aggregation`; declaring one is refused. |
| finer, and tiling the period | coarser | Exportable only after an explicit aggregation. `temporal_aggregation: sum \| mean \| min \| max` declares which, and the export verifies that it ran. |
| anything else | | Refused, with the reason. |

Producing the coarser data is openEO's job, not the export's. Publish a derived dataset
(`load_collection`, `aggregate_temporal_period`, `save_result` as Zarr with a `dataset_id`) and
point the pipeline at that dataset, which then needs no declaration at all; a
[recipe](../datasets/derived-datasets.md#keep-a-derived-dataset-current-with-a-recipe) keeps it
current. A pipeline's mapping has no `temporal_aggregation`, so the built-in org-unit workflows,
given a dataset finer than the export's period, are refused.

A derived dataset is published by an openEO job, and that job records a `dataset.updated`
event when the publication succeeds, so a pipeline listens for it the way it listens for a
sync. See [Updates from derived datasets](../automation/dataset-updates.md#updates-from-derived-datasets).

The pairs `aggregate_temporal_period` supports: hourly into daily, weekly, monthly and yearly;
daily into weekly, monthly and yearly; dekadal into monthly and yearly; monthly into yearly; and
quarterly into yearly. Weekly data tiles nothing, because ISO weeks straddle months, quarters
and years. Several dekads in a month cannot be exported by labelling them monthly, since they
would produce duplicate destination keys. Calendar-quarter destinations are refused: they tile
arithmetically, but the standard process has no calendar-quarter period with which to produce
and record them. Nothing can be made finer than it is stored.

`aggregate_dekads(period="week")` is a separate, day-overlap-weighted transformation rather
than a tiling aggregation. Its weekly result can be exported ad hoc, or published as a derived
weekly dataset and then delivered by a pipeline on it.

When the graph aggregates, a destination period counts only when every source period inside
it is present. A sync that ends on the 14th does not produce that month: the job fails naming
the period, unless the export says `incomplete_periods: drop`, in which case the period is
left out and the rest is delivered. Execution provenance records each temporal aggregation
(its period, reducer and incomplete periods), so a declared `temporal_aggregation` is verified
against what ran, the way the spatial `aggregation` is. A derived dataset carries no such
record; its completeness is the derivation's concern.

A hand-written graph gets the same guard at `save_result`: a `period_type` coarser than the
result's spacing is refused with the `aggregate_temporal_period` step to add, instead of
collapsing several values onto one DHIS2 key. A `period_type` attribute on the data that does
not match the export's is also rejected.

### Declared dataset, aggregation and connection

The optional `dataset`, `org_units` and `connection` references, and the optional `aggregation`
declaration (`mean`, `sum`, `min`, `max` or `median`), describe the intended input and delivery.
They do not trigger any work. Synchronous and batch renders check them against execution
provenance where it holds an observation, and batch exports bind them to a manifest. The
dataset must match an observed source. The aggregation is checked when exactly one spatial
aggregation ran: the built-in `aggregate_spatial` with a `reduce_by_method` reducer, or
`aggregate_spatial_weighted` with a reducer string, as the built-in workflow does. With no
spatial aggregation, several, or another reducer, the aggregation cannot be attributed to the
result; it remains an unverified declaration and the manifest lists `spatial_aggregation_method`
as missing. A connection is not required to render or download a payload, but server-side
delivery needs a bound [named connection](#named-connections-for-server-side-plugins).

### Delivery in chunks

DHIS2 payloads are sent in chunks of at most 1,000 values, split the same way each time. Each
chunk's intent is saved before it is posted, and completed chunks are reused on recovery. An
uncertain POST without a task id is reported as `unknown` and never resent automatically.
Known asynchronous tasks are polled through DHIS2's `DATAVALUE_IMPORT` task summaries.
Corrupt or incompatible checkpoints stop recovery. Deliveries through the same export run one
at a time; different exports may still overlap in their destination keys, so operators must
coordinate those mappings. `submitted` counts attempted values, including uncertain writes,
rather than the full planned payload.

## See also

- [Workflows](../analysis/workflows.md) — reference for the `aggregate_to_dhis2_json` and `aggregate_to_chap_csv` workflows.
- [Export plugins](../plugins/exports.md) — the export plugin contract, saved results and delivery.
- [openEO](../analysis/openeo.md) — process graphs, export formats, and more examples.
