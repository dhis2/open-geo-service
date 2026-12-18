# Architecture

This document explains how the Open Geo Service is structured, why it is structured that way, and what the consequences are of each design decision. It is written for developers who will maintain or extend the platform over time.

---

## Core concepts

The platform has four first-class concepts. Understanding the distinction between them is the foundation for understanding everything else.

### Data source

A **data source** is an upstream dataset this instance can fetch. It is described by a **dataset template**, a YAML blueprint: raster templates in `rasters/`, vector templates in `vectors/`, table templates in `tables/`. Built-ins live in `open_geo_service/plugins/rasters/`, `open_geo_service/plugins/vectors/` and `open_geo_service/plugins/tables/` inside the package (loaded via `importlib.resources`). Custom ones live in the same folders under `plugins_dir`, set in `geoservice.yaml`, or come from an [installed plugin package](../plugins/packages.md). A data source has no state — it describes what _could_ be ingested, not what _has been_ ingested.

A raster dataset template defines:

- the dataset identifier and display metadata
- the variable name, units, and period type
- how to ingest the data (`ingestion.plugin` — a dotted path to a streaming plugin class)
- any data transformations applied inside the plugin before returning
- what sync strategy to use (`sync.kind`, `sync.execution`)

A vector dataset template names a `provider` (a `@feature_provider` function) and its `params` instead, and is fetched with `POST /features/{id}/refresh` rather than `POST /ingestions`. A table template names a table plugin and a schema, the columns its rows have, and is ingested with `POST /ingestions` like a raster (see [Table plugins](../plugins/tables.md)).

Templates are config, not code. If a template needs custom logic, the logic goes into a Python function referenced by dotted path from the YAML.

### Streaming ingest

Datasets are ingested via a per-period streaming contract. The plugin enumerates periods and fetches one period at a time as an `xarray.Dataset`; the store grid is inferred from the first fetched period. The framework handles resume, concurrency, store commits, artifact persistence, and publication.

The streaming engine lives in `open_geo_service.streaming`, while `open_geo_service.ingestions` is the application-facing layer that owns routes, artifact records, and publication state.

### Artifact

An **artifact** is the internal record of a completed data ingestion. It is the persistence layer — not a public API concept. Each ingestion produces exactly one artifact, which records:

- what data source it came from
- the exact spatial extent and time range that was materialized
- where the data lives, and its format: `icechunk` for a raster's Icechunk repository, `geoparquet` for a feature collection, `parquet` for a table
- when it was created
- whether it has been published

Multiple artifacts can exist for the same data source if data was ingested at different times (they form the version history). `/datasets` describes the newest artifact for a given `dataset_id`, published or not; the routes that serve published data (`/stac`, `/features`, `/tables`) serve the newest published one.

Artifacts are stored in the state database, `{data_dir}/state.sqlite3`, where `data_dir` is the path configured in `geoservice.yaml` (see [Data folder layout](data-folder-layout.md#the-state-database)). This is an internal implementation detail — consumers should never depend on artifact IDs or artifact paths directly.

Store paths are persisted relative to `data_dir` (`catalog/rasters/foo/data.icechunk`, see [Data folder layout](data-folder-layout.md)) and resolved to absolute paths when records are loaded, so the data directory stays portable: it can be moved, copied to another host, or written in a container at `/app/data` and read from the host. Records written before this convention hold absolute paths and are re-rooted onto the current `data_dir` on read, then rewritten in relative form on the next update. Stores kept outside `data_dir` are recorded as absolute paths.

### Managed dataset

A **managed dataset** is the public-facing view of the most recent artifact for a given template. It is what `/datasets` and `/stac` expose. When an operator ingests or syncs a dataset, the managed dataset view updates to reflect the new artifact — the public ID stays stable.

The relationship is: one template → many artifacts over time → one managed dataset (the latest).

### Extent

The **extent** is the spatial bounding box configured for this Open Geo Service instance. It is set once in `geoservice.yaml` and does not change at runtime. Every ingestion is automatically scoped to this extent — operators do not specify it per-request.

This is a deliberate design constraint: each instance serves one place. A Sierra Leone instance serves Sierra Leone. Multi-country coverage requires multiple instances.

---

## Operational ownership and access

Open Geo Service owns its operational capabilities, policy, and state. An instance must remain
operable on its own. Apps in other systems are optional clients of the Open Geo Service API:
they may provide their own presentation, mappings, and interaction flows, but
must not duplicate Open Geo Service lifecycle rules or maintain a parallel copy of operational
state.

Domain services and persistent stores are the source of truth. HTTP routes, the
built-in web console, and future host CLI commands must reuse those services rather
than implement separate lifecycle rules. External clients use the HTTP API.

### Built-in web surfaces

Open Geo Service owns two web surfaces with distinct purposes:

- **The web interface (`/app/`) provides public discovery.** It presents the instance,
  published data, available data sources, exploration tools, and documentation, and
  must remain useful on its own. It is a separate app on the public API; the API answers
  JSON only, and the root URL sends a browser on to `/app/`.
- **The same pages provide operator administration** to an operator: ingestion,
  synchronization, schedules and pipelines, through the same API any client uses (see
  [The web app](web-app.md)). The actions are closed to callers without an operator credential, and on a reader server.

See [Using the web interface](../interfaces/web-interface.md) for the available views and actions.

### Access boundaries

The access model distinguishes three classes:

| Access class | Intended responsibility |
| --- | --- |
| Public read | Discover and consume published datasets and instance metadata through the public API and the web interface. |
| Operator read and write | Inspect operational state and perform ingestion, synchronization, and lifecycle actions through the Open Geo Service API and the web interface. |
| Host operator | Configure the instance, including authentication, the server's role and schedule definitions, and perform host maintenance. |

Network-exposed operator reads and writes are protected by built-in authentication:
named tokens and OIDC sign-in, with every route in one table of tiers (public,
authenticated, operator). Operational diagnostics such as job errors must not be
treated as public merely because reading them does not mutate state. See
[Authentication](../security/authentication.md) for configuring it, and
[Authentication and authorization](../security/authentication.md) for the design.

Schedule definitions are kept in the state database, saved through the web interface or API. The instance-wide
clock switch and timezone remain in `geoservice.yaml`. See
[Scheduled dataset synchronization](../automation/scheduled-sync.md) for configuration, the
schedule API and the reload rules.

The current CLI starts the server. Commands for ingestion, job inspection,
and host maintenance are planned. Such commands must use the
shared domain services and may call them directly while the HTTP server is stopped.

Every write of a managed Icechunk store (ingestion, sync, and openEO jobs publishing a
managed dataset) holds the store's writer lock, so two writes of one store never overlap.
Other processes are kept out by the writer lease (see
[One writer per instance](../setup/instance-guide.md#one-writer-per-instance)), so the lock is held
within the writer only. A synchronous ingestion or sync request encountering an active
writer is refused with `409` before source data is fetched or written. An asynchronous request
has already returned `202` by that point, so its job fails with the same explanation instead.
An openEO job that reaches managed-dataset publication while the lock is held fails before
writing the target store, with an error explaining that another writer is active.

A native or openEO job also runs in at most one process at a time. If a process that is still
shutting down is executing a job, startup recovery in the new process leaves that job alone instead of
running it a second time, and watches it. If the old process finishes the job, nothing more
happens; if it exits without finishing, the new process takes the job over within seconds, as
it would have at startup. The operating system releases the job's lease when its process
exits, and a store's lock lives in the writer's memory, so a crash never leaves a store or job
locked.

Job, artifact and schedule records are rows of the state database, `{data_dir}/state.sqlite3`,
and each write is one transaction (see [Operational state (SQLite)](operational-state.md)).
They rely on one writer per instance, which the writer lease enforces: every write to a store or
a record takes or checks it, so a process that is not the writer is refused. See
[One writer per instance](../setup/instance-guide.md#one-writer-per-instance).

---

## Data lifecycle

```
Template (YAML)
    │
    │  POST /ingestions  (or  POST /sync; POST /features/{id}/refresh for a vector)
    ▼
Ingestion
    │    enumerate periods
    │    fetch missing periods (grid inferred from the first)
    │    raster: append each period to an Icechunk-backed Zarr v3 store
    │    vector: write the collection as GeoParquet
    │    table:  merge the rows into the table's Parquet file
    │
    │  compute coverage (spatial + temporal extent of actual data)
    ▼
Artifact (internal record)
    │
    │  publish=true
    ▼
Managed dataset (public API)
    ├── /datasets/{id}         — native metadata
    ├── /features/{id}         — a feature collection
    ├── /tables/{id}/rows      — a table's rows
    ├── /stac/{kind}/{id}/collection.json — STAC discovery
    └── /stac/rasters/{id}/data.icechunk/ — the Icechunk repository, beside it
```

The plugin owns source probing, period enumeration, and fetching one period as an `xarray.Dataset`. The framework owns job callbacks, artifact persistence, publication metadata, and all public API integration. Plugins do not need to know about Zarr conventions or STAC.

---

## Sync kinds

The `sync.kind` field in a template determines how a managed dataset is kept current.

| `sync.kind` | On each sync                            | Use when                                                          |
| ----------- | --------------------------------------- | ----------------------------------------------------------------- |
| `temporal`  | Append new time steps, or rematerialize | Historical record that grows over time (CHIRPS, ERA5-Land)        |
| `release`   | Rematerialize if a newer release exists | Versioned releases where each year/version is discrete (WorldPop) |
| `static`    | Never synced                            | One-time fixed dataset with no updates                            |

### The sync execution modes

Within `sync.kind: temporal`, two execution modes control what happens when new data is available:

- `append` — downloads only the missing time range and appends it to the existing artifact
- `rematerialize` — discards the existing artifact and rebuilds it from scratch

`append` is efficient for large historical datasets (avoid re-downloading years of data on each sync). `rematerialize` is appropriate when old data may change retroactively anywhere in the record. When a source only replaces its recent, preliminary periods, `append` with `sync.refresh_after` fetches just those again (see below).

### Preliminary periods

Some sources publish recent periods as a preliminary product and replace them with final values later: ERA5-Land and ERA5-Heat serve recent days computed from ERA5T, final about two months after the month in question. These sources do not mark which periods are preliminary, so each store records when every period was fetched instead, as the `fetched_at` coordinate along its time axis (see [Zarr and GeoZarr](zarr-and-geozarr.md#fetched_at-when-each-period-was-fetched)).

**The rule.** A template's `sync.refresh_after` (an ISO 8601 duration) says when a period's final version is expected: `final_after = end of period + refresh_after`. A sync fetches a period again when `fetched_at < final_after <= now`. Fetched again after that, its new `fetched_at` is past `final_after`, so each period is fetched at most twice, and a period that matured while no sync ran is replaced at the next one. Periods still inside the window are not fetched again: their preliminary values do not change in place. A period with no `fetched_at`, in a store written before it was recorded, counts as final, so a store that held ERA5T data before this existed is not corrected until it is ingested again. The window is read from the template at each sync, so changing it applies to existing stores. A period is fetched again only once, so choose `refresh_after` past the latest the provider finalises a period, not its usual lag: a period fetched again before its final version is out keeps its preliminary values for good, with no warning. A `fetched_at` more than an hour after now was written while the server clock ran ahead, possibly past `final_after` while the data was still preliminary, so such a period is fetched again with a warning once the clock is correct. A clock running behind only delays a refresh. `open_geo_service/shared/provisional.py` is where the rule is decided.

**The sync.** The planner reads `fetched_at` from the store and fetches the due periods first, from the earliest to the latest due one, then appends new periods as before, in one sync. A due period is written in place on level 0 (a Zarr region write), and a pyramid's coarser levels for it are recomputed by the kernel that extends them on append. The sync plan names the periods as `refresh_start` and `refresh_end`, and the update event a pipeline or derived dataset runs on starts from the first of them, so they carry the final values on.

**The API.** A managed dataset lists its preliminary periods in `provisional_periods`, with `fetched_at` and `final_after`. They are published like any other period.

### Availability clamping

Each plugin's `periods(start, end)` method is responsible for returning only periods that are actually available from the source. The sync planner calls `plugin.periods()` before deciding the sync action and uses the result to clamp `target_end` to what the plugin reports as available, avoiding jobs that would fetch nothing.

---

## Processes and jobs

### openEO process catalog

`GET /processes` serves the openEO process catalog — standard processes from `openeo-processes-dask` plus any `@process`-decorated plugin functions loaded from `plugins_dir/processes/`. Processes are executed via openEO process graphs submitted to `POST /jobs` (async batch) or `POST /result` (synchronous).

### Ingestion and sync

Ingestion and sync are domain operations with their own dedicated routes — they are not exposed as openEO processes.

```text
POST /ingestions                  → synchronous, or
POST /ingestions + Prefer: respond-async → 202 + Location: /ingestions/jobs/{id}

POST /sync/{dataset_id}           → synchronous, or
POST /sync/{dataset_id} + Prefer: respond-async → 202 + Location: /ingestions/jobs/{id}
```

### Job

A job is the operational state of one async execution. The same job runtime is shared between async ingestion, async sync, and openEO batch jobs (the latter tracked at `/jobs/{id}`; native ingestion/sync jobs tracked at `/ingestions/jobs/{id}`).

Successful native jobs may also contain domain events in their `events` field. These events are
persisted in the same update that marks the job successful, so consumers never observe an event
for failed work. An async sync that actually appends or rematerializes data records one
`dataset.updated` event with the dataset, artifact, executed action, the ranges of periods it
changed, and the coverage after it.
An up-to-date sync records no event. Derived dataset recipes and pipelines consume these durable
outcomes and submit openEO workflows. A deterministic job ID makes replay after restart
idempotent. A scheduled sync job persists an `automation.failed` or `automation.succeeded` event
with its final outcome, and a pipeline run one for each change it causes in the pipeline's health
(`automation.resolved` when an operator acknowledged the failure). These drive the
[failure alerts](../automation/scheduled-sync.md#failure-alerts).

Jobs provide:

- status tracking
- progress reporting
- cursor/checkpoint persistence
- cancellation
- retry and recovery after restart
- a durable result or error record

---

## The plugin contract

Each kind of plugin has a narrow contract, and the framework handles everything else. The [Plugins](../plugins/index.md) pages describe each one:

| Plugin | What it adds | Guide |
| --- | --- | --- |
| Raster data source plugin | A `BaseDatasetPlugin` subclass that lists a source's periods and fetches one at a time | [Raster plugins](../plugins/rasters.md) |
| Feature provider | A `@feature_provider` function that returns a feature collection as GeoJSON | [Vector plugins](../plugins/vectors.md) |
| Table plugin and schema | A `BaseTablePlugin` subclass that fetches rows, and a schema that declares their columns | [Table plugins](../plugins/tables.md) |
| Process | A `@process` function, callable in any openEO process graph | [Process plugins](../plugins/processes.md) |
| Workflow | A saved openEO process graph with parameters, run by id | [Workflow plugins](../plugins/workflows.md) |
| Export | A plugin that renders a result for another system, and can deliver it as a pipeline destination | [Export plugins](../plugins/exports.md) |

Plugins live in `plugins_dir` or in a [plugin package](../plugins/packages.md). The two below are the contracts the framework relies on most.

### Streaming plugin

```python
from open_geo_service.streaming import BaseDatasetPlugin


class MyStreamingPlugin(BaseDatasetPlugin):
    async def periods(self, start: str, end: str) -> list[str]: ...

    def fetch_period(self, period_id: str, bbox: list[float], **params) -> xr.Dataset:
        # A plain (blocking) method run in a worker thread, or `async def` for a
        # natively-async source. The grid is inferred from the first fetched period;
        # a projected source sets a `crs` class attribute.
        ...
```

Responsibilities are split: the plugin knows the source; the orchestrator owns resume, concurrency, and store commits; `open_geo_service.ingestions` owns artifacts, publication, and API responses.

Multiple YAML templates can reference the same plugin class and differentiate via `ingestion.params`. This is the intended pattern for sources that expose multiple variables:

```yaml
# era5_land_cds.yaml: era5land_temperature_daily
ingestion:
  plugin: open_geo_service.plugins.rasters.era5_land_cds.ERA5LandCDSDailyFromHourlyPlugin
  params:
    variable: t2m
    temporal_aggregation: mean

# era5_land_cds.yaml: era5land_precipitation_daily
ingestion:
  plugin: open_geo_service.plugins.rasters.era5_land_cds.ERA5LandCDSDailyFromHourlyPlugin
  params:
    variable: tp
    temporal_aggregation: sum
```

### Named openEO process (`@process`)

```python
from open_geo_service.process import process


@process(summary="My custom index")
def my_index(data: xr.DataArray, thresh: float = 0.5) -> xr.DataArray:
    """Compute a custom climate index."""
    return (data > thresh).astype(float)
```

Functions decorated with `@process` and placed in `plugins_dir/processes/` are registered as named openEO processes. They appear in `GET /processes` and are callable directly by `process_id` in any openEO process graph. Parameter types and defaults are derived from the function signature.

---

## GeoZarr root attributes

Every zarr artifact must have GeoZarr root attributes for map rendering to work correctly. These are written into `zarr.json` at the store root:

- `spatial:bbox` — `[xmin, ymin, xmax, ymax]` in the native CRS
- `spatial:shape` — grid size as `[height, width]`
- `spatial:dimensions` — row/column axis names in array order, `["y", "x"]`
- `spatial:transform` — the affine `[stepX, rotX, originX, rotY, stepY, originY]` that places the grid
- `proj:code` — the CRS EPSG code (e.g. `EPSG:32633` for UTM, `EPSG:4326` for WGS84)
- `zarr_conventions` — GeoZarr convention declaration

---

## Artifact deduplication and version history

When a new ingestion request arrives, the framework plans against the periods already committed in the managed store:

- same `dataset_id`
- same bbox (from the configured extent)
- the contiguous union of committed and requested source-valid periods

If the union extends forward, only missing periods are appended. A non-adjacent request also fetches the intervening source-valid periods. If the union starts before existing coverage, or the committed coordinate is gapped or out of order, the framework rematerializes the union on a temporary branch of the same Icechunk repository and moves `main` to it only after successful validation and normalization, so readers never see a partial store. `request_scope` records what the caller asked for; artifact `coverage` records the cumulative realized store.

The artifact store keeps the full history of records for sync deduplication and provenance. Old artifacts are not deleted automatically. Each record is a row of the state database, so a write changes only its own row however many there are.

---

## What the framework guarantees

Plugin code (raster data source plugins, `@process` functions) can rely on the following being handled automatically by the framework:

| Concern                                                       | Where handled                                    |
| ------------------------------------------------------------- | ------------------------------------------------ |
| Coordinate name normalisation (`lat` → `y`, `time` → `t`)     | `normalize_period` / `normalize_dim_layout`      |
| Axis order `(…, y, x)` and `y` descending                     | `normalize_dim_layout` / `normalize_y_direction` |
| Longitudes rolled to −180…180 for geographic data             | `normalize_longitudes`                           |
| CRS kept consistent with the coordinates (never reprojected)  | `resolve_store_crs`                              |
| Zarr time-coordinate chunking (bounded for browser axis reads) | `ensure_time_coordinate_chunking`                |
| Multiscale pyramid generation (when nx × ny > 1024×1024)      | `write_to_icechunk_store`                        |
| GeoZarr root attributes (`spatial:transform`, `proj:code`, …) | `grid_geometry` / `write_geozarr_attrs`          |
| Artifact coverage computation                                 | `_coverage_from_dataset`                         |
| Artifact record persistence                                   | `_store_artifact_record`                         |
| STAC publication                                              | `publish_artifact_record` if `publish=true`      |
| STAC catalog, written to `catalog/` on each records write     | `write_catalog_after_change`                     |

Plugin code only needs to produce data. Everything else is the framework's responsibility.

---

## Consequences of design choices

### Single extent per instance

Each instance is configured for one place. This keeps the data model simple (no per-artifact extent tags) and the zarr stores small (country-scale downloads rather than global). The trade-off is that a national ministry with sub-national data needs either runs multiple instances or configures a single instance at national extent.

### Temporal gaps are not allowed

Ingest and sync enumerate the complete source-valid union before writing. A forward request fills any intervening periods, while an earlier or already-gapped shape is rematerialized in ascending order. This is a deliberate constraint: downstream consumers (DHIS2, Chap) depend on continuous, monotonic time series and should not receive data with silent gaps.

### The append execution mode avoids re-downloading history

`append` writes only the source-available periods missing from the committed Icechunk store. The committed store is authoritative for existing history, while a temporary Icechunk branch preserves the pre-ingest snapshot until normalization and artifact registration succeed. Earlier requests, gaps, and release-style updates instead build a complete sibling replacement.

### Empty periods at the end of a run are not stored

A source can list periods before their data is written. dynamical.org's CHIRPS3 mirror extends its time axis to the day of each update first and writes the data minutes later, so for those minutes it lists several days with no values; ERA5-Heat once listed a day whose every hour was NaN. A sync resumes after the newest stored period, so storing such a period would keep it empty for good.

The orchestrator therefore writes every period as usual, and checks each for values that are all missing (NaN, or the variable's `_FillValue`). Whether an empty period E is kept depends on what follows it in the run:

1. **A later period L has data.** E and every empty period up to L are empty for a reason of their own, such as water or cloud over the whole extent, and are kept.
2. **No later period has data.** The source has not filled them yet. Before E is written, the periods before it are committed. When the run ends, the branch the run writes to is reset to that snapshot, as a failed sync is rolled back. The periods before E are kept, and a later sync fetches the rest again. Readers of a published dataset open `main`, which moves only when the sync finishes, so they never see E.

In case 2 the sync still succeeds, with a warning in its message and the log naming the periods held back: for a source such as dynamical.org this happens on every sync that lands in its update window, and the dataset still advances to the last period with data, so it is not a failure. A source that never fills a listed period shows as a dataset whose end stops advancing, with the same warning on every sync.

The reset also runs when the run fails or is cancelled part way, so empty periods are never left at the end of the store. The newest period of a run that is truly empty is held back until a later period is listed, then written.

These rules apply to new periods, in an initial ingest or a sync. A preliminary period fetched again for its final values (see [Preliminary periods](#preliminary-periods)) is long published, and is written as it comes back.

A workflow result saved as a dataset (`save_result` with a `dataset_id`) follows the same rule for its new periods. The periods at the end of the result where the values of every variable are all missing, and that come after the dataset's last stored period, are left out before anything is registered or written, in a full rewrite and in a merge alike, and the job's log names them with a warning. Typically the workflow's range reached past its input's last day, or a reducer that refuses incomplete periods, such as xclim's `prcptot`, turned a month missing its last day into an empty one. Periods the dataset already holds are written as computed, empty or not, so a merge replaces their old values and a rewrite does not shorten a published dataset; a dataset's first write has none, and leaves out every empty period at its end. A result with no values at all is refused, unless it is merged into an existing dataset; a merge left with no period to write writes nothing and the job succeeds with a warning. A derived dataset's next refresh starts at the period after its last stored one when its range would start later, as a sync does, so the periods left out are computed again. Empty periods before the last one with values are kept, as in an ingest.
