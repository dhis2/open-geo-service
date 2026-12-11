# Derived datasets

A derived dataset is computed from other datasets by a workflow rather than fetched from a
source: a rainfall anomaly, a climate normal, the change between two periods. Many built-in data
sources are derived. A derived dataset's template has no `ingestion.plugin`, unlike an
[ingested one](../extend/raster-data-sources.md#ingestable-datasets), since there is nothing upstream
to fetch: the workflow writes the data with `save_result`, and the template names that
workflow with `produced_by`:

```yaml
- id: chirps3_precipitation_monthly_normal_1991_2020
  sync:
    kind: static
  produced_by: climate_normal
```

A workflow id records where the data comes from, so a reader can get from the dataset to the way
it is made, and `GET /data-sources` reports it. A template that declares `produced_by` beside
`ingestion.plugin` is rejected at registration, since a dataset is either fetched or produced.

## Keep a derived dataset current with a recipe

Give `produced_by` the whole recipe instead, and Open Geo Service can run it:

```yaml
- id: era5land_precipitation_monthly_anomaly_1991_2020
  sync:
    kind: static
  produced_by:
    workflow: climate_anomaly
    arguments:
      observed_dataset_id: era5land_precipitation_monthly
      normal_dataset_id: era5land_precipitation_monthly_normal_1991_2020
      variable: tp
    refresh_on: observed_dataset_id
```

- `arguments` are the fixed parameters that define the product. Changing one makes another
  dataset, with another id.
- `output_dataset_id` is not given: Open Geo Service passes the template's own id. A recipe's workflow must
  declare that parameter and publish its result through it, with `save_result` as Zarr and
  `dataset_id: {from_parameter: output_dataset_id}`, as `climate_normal`, `climate_anomaly` and
  `temporal_change` do.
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
  `arguments`, as for a normal. Open Geo Service checks such a recipe at startup but never runs it; an
  operator runs the workflow when the dataset is needed.

Only a derived dataset that exists is kept current: create it once by running the workflow over
its input's full coverage. A built-in recipe therefore does nothing on an instance that never
created its dataset. The run that creates it covers the input's updates before it, so the first
refresh comes with the input's next update. Each refresh is an openEO batch job, listed under
`GET /jobs` with the title `Refresh <dataset id>: <range>`. It runs the workflow as defined when
it was submitted. One refresh of a dataset runs at a time, since each writes the same store:
those for later ranges or updates wait as created jobs and start in order as each finishes.

A refresh recomputes the whole history instead, replacing the store, in two cases: the recipe or
the workflow changed since the last refresh (at startup, or at the input's next update for a
workflow edited while Open Geo Service runs), and after a refresh that failed or was cancelled,
whose periods were never written (at the input's next update, or at startup). A failed refresh
is not retried by itself beyond its job's attempts. Updates missed while Open Geo Service was
stopped, or whose refreshes a stop left part-created, are caught up at startup.

The recipe is checked at startup, against the registered workflows: an unknown workflow or
argument, a missing argument, a time range set where `refresh_on` should fill it (or left open
without `refresh_on`), a workflow that does not publish through `output_dataset_id`, a
`refresh_on` dataset that no template declares, and a chain of recipes that leads back to
itself each refuse startup with the reason. A refreshed dataset's update
starts the pipelines on it, so a pipeline can deliver the anomaly each time its source syncs.
