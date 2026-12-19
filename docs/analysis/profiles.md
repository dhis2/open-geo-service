# Profiles per area

A profile answers "what is this place like, and how is it changing?" for each feature of a
feature collection, such as every district or station: its temperature, precipitation, the days
that matter and more, side by side. A profile bundles several table datasets into one table, so
a client reads every feature's values in one request. The profile computes nothing: the values
come from table datasets that workflows and pipelines keep current, so a profile holds what is
already stored.

GeoService provides a profile as data; clients decide how to show it. A client turns the rows
into a page, a chart or a sentence, and labels each indicator from the table it reads.

## Defining a profile

A profile is a YAML file in the `profiles/` folder of the instance's `plugins_dir`, or of an
installed plugin package, one profile per file. A profile with the same id as an earlier one
replaces it. Core ships none: the tables a profile reads are the instance's own.

```yaml
# plugins/profiles/station_climate.yaml
id: station_climate
title: Climate at the stations
description: Temperature and precipitation at each station.   # optional
collection: stations                  # optional: the collection its tables report on when left out
indicators:
  - id: temperature_monthly           # optional: the table's id when left out
    table: temperature_monthly_stations
  - id: precipitation_monthly
    table: precipitation_monthly_stations
  - table: freezing_days_yearly_stations
```

A profile is built for one feature collection: the one its indicators' tables report on, the
collection in their collection column. When they report on more than one, `collection` names
the one to build for; a profile for another collection is another definition.

Each indicator names the table dataset it shows in `table`, and its id in `id`, unique in the
profile. `title` is the name of the profile's table dataset, and `description` describes it.

Definitions are read at startup, as dataset templates are, so a change shows after a restart,
when the profile's table is rebuilt. A definition that is wrong, with an unknown key, an indicator
without a table or two indicators with one id, stops the instance from starting, naming the file and
line.

To remove a profile, remove its definition, then delete its table dataset as any dataset.

## Tables a profile can show

An indicator can show any published table dataset with a column for the feature and one value column,
whatever its schema, that holds one row per feature and period. A table without a period column,
such as an elevation, has one value per feature. An indicator whose table is not published yet, is
restricted or does not fit is left out, and the others are built. Why it is left out is noted
on the table among the profile's inputs, under `provenance` at `/datasets/{profile_id}` and on
its dataset page; for a table that is restricted or not published it is only logged, as the
profile's provenance does not name such a table.

Weighting, seasonal sums and selecting one reducer are done by the workflow that fills a table.

## When a profile is rebuilt

A profile's table is rebuilt from its tables as a whole, replacing the rows before:

- after an update of a table it reads, such as a pipeline run that writes the table or a sync
  of a table data source: once per update, not once per period or feature;
- after a table it reads is deleted, or restricted, whose indicator is then left out;
- after its feature collection is restricted, which empties it;
- after a new version of its feature collection, whose rows of earlier versions it leaves out,
  as they were computed for other boundaries;
- at startup, for a changed definition or an update a stopped instance missed.

A rebuild runs in the background, a few seconds after the last of a burst of updates, and once
for all of them: a job that writes a table does not wait for it, and several table updates in a
row rebuild a profile once. At startup it runs in the background too, so a large profile does not
delay the server; until it is rebuilt, the profile's table holds the rows last built. An update
during a rebuild leads to another one after it. An indicator whose table cannot be read, as during a
storage outage, is left out, and the next update or start builds its rows again.

A write to a table without a period column, such as an elevation, is not announced as an
update, so it does not rebuild the profiles that read it. They show its new values after the
next start, or after an update of another table the profile reads.

A rebuild reads each table once, so it costs one read per indicator, whatever the number of features.

Only the writer builds profiles. A [reader](../setup/instance-guide.md#a-reader-beside-the-writer)
serves a profile's table as any table, and its build as the writer recorded it.

## Reading a profile

A profile's values are a table dataset of the built-in `profile` schema, read as any table:
its rows, one feature's with `?feature=`, its Parquet file, and its collection in the
[STAC catalog](../interfaces/stac-catalog.md), with the tables and feature collection it is
built from as `derived_from` links and their licences and providers. Each row is one value of
one indicator: `collection_id`, `collection_version`, `feature_id`, `indicator`, `period`, `value`,
`indicator_unit` and `indicator_period_type`. `period` is the first day of the period the value is for, in
the indicator's period type; each indicator has the period type and unit of the table it reads, so neither
is the profile table's.

| Route | Returns |
|---|---|
| `GET /tables/{profile_id}/rows?feature={feature_id}` | One feature's values, as JSON or CSV. |
| `GET /tables/{profile_id}/data.parquet` | Every feature's values, in one file. |
| `GET /datasets/{profile_id}` | Its record, with the tables it reads among its provenance inputs. |

```bash
curl -s "http://127.0.0.1:9000/tables/station_climate/rows?feature=node/123" | jq
```

An indicator's latest value is its row with the latest `period`. A client names an indicator from the table
it reads, whose name and unit are in its record and STAC collection, and finds a feature by name
from `GET /features/{collection_id}/names`.

Read the Parquet file when a client shows many features, such as a table or a map of every
district, or moves between them: one request gives all of them. Read the rows of one feature
when a client shows one at a time, such as a popup in another system, a script or an AI assistant.

A restricted table's or feature collection's values are never built into a profile, which is
published like any dataset, and the profile's provenance does not name them. Restricting a
table or collection later rebuilds the profile without its values, and does not otherwise
change who may read the profile, as for any derived dataset. A profile's own table can be
restricted as any dataset can (see [Restricting data access](../security/restricting-data-access.md)).
