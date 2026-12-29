# Pipelines

A pipeline delivers results to another system without anyone starting it. It takes a
[workflow](../analysis/workflows.md), the datasets it reads and a destination, such as a health information
system, and runs the workflow each time one of those datasets updates, or when you start it by
hand. A dry run checks the whole path before anything is sent, and every run is kept in a
history, with what it delivered and what went wrong. Set pipelines up on the **Pipelines** page
of the [web interface](../interfaces/web-interface.md#pipelines-and-schedules-apppipelines) or through the API.

A derived dataset is kept current by its recipe instead of a pipeline (see
[Derived datasets](../datasets/derived-datasets.md#keep-a-derived-dataset-current-with-a-recipe)). For a
step-by-step setup of a pipeline that delivers values per district, see
[DHIS2 and Chap](../integrations/dhis2-and-chap.md).

## What a pipeline is

A **workflow** is a reusable, parameterized sequence of processes that defines how data is
transformed or analyzed. A **pipeline** is a managed configuration that connects one workflow to
its inputs and a destination, governing when it runs, how results are delivered, and how
execution is monitored. The pipeline holds no processing of its own: it names a registered
workflow and binds its arguments, names an export plugin as its destination with that plugin's
settings, and sets a delivery mode and policy. Several pipelines can use the same workflow with
different arguments, destinations and policies.

```yaml
id: rainfall-to-dhis2
name: Monthly rainfall to DHIS2
workflow:
  id: aggregate_by_features
  arguments:
    dataset_id: era5land_precipitation_monthly
    geometries: { from_features: districts }
    method: mean
destination:
  plugin: dhis2
  settings:
    connection: national_hmis
    data_set: BfMAe6Itzgt        # optional, checked for period type and assignment
    series:
      - data_element: LeePHYkZwBk
delivery:
  mode: dry_run                  # dry_run | live | paused
  policy: on_update              # on_update | manual
```

The workflow's arguments are checked against its declared parameters: unknown, missing or
ill-typed arguments are refused with the reason. A feature collection is bound with
`{from_features: <id>}` and pinned to its current version when a run
is submitted.

## Which workflows a pipeline runs

A pipeline supports workflows that meet a narrow contract. It is a limit of what pipelines
support, not of workflows in general:

- exactly one `temporal-interval` parameter is left unbound, and every run fills it with its own
  interval (bind any other interval parameters explicitly);
- the workflow returns data and does not end in its own `save_result`, because a pipeline saves
  through its destination;
- a source dataset is a parameter declared with `subtype: collection-id`. It is checked to be
  published, and its updates start runs. A pipeline that runs on updates must bind one; a
  dataset passed through a plain string parameter is not recognised as a source. The parameter
  takes a raster unless its schema says `itemType: table`; the form offers, and the check
  accepts, only datasets of that kind.

Of the built-in workflows `aggregate_by_features`, `aggregate_classes_by_features` and `values_from_table` meet it: the
`aggregate_to_*` workflows save their own result, and the climate normal, anomaly and dekad workflows write a
managed dataset. The create form lists only the workflows that meet the contract.

## Destinations

The destination's settings belong to the export plugin. The plugin validates them, compiles
them into the named export the pipeline's results are saved and delivered through, and runs its
own destination checks. The `table` destination keeps the result in this instance as a table
dataset, and checks that its id is free and the workflow binds one registered feature collection
([Read table datasets](../reference/api.md#table-datasets)). For DHIS2 these are the connection, the data element and data set UIDs,
that the dataset's cadence is a DHIS2 period, that the organisation units come from a DHIS2
collection fetched over the same connection, and, when a data set is declared, its period type,
data elements and organisation-unit assignments. The pipeline core knows none of this.

## Creating a pipeline

The create form is driven by the same metadata: choose a workflow and a destination, and the form
shows a field per workflow parameter (a dataset list, a feature collection list, a choice, a value,
or JSON for anything else) and per destination setting. A setting whose values live at the
destination is searched there: for DHIS2, the data set and each data element are chosen by name
from the connected instance, the data elements narrowed to the chosen data set, and the UID is what
gets stored; an id can still be pasted. Three links open the form prefilled, for an operator only:
**Create pipeline** on a raster's page binds that dataset; **Send to DHIS2** on the page of a table
dataset with a period runs `values_from_table` on it with the `dhis2` destination, bound to the feature collection
its provenance names; and **Keep it up to date** on the page of a workflow a pipeline can run
chooses the `table` destination, unless the workflow reads a table already, and on a run of it
binds the run's inputs too. **Save** validates before it stores and refuses a pipeline that fails
any check, keeping the form. The validation also reports how each source dataset is kept current:
the pipeline owns no sync clock, and resolves the names of the stored ids, which the pipeline's
page and its edit form show beside them. **Re-check** repeats the validation.

## Dry run and going live

A **dry run** executes the exact graph a run would submit over a bounded range, renders it through
the destination and, where the destination supports it, submits it as a dry run (DHIS2 validates
with `dryRun=true` and stores nothing). A passed dry run approves the bindings it ran on: the
workflow reference and arguments, the workflow's own definition, and the destination settings.
Changing any of them needs a new dry run before live delivery; renaming the pipeline or switching
its mode does not. **Go live** re-runs every check, the destination's included, and needs that
approval.

## Runs

A run starts with **Run once** over a chosen interval, **Run again** for a failed run, or a
source dataset update for a pipeline whose policy is `on_update`. Each run is an openEO batch job
of the workflow, as it was when the run was submitted, and its result is delivered under the
run's idempotency key, so a repeated completion or a restart does not deliver twice.

Each run moves through these states; the page shows them and the action each needs:

| State | Meaning | What happens next |
|---|---|---|
| submission `pending` | stored, job not created yet | retried automatically, up to 5 attempts |
| submission `failed` | refused (an invalid graph), or the attempts ran out | terminal: **Run again** |
| job `error`, `canceled`, deleted | the job ended without a result (the job service already retried transient failures) | terminal: **Run again** |
| delivery `awaiting` | the job is running, or a transient hand-off failure is being retried | handed off when the job finishes; retried automatically, up to 5 attempts, always under the same idempotency key |
| delivery `held` | the pipeline was paused, or a live result waits for the pipeline to be live with the same approved bindings | released automatically on resume once eligible; **Deliver** for a held dry run |
| delivery `failed` | the hand-off was refused (a changed export, a missing result) or its attempts ran out | **Deliver** retries it under the same key, so nothing is sent twice |
| delivery `submitted` | handed to the delivery framework, not yet delivered | the delivery job's outcome is recorded on the run: `delivered` (or `validated` for a dry run) confirms it; `partial` (conflicts), `rejected`, `unknown` (no answer after sending, or the delivery job's record is gone), `failed` and `cancelled` need an operator: **Send again** where that is safe, or **Checked at the destination**, which records `acknowledged` and sends nothing |

Open Geo Service recovers the automatic states at startup and every 15 minutes. **Send again**
is the only way a payload is sent a second time: an operator action, only for a delivery that
ended unconfirmed, and only where the destination declares that a repeat is harmless, as DHIS2
does. Elsewhere, check what arrived at the destination, then acknowledge the delivery or run the
interval again. How runs are submitted, recovered and retried, and the rules **Send again**
follows, are in [Automation internals](automation-internals.md#pipeline-runs-and-deliveries).

## Runs on dataset updates

An update lists the ranges of periods it changed (`changes`, see
[Workflow automation](dataset-updates.md)), and the pipeline starts one run per range, not
one over the dataset's whole coverage:

- an *append* lists the periods it added;
- a sync that replaces preliminary periods with final values (see
  [Preliminary periods](../reference/architecture.md#preliminary-periods)) lists them as a range of their own,
  so their final values reach the destination without rerunning the periods in between;
- a *rewrite* (a new store or a rematerialisation) may have changed any period, and lists the
  whole coverage after it;
- a derived dataset's refresh lists the periods it recomputed, the ranges its input changed.

The runs of one update are recorded together, with the decision on it. Any other revision of
past data at the source is followed only if the dataset is rematerialised; run that interval by
hand. Each range's ends are passed to the workflow as the update gives them.

Each pipeline keeps a durable checkpoint of the updates it has decided on, written in the same
write as the run an update starts. What happens to an update:

- **run**: at most once per pipeline, whatever the mode, retries or restarts. Pruning the run
  history does not change that: the checkpoint, not the history, records the decision;
- **ignored**: an update for another dataset, or older than the moment the pipeline started
  running on updates with its current mode and bindings. Switching mode or changing the workflow
  or destination moves that moment, so earlier updates are never delivered live or run with other
  bindings;
- **not run, and listed**: the pipeline refused it (invalid, or changed since it was validated:
  re-check, then run its interval by hand), it names no interval, starting its run failed for a
  reason that cannot pass (a missing feature collection, an unresolvable export), a transient
  failure persisted over 5 attempts, it arrived while the pipeline was paused, or it arrived after
  the checkpoint had passed its time. The page lists these with their interval under **Updates
  not run**; none is run later by itself. The list is bounded to the 50 most recent: it is a
  worklist for an operator, not an audit trail. When older entries are discarded, the pipeline
  counts them and records the time of the newest discarded update, and the page says so; the
  updates themselves remain in the native job history;
- **retried**: starting its run failed for a transient reason. It stays undecided, holds the
  checkpoint back and is tried again at the next start, up to 5 attempts.

A destination that cannot be reached does not stop an update's run: starting a run never
contacts the destination, and its delivery retries transient failures. Updates that arrive while
paused are not run on resume: the checkpoint starts afresh, and the page lists them so an operator
can run their intervals.

How the checkpoint moves forward at startup, and the limits of its guarantee, are in
[Automation internals](automation-internals.md#the-update-checkpoint).

## Pause and resume

**Pause** stops new automatic runs and holds deliveries: a job already running finishes and keeps
its result, and the delivery it owes is held. An operator can still run and deliver a dry run
while paused. Resuming releases what is eligible: held dry-run deliveries on any resume, held live
ones once the pipeline is live again, approved for the bindings they were computed with. Resuming
does not replay the updates that arrived while paused; run their interval by hand. A scheduled
release time is not supported.

## Delete a pipeline

**Delete** removes the pipeline and its run history after a confirmation; jobs and deliveries
already made are kept. Everything on the page is also in the API: see
[Pipeline records and the API](automation-internals.md#pipeline-records-and-the-api) and the API
reference.
