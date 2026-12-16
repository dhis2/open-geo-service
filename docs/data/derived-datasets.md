# Derived datasets

A derived dataset is computed from other datasets by a workflow rather than fetched from a
source: a rainfall anomaly or a climate normal, say. Its template has no `ingestion.plugin`,
unlike an [ingested one](../extend/raster-data-sources.md#ingestable-datasets), since there is
nothing upstream to fetch: the workflow writes the data with `save_result`.

Open Geo Service ships data sources and the workflows that derive products from them, but no
derived datasets: each instance chooses its own inputs, reference period and ids. There are two
ways to make one:

- **Run the workflow once.** Submit it as a batch job (see
  [Workflows](../analyse/workflows.md#climate-normals)). If no template has the output id,
  `save_result` registers one from the result.
- **Define it in a template** in the instance's `plugins_dir/rasters/`, with a recipe in
  `produced_by`. The dataset then has a data source page it can be created from, and a recipe
  with `refresh_on` keeps it current.

This file defines a monthly rainfall normal over 1991-2020 and the anomaly measured against it,
both from the CHIRPS3 monthly data source. Ingest `chirps3_precipitation_monthly` for 1991 to now,
create the normal from its data source page, then the anomaly:

```yaml
# plugins_dir/rasters/rainfall.yaml
- id: rain_monthly_normal_1991_2020
  name: Rainfall monthly normal (CHIRPS3, 1991-2020)
  short_name: Rainfall normal
  description: The mean CHIRPS3 monthly rainfall total for each calendar month over 1991-2020.
  variable: precip
  period_type: climatology
  sync:
    kind: static
  units: mm
  license: CC-BY-4.0
  providers:
    - name: UCSB Climate Hazards Center
      url: https://www.chc.ucsb.edu/data/chirps
  produced_by:
    workflow: climate_normal
    arguments:
      dataset_id: chirps3_precipitation_monthly
      variable: precip
      temporal_extent: ["1991-01-01", "2020-12-31"]
      frequency: month
  display:
    colormap: blues
    range: [0, p98]

- id: rain_monthly_anomaly
  name: Rainfall monthly anomaly (CHIRPS3, vs 1991-2020 normal)
  short_name: Rainfall anomaly
  description: >-
    A month's CHIRPS3 rainfall total minus its 1991-2020 normal. Negative is drier than usual,
    positive wetter.
  variable: precip
  period_type: monthly
  sync:
    kind: static
  units: mm
  license: CC-BY-4.0
  providers:
    - name: UCSB Climate Hazards Center
      url: https://www.chc.ucsb.edu/data/chirps
  produced_by:
    workflow: climate_anomaly
    arguments:
      observed_dataset_id: chirps3_precipitation_monthly
      normal_dataset_id: rain_monthly_normal_1991_2020
      variable: precip
    refresh_on: observed_dataset_id
  display:
    colormap: RdBu
    midpoint: 0
```

A daily normal is made the same way from any daily data source, such as
`chirps3_precipitation_daily` or `era5land_temperature_daily`: set `frequency: dayofyear`, with
`smoothing_window: 31` for the WMO smoothing. The whole reference period must be ingested first,
30 years of daily data.

`produced_by` may also hold just the workflow's id (`produced_by: climate_normal`). That records
where the data comes from, and `GET /data-sources` reports it, but such a dataset cannot be
created from its page. A template that declares `produced_by` beside `ingestion.plugin` is
rejected at registration, since a dataset is either fetched or produced.

## Keep a derived dataset current with a recipe

- `arguments` are the fixed parameters that define the product. Changing one makes another
  dataset, with another id.
- `output_dataset_id` is not given: Open Geo Service passes the template's own id. A recipe's workflow must
  declare that parameter and publish its result through it, with `save_result` as Zarr,
  `dataset_id: {from_parameter: output_dataset_id}` and `publish` left out or `true`, as
  `climate_normal` and `climate_anomaly` do.
- `refresh_on` names the argument holding the dataset that drives this one. When that dataset
  updates, by a sync or by another recipe, Open Geo Service runs the workflow again over each range
  of periods the update changed (see [Workflow automation](../automate/dataset-updates.md)), filling the
  workflow's one temporal-interval parameter, which the recipe leaves out, and writes those
  periods into the dataset. Updates of the other datasets it reads, such as the normal above, do
  not refresh it. Use it only for a workflow that computes each period from the same periods
  of its input, as an anomaly does: one that needs other periods (SPI, totals over time,
  normals) gets wrong values this way (see the
  [limitation](../automate/dataset-updates.md#when-an-update-is-announced)).
- Without `refresh_on` the recipe has a fixed range: set the temporal-interval parameter in
  `arguments`, as for a normal. Open Geo Service checks such a recipe at startup and runs it only
  when an operator asks.

A recipe can run any registered workflow that publishes through `output_dataset_id`, including
one the instance defined itself.

A template with a recipe is listed as ingestable, and an operator creates its dataset the way a
fetched one is ingested: from its data source page, or with `POST /ingestions` and the template's
id. Open Geo Service runs the recipe as an openEO batch job and answers `202` with the job in the
`Location` header: `/jobs/{id}`, an openEO job, where a fetched data source answers with an
ingestion job under `/ingestions/jobs/{id}`. A recipe with `refresh_on` runs over its input's
whole coverage and replaces the dataset; one without runs over the range it fixes. Every dataset
the workflow loads must be loadable first, such as the normal an anomaly compares with as well as
its input. These are read from the workflow with the recipe's arguments and the workflow's
defaults filled in, so a dataset the workflow names itself counts too, as does the `refresh_on`
dataset, whose coverage sets the range. One read by
`load_collection` or `load_table` must be published, and a feature collection read by
`load_features` or bound with `from_features` must be ingested. Otherwise the request is refused
with `409`, and the data source page and list say what the recipe is waiting for. A run also
checks that its workflow still publishes, since it can be edited after startup. `start`, `end`,
`overwrite` and `publish: false` are refused: every run covers the
whole range and replaces the dataset, and the workflow always publishes. A narrower run would
leave periods computed by different runs, perhaps of different recipes, side by side. Running it
again later computes it again the same way.

Only a derived dataset an operator asked for is kept current, so a recipe does nothing on an
instance that never created its dataset. The run that creates it covers the input's updates
before it, and an update that arrives while it runs waits behind it. If that first run fails or
is cancelled, the refreshes waiting behind it are dropped and later updates are not acted on:
the next attempt is the operator's. Each run is an openEO batch
job, listed under `GET /jobs` with the title `Run <dataset id>: <range>` for one an operator
asked for and `Refresh <dataset id>: <range>` for one after an update. It runs the workflow as
defined when it was submitted. One run of a dataset happens at a time, since each writes the same
store: the others wait as created jobs and start in order as each finishes.

A refresh recomputes the whole history instead, replacing the store, in two cases: the recipe or
the workflow changed since the last refresh (at startup, or at the input's next update for a
workflow edited while Open Geo Service runs), and after a refresh that failed or was cancelled,
whose periods were never written (at the input's next update, or at startup). A failed refresh
is not retried by itself beyond its job's attempts. Updates missed while Open Geo Service was
stopped, or whose refreshes a stop left part-created, are caught up at startup.

A `refresh_on` dataset that no template declares, or a chain of recipes that leads back to
itself, refuses startup with the reason: both are wrong in the templates themselves. The recipe
is also checked against its workflow, at startup and before every run, since a workflow can be
edited through the API: an unknown workflow or argument, a missing argument, a time range set
where `refresh_on` should fill it (or left open without `refresh_on`), a workflow that does not
publish through `output_dataset_id`, or a workflow it calls that is gone or calls itself. Such a
recipe is logged as a warning at startup and is not run, its data source shows *Invalid
workflow* with the reason, and `POST /ingestions` refuses it with `409`. A refreshed dataset's
update starts the pipelines on it, so a pipeline can deliver the anomaly each time its source
syncs.
