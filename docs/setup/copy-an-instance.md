# Copy an instance's setup

An instance repository reproduces what an instance *can* do: its configuration, plugins and
dataset templates. What it *has* is set up after it starts: the workflows stored through the
API, the datasets ingested, the feature collections fetched, who may read each dataset, the sync schedules and the pipelines.
An **instance manifest** lists all of these in one YAML file, so a second instance can be
made to hold and run the same, and the file can be kept in the instance repository beside its
configuration.

```bash
geoservice export --url https://geoservice.example.org -o instance.yaml   # from the instance to copy
geoservice apply instance.yaml --url http://127.0.0.1:9000                 # on the instance to set up
```

Both commands talk to a running **writer** through its API, as an operator: `apply` ingests
and saves, and `export` reads the schedules, pipelines and access policies a
[reader](instance-guide.md#a-reader-beside-the-writer) does not serve. With
[authentication](../security/authentication.md) on, set `GEOSERVICE_TOKEN` to an operator's
token. `--url` defaults to `GEOSERVICE_BASE_URL`, with `ROOT_PATH` added when it has no path of
its own, else the server on this machine at `PORT`. `apply` starts by printing the address of the
instance it is about to change.

## What apply does

`apply` changes only what is missing or different, so applying the same manifest twice changes
nothing the second time. It removes nothing the manifest leaves out. In order:

1. **Workflows** stored through the API are stored, or changed to match, before the recipes
   and pipelines that name them. A stored workflow that replaces a plugin workflow of the same
   id replaces it on the new instance too, which takes an operator's token. Each is owned by
   whoever `apply` runs as, not by the user who stored it on the other instance.
2. **Access.** Each restricted dataset is restricted first, so its data is never readable by
   anyone else, even for the moment after its first version is published.
3. **Feature collections** not yet fetched are fetched from their template's provider.
4. **Datasets** not yet held are ingested over the periods the manifest gives, one at a time.
   A derived dataset is computed by its recipe once the datasets it is computed from are
   there, wherever it is listed.
5. **Sync schedules** are created, or changed to match.
6. **Pipelines** are created, or changed to match. A live pipeline delivers nothing on the new
   instance until a dry run passes there, as on any instance.

A step that fails is reported and the others still run; the command then exits with status 1.
The exception is a dataset or feature collection whose restriction could not be set: it is
neither ingested nor given a sync schedule, so it is never readable by more people than the
manifest says. `--dry-run` lists what
would change without changing it.

The data is fetched again from its sources, not copied from the other instance, so the new
instance needs its own [credentials](credentials.md) for the sources that ask for them, and a
large ingest takes as long as it would by hand. If the instance stops answering during an ingest,
`apply` keeps asking for five minutes before it reports the step as failed. The ingest may still
be running then, so check that it has ended before applying again.

A dataset already held is left as it is, even when the manifest gives a longer range; `apply`
then names the periods it holds and those the manifest asks for. Its sync schedule extends it
forward, and earlier periods are ingested by hand.

## The manifest

```yaml
version: 1
workflows:
  - id: district_rainfall_share
    summary: Each district's share of national rainfall
    parameters: [...]
    process_graph: {...}
datasets:
  - id: chirps3_precipitation_monthly
    start: 1990-01
    end: 2026-11
  - id: chirps3_precipitation_monthly_anomaly_1991_2020   # derived: no periods
features:
  - nepal_districts
access:
  district_rainfall:
    mode: restricted
    readers: [token:moh]
schedules:
  - dataset_id: chirps3_precipitation_monthly
    cron: 0 6 * * *
pipelines:
  - id: rainfall-to-dhis2
    workflow: {id: aggregate_to_dhis2_json, arguments: {...}}
    destination: {plugin: dhis2, settings: {connection: main, ...}}
    delivery: {mode: live, policy: on_update}
```

- **`version`** is the version of the manifest's format, 1, also when left out.
- **`workflows`** are the workflows stored through `PUT /process_graphs`, as that takes them.
  Built-in and plugin workflows are not listed: they come with the instance's plugins.
- **`datasets`** are named by the data source they are ingested from, as `GET /data-sources`
  lists them, with `start` and `end` in the dataset's own period form. Without `end`, a dataset
  is ingested up to the latest period its source has. A derived dataset, a forecast, a
  climatology and a dataset without a time axis take neither: a forecast is then ingested from
  now. `export` gives every other dataset the periods it covers, but no `end` to one with a
  sync schedule, which keeps it current anyway.
- **`features`** are feature collections fetched from a template.
- **`access`** lists restricted datasets; a dataset not named follows the instance's read
  policy. That policy is configuration, not part of the manifest: when the exported instance
  [needs sign-in for every read](../security/restricting-data-access.md#gating-reads), `export`
  prints a warning, and the other instance needs the same setting before the manifest is applied.
- **`schedules`** and **`pipelines`** take the fields `POST /schedules/sync` and
  `POST /pipelines` take. A pipeline's destination names its connection, whose address and
  credentials stay in each instance's own configuration.

`export` leaves out what cannot be ingested again, and names each on standard error: a dataset
not published, a table a pipeline writes, which the pipeline writes again, a dataset whose data
source this instance no longer has, and a derived dataset no recipe can compute, such as one
whose template names only its workflow and was made by running that workflow by hand. Give such
a template a [recipe](../datasets/derived-datasets.md#keep-a-derived-dataset-current-with-a-recipe)
to include it. The access policy of every dataset and feature collection is exported, even of
one left out.

## Start an instance from a manifest

An instance repository can keep a manifest beside its configuration, so a new instance starts
with the same data, schedules and pipelines: for a demo, a course, or a country's first
installation. Write it by hand or export it from an instance set up as wanted. Leave out `end`
for the datasets to ingest up to their latest period, and give each a sync schedule to keep
it current:

```yaml
version: 1
datasets:
  - id: chirps3_precipitation_monthly
    start: 2015-01
features:
  - nepal_districts
schedules:
  - dataset_id: chirps3_precipitation_monthly
    cron: 0 6 * * *
```

Once the new instance is running, set its [credentials](credentials.md) and apply the manifest
once:

```bash
geoservice apply instance.yaml
```

Applying it again later is safe, but it ingests or recreates anything the manifest lists that
has been deleted on the instance since.
