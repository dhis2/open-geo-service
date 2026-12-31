# Using the web interface

Every Open Geo Service instance ships with a small built-in web interface — no
separate application to install. Once the instance is running, open its root URL
(`http://127.0.0.1:9000` by default): a browser is sent on to the interface at `/app/`, which
links to everything below. The interface's pages are under `/app/`; every other address is the API,
which answers JSON.

| Page           | URL       | What it does                                                                       |
| -------------- | --------- | ---------------------------------------------------------------------------------- |
| Overview       | `/app/`   | Instance overview, the datasets it holds and can add, and the workflows it offers  |
| **Map viewer** | `/app/map` | View published datasets on an interactive map                                    |
| **Table viewer** | `/app/table` | List the stored rows of a published table or feature collection                |
| openEO editor  | `/openeo/` | The openEO Web Editor, served by the instance and connected to it                 |
| API docs       | `/docs`   | Interactive Swagger documentation for the REST API                                 |

The interface is intended for operators setting up and curating an instance. Everything
it does is also available through the REST API, so the same operations can be scripted or
scheduled — see the [API reference](../reference/api.md).

---

## The overview and the collections

Every page carries the same navigation on the left (a row of tabs on a narrow screen), and each
entry is a page of its own, an address that can be bookmarked and shared. Datasets has
two tabs, **Datasets** and **Schedules**.

| Page                      | What it shows                                                                                                                      |
| ------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| **Overview** (`/app/`)    | The instance's extent on a globe, counts of its datasets, of all it can hold and of workflows, the data its datasets store, plus access mode and version |
| **Datasets** (`/app/datasets`) | The data this instance holds or is adding, with temporal coverage and status |
| **Add a dataset** (`/app/add-dataset`) | The datasets this instance can add, in a window over the Datasets page, opened with **Add dataset**. Selecting one opens its [dataset page](#the-dataset-page-appdatasetsdataset_id), which has the form that adds it |
| **Schedules** (`/app/schedules`) | A tab of Datasets: when each dataset is checked for new data |
| **Workflows** (`/app/workflows`) | Each workflow and what it makes, a published dataset or an exported file; one that can be run from its page is tagged *Run here*. Datasets saved by openEO jobs, and those of workflows not registered here, are listed below the workflows |
| **Processes** (`/app/processes`) | Opened from **processing steps** in the Workflows page's introduction, in a window over it: the steps workflows are made of, to look up, tagged by origin and filterable by it |
| **Pipelines** (`/app/pipelines`) | The pipelines that run a workflow on each update, or by hand, and send the result on, each with its diagram |

**Go to openEO Editor**, at the top of the Workflows page, opens the
openEO editor, which runs any workflow and is where new ones are written. A workflow saved there is
listed on the Workflows page, to whoever saved it and to operators.

The overview counts the collections and links to them rather than listing them, so the root
stays small however much the instance holds.

The Datasets list can be searched and filtered, and the search and filters are kept in the address,
so a filtered list can be shared. It can be shown as **tiles** or as a **list**, and narrowed to the
*primary* datasets, fetched from a provider, or the *derived* ones, computed from other datasets,
which are tagged *derived*.

A dataset is listed from the moment someone starts adding it, tagged *adding*, and becomes an
ordinary entry when its data has arrived, without reloading the page. If the first attempt fails it
stays listed, tagged *failed*, for operators, who can open it to see why and try again.

**Add dataset** offers rasters, feature collections and tables by name with their provider,
description and details, searched and filtered by provider, type and period. Datasets it already
holds are in their place in green, tagged *added*, and those it is adding greyed out, tagged
*adding*; one whose first attempt failed is tagged *failed*, for operators. Each opens its page. The
[variants](../plugins/rasters.md#variants) of a dataset, such as its monthly totals, are listed on its tile
under *Also available*, each with its own tag, and the tile is green only when all of them are added. A derived dataset whose
template holds a recipe is offered too, tagged *derived*, with the workflow that computes it in
place of the provider. A warning above its title says *missing workflow* or *invalid workflow* when the recipe cannot run as it stands. The former Data
sources address, `/app/data-sources`, leads here.

Each dataset shows its thumbnail, source, a short description, publication status, period,
temporal coverage and units. A dataset ingested before thumbnails existed shows its colour
scale instead, until its next sync renders one. A table drawn over the features it reports on
shows its latest period, in the colours the map viewer uses, from the next write that changes its
rows; any other table shows a picture of a table.

### The API page (`/app/api`)

The API page is built from the instance's own OpenAPI schema, so it lists the endpoints that
instance actually serves, grouped by area — datasets, ingestion, sync, Zarr and Icechunk
access, STAC, openEO, and the rest — each with what it does. It also links the STAC catalogue,
the openEO capabilities and collections, the Swagger documentation and the OpenAPI schema. On
a reader server the endpoints that refuse are marked.

### The workflow page (`/app/workflows/{workflow_id}`)

Selecting a workflow opens its page, which says whether it publishes a dataset or exports a file
and has three tabs. **Description** has what it does, including its usage example, the datasets it
has produced on this instance, and the derived datasets whose recipe runs it again when their input
is updated. **Parameters** lists its parameters with their types and defaults, and **Run** runs it.
The open tab is kept in the address (`?tab=run`). The process graph itself is at
`/process_graphs/{workflow_id}`.

A workflow a pipeline can run, one that returns values per area such as
`aggregate_by_features`, has a form in its **Run** tab with a field per parameter, as the pipeline form has,
and a range, From and To, which is optional where the workflow's interval is: leave it empty for a
dataset with no time axis, such as elevation. The run goes through `POST /result` while the page waits, and stores nothing: its
values are shown as a table, the first ten rows and up to a hundred with **Show more**, to three decimals and with each area's name beside its id
(`GET /features/{collection_id}/names`), with the full CSV to download. A feature
collection is loaded by id in the graph the page sends, as a pipeline loads it, rather than sent
as geometry. Running takes a signed-in user where authentication is on. An operator
also has **Create pipeline** beside **Run**, for values computed again each time the dataset is
updated: it opens the pipeline form with the inputs filled in so far and the `table` destination,
with or without a run first. Beside **Download CSV**, **Save results to a table** saves a run's
values once instead, for values wanted once or with no period
(`POST /tables`): it opens a window that asks for the table's id and name, runs the workflow again on the server with
the run's inputs, as a job whose progress it shows, and links to the table when it is done. Leaving
Name blank keeps the name of a table saved before. Saved again with From and To, the values replace
the periods wholly inside them, and a period they cover in part keeps only the rows the run lacks;
saved without them, or to a table with no period, they replace the whole table. A table a pipeline
keeps refuses the save, and so does a period a later run has written since, with the reason shown.
Other workflows cannot yet be started from the page; their **Run** tab opens the openEO editor
with the workflow's parameters to fill in, and **Create Batch Job** there runs it. **View steps in
openEO Editor**, in the Description tab, shows any workflow's steps as a diagram, which can be
changed and saved as a workflow of your own.

### A process (`/app/processes/{process_id}`)

Selecting a process shows it in the same window: its description, origin and categories, its parameters
and return value, the workflows on this instance that use it, and its reference links. The
process description itself is at `/processes/{process_id}`.

### Pipelines (`/app/pipelines`)

The Pipelines page shows each pipeline as a diagram, or as a table with **List**.
**Create pipeline** opens the form for a new one; it is not shown on a reader server.

A pipeline's diagram draws the end-to-end data journey left to right: data source, datasets and
feature collections, workflows, derived datasets, and destination. The pipeline is the whole
diagram; each executable box inside it is a workflow. If an upstream workflow publishes a
dataset consumed by the destination-facing workflow, that workflow and derived dataset appear
in the same journey. A pipeline that writes a table dataset ends in that table, named and
linked to its page, rather than in a destination; a pipeline that reads the table follows it in
both diagrams. Each dataset box says what it holds (raster, vector or table), as the datasets
page does. An ingested dataset shows its recorded data source even when it has no sync
schedule; a clock and schedule label appear on that connection only when a schedule exists.
Solid arrows drive the next step, dashed arrows are inputs a step reads (a climate normal, a
feature collection), and teal arrows deliver. A symbol over an arrow's label says what starts
the step: a clock for a sync schedule, a bolt for an update of the dataset, a hand for a run
started by hand. Each box shows its latest run and links to its page. The app draws each
diagram from `GET /automation/graph`, the whole instance's lineage, keeping the part that feeds
the pipeline and what follows it.

A pipeline's page shows its workflow, inputs and destination, its checks, its dry run and the
history of its runs, with the action each run needs. What a pipeline is and how its runs are
started, retried and delivered is described in [Pipelines](../automation/pipelines.md).

### The Schedules page (`/app/schedules`)

The Schedules page, a tab of Datasets, lists everything on the instance's clock. It holds one kind, a sync
schedule: at each check time Open Geo Service submits a sync job, which adds new source data if any is
available. Each row names its kind in the first column, so the list can carry other kinds later.

A sync schedule belongs to exactly one dataset, so it is set up and edited on the dataset page,
next to the manual sync it automates (see below). The Schedules page is where they are seen
together, and it covers what a dataset page cannot: a saved schedule whose
dataset is no longer on the instance, which can still be paused or deleted; and the
instance-wide reload error. Each saved row offers Edit, which opens the dataset page, Pause or
Resume, and Delete, which asks for confirmation in a dialog.

Only one schedule is allowed per dataset. Schedules are kept in the state database and
can be managed from the UI or API. The instance-wide
clock switch and timezone remain in `geoservice.yaml`. A static or forecast
dataset cannot take a schedule, and the API refuses it with the reason.

Each row shows a readable check time (or cron for a custom schedule) and timezone,
its status (scheduled, paused, or unable to run
with the reason), the next check and the last one. Check
results are kept in the state database, so they survive a restart and show on every process
that shares it; the sync jobs a check submits are linked from the row. The timezone is the
instance's `scheduler.timezone`. When the clock runs in another process, such as a private
worker beside a public reader, the page says so. When no process runs it,
schedules can still be saved and are listed, and the page explains that an operator
enables checks by setting `enabled: true` under `scheduler:` in `geoservice.yaml` and
restarting Open Geo Service. If a change cannot be applied, the page shows why.

### The dataset page (`/app/datasets/{dataset_id}`)

Each dataset has one page, at one address. While the instance does not hold the dataset, the page
shows what it would hold and the form that adds it; once the dataset exists, the same page shows the
dataset. An address from before the two were one, `/app/data-sources/{dataset_id}`, leads here.

The page follows the latest job that writes the dataset, whoever started it: an ingestion, a sync,
a refresh or a run of a recipe. It shows the job's progress, and that it failed until a later one
succeeds. Operators also see the error. While the dataset does not exist, a tag
beside its name says how far it is:

- **not added**: the form adds it.
- **adding**: the range being ingested and its progress are shown where the map will be, and the page
  turns into the dataset's page when the job ends, with a *Done* notice above the map.
- **failed**: the first attempt failed. The page tells an operator why, and the form can be used again.

#### Adding a dataset

Before the dataset exists its page has the form that adds it, a description, its source (the
product, its providers, the plugin that fetches it and how it updates), what the data is (variable,
units, resolution and coverage), the licence with what it requires and the credit to give, and for a
raster its display range and colours. **Add dataset** always fetches data for the instance's
configured extent. The form is not shown on a reader server or when no extent is configured.

- A **raster** takes a start and an optional end, prefilled for the kind of source: the past year
  for historical data, blank (meaning "from now") for a forecast, and the full declared range for a
  source that runs into the future.
- A **feature collection** (boundaries or points) has no date range, since it has no time axis. Its
  page shows the provider, the pinned release and any filters such as the administrative level.
- A **table** takes an optional start and end period; a blank start begins at the first period the
  source has. Its page shows its table schema and the feature collection its rows report on.
- A **derived dataset** whose template holds a recipe, such as an anomaly, is computed from other
  datasets by a workflow rather than fetched. Its source is the recipe: the workflow, linked, the
  inputs it reads, and its settings. The time range is the input's whole coverage, which the page
  shows; a recipe with a fixed range, such as a 1991–2020 normal, shows that range instead. Each
  input is linked to its page and tagged *published*, *unpublished* or *not added*. **Create
  dataset** is enabled once every input is published. It runs the workflow over the whole range as
  an openEO job and publishes the result. From then on each update of the input computes it again.
  A template that names only its workflow, with no recipe, cannot be created from its page, which
  says to run the workflow through the API or the openEO editor instead.

A template an openEO job wrote for a dataset that was never saved says that the dataset has not
been created yet.

#### An existing dataset

The page of a dataset has a larger preview, the full description, what it measures (variable, units,
period, coverage, resolution and bounding box), the licence with what it requires and the credit to
give, and for a raster its display range and colours. Links lead to the map viewer
(**View as map**), the table viewer for a table or feature collection (**View as table**), the
Zarr store, the STAC collection and the JSON metadata. A dataset anyone may read, on an instance
with a public https address (`GEOSERVICE_BASE_URL`) or a public bucket, also opens in
[Portolan Browser](https://browser.portolan-sdi.org/), which reads its STAC collection from your
browser. A bucket must let it read there ([browser clients](../setup/s3-bucket.md#browser-clients)).

Three panels say where the dataset comes from and how it is kept current:

- **Source**: the product, its providers, the plugin that fetches it and how the source updates it.
  For a derived dataset, the workflow
  that computed it, the datasets it read and its settings, or that a pipeline or a single workflow
  run made it, with the openEO process that ran.
- **Updates**: its sync schedule, when it was last updated, and how to fetch or compute it again
  (see [Ingesting and syncing data](#ingesting-and-syncing-data)). A sync, refresh or run under way
  shows its progress here to everyone who opens the page, then which periods it fetched
  or that no new data was added, and that it failed until a later one succeeds. The dataset can be read as before meanwhile, and keeps its *published* or *unpublished*
  tag.
- **Variants**: the other datasets of its [group](../plugins/rasters.md#variants), such as the daily
  one of a monthly dataset, each tagged *added*, *adding*, *failed* or *not added*. Also shown before
  the dataset is added.
- **Derived datasets**: the published datasets computed from it, by the `source_for` links in
  its STAC collection, such as an anomaly or a table of values per district. Each is listed with
  the workflow that computes it, and tagged *kept up to date* when an update of the dataset it
  follows computes it again, or *fixed* when it does not.

A dataset cannot be deleted from its page; an operator deletes one with
[`DELETE /datasets/{dataset_id}`](../reference/api.md#delete-a-dataset).

The dataset's metadata is at `/datasets/{dataset_id}`.

A raster's page also offers to create a pipeline from it. A feature collection is a pipeline's
geometries rather than its dataset, so its page does not.

A derived dataset is also listed under the workflow that writes it (see
[Derived datasets](../datasets/derived-datasets.md)).

---

## Ingesting and syncing data

There is no separate console: data is added from the page of the thing it concerns.

- **Add** a dataset: choose **Add dataset** on the Datasets page, then the dataset, and add it from its page, as
  [described above](#adding-a-dataset), and choose whether to publish it. The page follows the job's
  progress and shows the dataset when it finishes.
- **Ingest a range again**, folded away under Updates on the page of a raster or table fetched from
  a provider. Start and end are filled in with the range the dataset holds. A raster is
  replaced by the range, or with **Overwrite if already ingested** unticked only gains the periods it
  lacks; a table's rows are replaced for the periods it fetches. For a
  forecast the box starts unticked. A published dataset stays published, and cannot be made shorter
  this way: to keep a shorter range, delete the dataset through the API and add it again. An
  unpublished one can be published with it.
- **Refresh** a feature collection from its page: the provider is asked again and what it returns
  replaces the collection.
- **Run again** on the page of a derived dataset with a recipe: the workflow runs over the whole
  range again and replaces the dataset.
- **Sync now** on the page of a raster or table fetched from a provider: fetches everything the
  source has published since the last period held, or up to the period you give. The page shows the new coverage when it
  finishes. A sync keeps the dataset's current publication state: a published dataset stays
  published, because an incremental sync appends to the store the published version already points
  at.
- **Schedule** the sync of a raster on the same page: the Schedule row says when the source is
  checked, or *None*. **Set up** or **Edit** opens the schedule: choose daily, weekly or monthly
  checks, a time, and up to how many attempts a sync job may make. Custom cron is available for
  advanced needs. The suggested check frequency reflects the data's period type, but the
  operator should choose a time after the source normally publishes; period type does not
  tell Open Geo Service that release time. A schedule can be saved paused. A saved one
  shows its next and last check there, and can be paused, resumed or, after a confirmation, deleted.
  Editing does not silently change its publication setting. Every schedule on the
  instance is listed on the [Schedules page](#the-schedules-page-appschedules).

You do **not** enter a bounding box — ingestion always uses the spatial extent configured
for the instance in `geoservice.yaml`. On a reader server none of these forms are shown.

---

## The map viewer (`/app/map`)

The map viewer renders **published** datasets directly in the browser; only published datasets
appear here. It reads them from the instance's STAC catalog (`/stac/catalog.json` and the
raster, vector and table catalogs it links), as any STAC client would, so what the map shows is what
the catalog describes. A dataset anyone may read from the bucket, with `storage.public_url`
set, is read from there, its collection and files alike, without Open Geo Service
([instance guide](../setup/instance-guide.md)). Rasters are read from their Icechunk repositories at the
`main` branch, vector datasets from vector tiles, and table datasets from their Parquet file,
read whole, their periods named from the period type in the collection. The browser reads a raster's chunks
itself, fetching only those in view. It keeps the files Icechunk names by id (chunks, manifests,
snapshots and transactions) in its cache, and checks the `repo` file, which changes when a
branch moves, on every open.

- **Dataset selector** — pick any published dataset from the dropdown, grouped into raster,
  vector and table datasets when the instance has more than one kind.
- **Vector datasets** — drawn as filled areas, lines or points, with the feature's name shown
  on click. The viewer reads the collection's vector tiles, fetching only the tiles in view,
  and draws them with the collection's style, which carries the attribution its licence
  requires.
- **Table datasets** — a table whose rows each hold a value of one feature, such as a pipeline's
  values per district and month, or elevation per station, is drawn over the feature collection it
  reports on: each feature coloured by its value, with a slider over the periods (none for a table
  with no period) and a dropdown
  for each other choice its rows hold (a class, the value column). A table reports on one
  collection, the first its rows name; rows naming another are not drawn. The colour
  scale spans every period, so a colour means the same value as you move the slider, and a click
  shows the feature's name and value. Its colours are the table's STAC `renders`: a table computed
  from a raster takes that raster's colours when they share a unit, so rainfall per district is
  blue like the rainfall raster. A per-class table names its classes as the categorical raster
  it was computed from (its `derived_from` link) does. The viewer finds these columns by what they represent, as
  the table's STAC collection says, whatever they are called; a table without a feature column
  is not listed. Its page links to the map when it can be drawn.
- **Dimension controls** — the viewer builds one control per non-spatial dimension of the
  dataset, choosing the type from the dimension's metadata: a **slider** for a continuous,
  evenly-spaced axis (time, or a regular ordinal axis like day-of-year) and a **dropdown**
  for a categorical or irregular one.
- **Legend** — a colour bar with the value range and units, derived from the dataset's
  metadata (including the colour scheme defined in its template).
  A [categorical dataset](../plugins/rasters.md#categorical-datasets) shows one
  colour per class instead, with its label.
- **Source and units** — shown alongside the legend for context.
- **Link to the dataset** — opens the dataset's page.
- The map fits to the instance's configured extent on load.

The viewer sits under the same header and navigation as the other pages. To link to one
dataset, use `/app/map?dataset={dataset_id}`: the viewer opens with that dataset selected, and
choosing another dataset updates the address, so what is in the address bar can always be
shared. A dataset page's **View as map** button uses the same link. The address `/map`
leads here too.

If a dataset doesn't show up, confirm it was ingested with **Publish** enabled — only
published datasets are listed.

---

## The table viewer (`/app/table`)

The table viewer lists the stored rows of a **published** table dataset or feature collection.
The browser reads the dataset's Parquet file where its STAC collection names it, as the map viewer
and any other client of the catalog do, with the reader's own access, so a restricted dataset
shows its rows to a signed-in reader who may read it. The table draws only the
rows in view, so a table of tens of thousands of rows scrolls freely, and a column heading sorts
by that column. A value column is headed by its unit, numbers are right-aligned, a table's period
is named beside its first day (`2026-01`), and a feature's geometry is shown as its type.

Some columns are hidden until **Show all columns** is ticked: the columns that describe a value
rather than tell rows apart, such as a feature's name, the value's unit and coverage, and when a
row was written; a column that holds one value in every row, or none, such as the collection a
table reports on or a reducer column the table does not use; and each period's first day, which
`period` names. This follows what the table's STAC collection says each column is, and the rows it
holds, not its name, so it works for any table schema, and a table holding both `mean` and `sum`
rows keeps its reducer column. The feature, the period and the values are always shown, so a table
of one feature still says which.

A table can be narrowed to one **Feature**, all its periods, or one **Period**, all its features,
or both; features are offered by the names their collection gives them. It shows the rows as
stored; it does not group or compute.

**Download CSV** saves what the table shows: the rows chosen, in the order they are sorted, with
the columns shown under their headings, such as `value (mm)`. A feature collection also offers
**Download GeoJSON**, with each feature's geometry and its shown columns as properties; a
GeoParquet bounding box column becomes each feature's GeoJSON `bbox`. For every
column of a table, or a range of periods, use the dataset's rows API or its Parquet file.

As in the map viewer, `/app/table?dataset={dataset_id}` opens it on one dataset, and choosing
another updates the address; `&feature={feature_id}` and `&period={period}` (`2026-01`) open it
narrowed. A dataset page's **View as table** button links to the dataset.

---

## When to use the API instead

The web interface is the quickest way to set up and curate an instance by hand. For
**automation, scheduling, or programmatic access** — recurring ingestion, scripted sync,
or integrating with other systems — use the REST API directly. The management forms map
one-to-one onto the `POST /ingestions` and `POST /sync/{dataset_id}` endpoints documented
in the [API reference](../reference/api.md). To read and analyse published data, see
[Accessing data](accessing-data.md).
