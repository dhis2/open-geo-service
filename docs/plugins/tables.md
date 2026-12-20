# Table plugins

A table dataset holds values that are already aggregated, such as rainfall per district and
month. Its columns come from a **schema** and its rows from a **table template**. Many sources
need no code: the built-in CSV plugin reads a file or a URL and maps its columns onto the schema.

```
plugins/tables/
├── district_rainfall.yaml    # table template
├── met_office.py             # optional: a plugin class for another source
└── schemas/
    └── station_daily.yaml    # optional: your own columns
```

Stored rows are served at `GET /tables/{dataset_id}/rows` and as Parquet (see
[Table datasets](../reference/api.md#table-datasets)).

## Table templates

Data that arrives already aggregated, such as station series per district, health facility reports or
model outputs, comes in through a table template, as rasters and vectors do through theirs. Table
templates are YAML lists in a `tables/` folder, read from core, then installed plugin packages,
then the instance `plugins_dir`; a later template with the same id replaces an earlier one. They
are listed at `GET /data-sources` with `itemType: "table"`, beside raster and vector data sources.

```yaml
- id: district_rainfall
  name: Rainfall by district
  description: Monthly rainfall per district, from the met office's stations.
  source: Met Office
  source_url: https://met.example.org/rainfall
  license: CC-BY-4.0
  providers:
    - {name: Met Office, url: https://met.example.org, roles: [producer, licensor]}
  period_type: monthly        # daily, weekly, dekadal, monthly or yearly
  schema: aggregation         # the default; a schema from a tables/schemas/ file
  collection: districts       # the feature collection the rows report on
  ingestion:
    plugin: open_geo_service.plugins.tables.csv_file.CsvTablePlugin
    params:
      path: data/rainfall.csv   # relative to the config file, or an http(s) URL
      columns: {feature_id: district, period_start: month, value: rainfall_mm}
      constants: {unit: mm}
```

Most templates use the built-in `aggregation` schema, a value per feature and period, and need
nothing more. To store other columns, declare a schema of your own (see
[Table schemas](#table-schemas)). A template names its schema by id; it cannot declare one inline, so a schema is written once
and shared. The schema must have a column representing `period_start`, since rows are fetched and
synced per period, and `collection` is required when it has one representing `collection_id`.
The template's description, source, licence and providers are the table's, on `/datasets`, its
STAC collection, README and page, and its `source_url` is the collection's `via` link.

`POST /ingestions` with the template's id fetches the periods from `start` to `end` and writes
their rows to the table dataset of the same id. Either may be left out: from the first, or to the
last, period the source has. Rows are checked against the schema and written once per ingestion,
so a refused row leaves the table as it was. A fetched period's rows replace the stored ones, so a
value the source has revised or withdrawn is revised or removed. `POST /sync/{dataset_id}` fetches
the periods after the table's last one; a table a pipeline computes has no template and refuses
sync with 409.

Plugins built on `FieldsTablePlugin`, such as the built-in one, read columns the same way: each
schema column from the source field of the same name, or of the name `columns` maps it to, while
`constants` gives a column one value for every row (`period_start: 2020` gives a source without a
period field its year). Values are read as their column's type, an empty one is missing, and a
period may be a date or a period id (`2026-01`, `2026-W01`, `2026`).

- `open_geo_service.plugins.tables.csv_file.CsvTablePlugin` reads one CSV file, once per ingestion
  or sync, from `path`: a file path relative to the config file, or an http(s) URL. Most files on
  the Humanitarian Data Exchange (data.humdata.org) can be read this way. The file is read whole
  into memory.

A template, with its `ingestion.params`, is public at `GET /data-sources`, so it holds no secrets:
a plugin reads a key or token from an environment variable, as raster plugins do (see
[Credentials](rasters.md#helpers-grid-inference-and-tuning)).

Rows name their features by id, and the store refuses an id the collection lacks. Use boundaries
of the same edition as the table: HDX's 2020 Sierra Leone population counts code Kambia and Port
Loko as they were before Karene and Falaba were created, and the current COD-AB boundaries
renumber both.

### Write a table plugin

A plugin for another source subclasses `open_geo_service.tables.plugin.BaseTablePlugin` and
implements `periods(start, end)`, the period ids the source has, and `fetch_period(period_id)`,
that period's rows; one returning records of named fields subclasses `FieldsTablePlugin` and
implements only `records(start, end)`. The constructor gets the template's `ingestion.params`,
its `schema` and its `period_type`.

## Table schemas

Read this section when the `aggregation` schema does not fit your data. A table has no fixed schema. A schema file declares one: its columns, the key columns that say
which stored row a write replaces, and, where it matters, what a column represents. Schema files are YAML lists in a
`tables/schemas/` folder, read from core, then installed plugin packages, then the instance
`plugins_dir`; a later schema with the same id replaces an earlier one. The built-in
`aggregation` schema, in `open_geo_service/plugins/tables/schemas/aggregation.yaml`, holds a value per
feature and period, as described in [Table datasets](../reference/api.md#table-datasets); `static_aggregation` is the same without
the period columns, for a value per feature that has no period, which `POST /tables` writes for a
dataset with no time axis. The `table` pipeline destination writes `aggregation`, and a table dataset that names no
schema gets it. A dataset keeps the schema of its first write: its record and its Parquet file's
metadata (`ogs:table_schema`) hold the schema's declaration, and its rows are read by that, so an
edited schema file does not change how stored rows read. A later write takes up a new name or
description, but is refused when the schema has changed its columns or key; give a changed
schema a new id, or delete the dataset to write it again.

```yaml
- id: station_daily
  name: Daily station observations
  columns:
    - {name: station, type: string, required: true, nullable: false, description: Id of the station.}
    - {name: day, type: date, required: true, nullable: false, represents: period_start, description: Day of the observation.}
    - {name: rainfall, type: double, unit: mm, represents: value, description: Rainfall over the day.}
  key: [station, day]
```

A column has a `type` (`string`, `double`, `int32`, `int64`, `bool`, `date`, `timestamp`), a
`description`, and optionally a `unit`. There is no duration type, as Apache Iceberg has none:
store a time span as `int64` with a `unit`, as the aggregation schema's `lead_time` does in `s`.
A row must name each `required` column, and a column with `nullable: false` must hold a value.
The store adds `written_at` and `computed_at` to every table. The file, its downloads and the
table viewer keep the columns in the order the schema declares them, so put the columns a reader
looks at first, such as the feature, the period and the value, at the top.

A column's `represents` tells the store and its readers what it holds, which adds what they do
with it. The names are the aggregation schema's columns, and a column with one of those names
represents it without saying so; mark only a column named otherwise, and rename a column that
holds something else under one of those names. At most one column represents each, except
`value`, and a column representing `collection_id`, `collection_version`, `feature_id` or
`period_start` must be in the key:

| `represents` | Column type | What it adds |
| --- | --- | --- |
| `dataset_id` | string | Filled with the dataset id; a row naming another is refused |
| `collection_id` | string | Filled with the feature collection a write reports on; goes with `feature_id` |
| `feature_id` | string | Checked against the collection's features; `feature` filter; join example in the README; the map viewer and thumbnail draw it |
| `feature_name` | string | The feature's name, for a reader of the rows; a row that leaves it empty gets the feature's name in the collection at write time |
| `period_start` | date | Must be `required` and not `nullable`; stored as its period's first day; one period type per dataset; `start` and `end` filters; `period` and `period_end` in the rows API, so no column may take those names; temporal extent |
| `value` | number | A measured value: its unit in STAC; the thumbnail draws the first, and the map viewer offers each |
| `unit` | string | One unit per dataset, given to the value columns in STAC |
| `coverage` | double | From 0 to 1; a value with coverage 0 is refused; the pipeline destination fills it from `aggregate_spatial_weighted` |
| `collection_version` | string | Filled with the collection's current version; a write removes the collection's rows of other versions, and rows computed for an earlier version are refused |

A table without one of these skips what it adds: without a `feature_id` column, no collection is
checked, the README has no join example and the table is not drawn on a map; without a
`period_start` column, there is no temporal extent and no map either. A table without a `collection_id` column reports the whole world as
its spatial extent.
