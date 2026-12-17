# Profiles per area

A profile answers "what is this place like, and how is it changing?" for each feature of a
feature collection, such as every district: its population, elevation, rainfall this season
against the long-term mean, and more, side by side. Each card of a profile shows one table
dataset for the place. The profile computes nothing: the values come from table datasets that
workflows and pipelines keep current, so a profile shows what is already stored.

GeoService provides a profile as data; clients decide how to show it. It comes in two forms: one
Parquet file with every feature of a collection, and the JSON for one feature, which holds each
card's latest value, its comparison and their difference, and the series behind its chart. A
client turns them into a page, a chart or a sentence.

## Defining a profile

A profile is a YAML file in the `profiles/` folder of the instance's `plugins_dir`, or of an
installed plugin package, one profile per file. A profile with the same id as an earlier one
replaces it. Core ships none: the tables a profile reads are the instance's own.

```yaml
# plugins/profiles/overview.yaml
id: overview
title: Place overview
features: [districts]                 # the feature collections it is built for
sections:
  - title: People
    cards:
      - table: population_yearly
  - title: Land
    cards:
      - table: elevation_mean         # one value per feature, no period; see "When a profile is rebuilt"
        chart: none
  - title: Rainfall
    cards:
      - table: rain_wet_season_total
        where: {reducer: sum}
        compare_to: rain_wet_season_mean
        history: 10y
        label: Wet season rainfall
  - title: Land cover
    cards:
      - table: land_cover_share       # a share of the district per class and year
        by: class
        part_labels: {"10": Cropland, "50": Tree cover, "190": Built-up}
```

A card's keys are of two kinds:

| Key | Kind | Meaning |
|---|---|---|
| `table` | data | The table dataset the card shows. Required. |
| `id` | data | The card's id, unique in the profile; the table's id when left out. |
| `value` | data | The value column, for a table with more than one. |
| `where` | data | Column values that select one row per feature and period, such as `reducer: sum`. |
| `by` | data | A column whose values split the card into parts shown together, such as `class`. |
| `compare_to` | data | A table dataset to compare with: a long-term mean, a normal, another source. |
| `history` | data | How many years of the series to keep, such as `10y`; all of it when left out. |
| `label` | display | The card's title; the table's name when left out. |
| `unit` | display | The unit shown; the table's when left out. |
| `chart` | display | `series` (the default) or `none`. |
| `part_labels` | display | A label for each part of a card split `by` a column, in the order the parts are shown; a part left out keeps its value as label and comes after. |

Definitions are read at startup, as dataset templates are, so a change shows after a restart.
Changing a data key builds the profile's files anew then; until they are built, the profile is
not served. A display key is read from the definition, so changing it needs no rebuild.

A definition that is wrong, with an unknown key, a card without a table or two cards with one id,
stops the instance from starting, naming the file and line. A card whose table is not published
yet, cannot be shown, or has no value for a feature is left out of that feature's profile with
the reason; the others are shown.

## Tables a profile can show

A card can show any published table dataset with a column for the feature and one for the value,
whatever its schema. After `where`, the table must hold one row per feature and period, or, for a
card split `by` a column, one row per feature, period and value of that column.

A split card shows the parts of a whole together, such as each land cover class's share of a
district, the population per age group or the cases per cause, for a stacked bar or area chart.
To show one part on its own instead, select it with `where`, such as `where: {class: "50"}`. A table
without a period column, such as an elevation, has one value per feature.

The comparison is matched to each value on the feature and the period. A comparison table
without a period column, such as a long-term mean, is matched on the feature alone. A split card's
comparison is matched on the part too, when the comparison table has the `by` column. The card's
`where` applies to the comparison's columns of the same name. A comparison in another unit than
the card's values is not converted: it is left out, with a note on the card. A normal with
one value per calendar month cannot be stored as a table yet, so it cannot be compared with.

Weighting and seasonal sums are done by the workflow that fills a table; the `reducer` and
`weights` columns of its rows say how.

## When a profile is rebuilt

Each profile has one Parquet file per feature collection, rebuilt from its tables:

- after an update of a table it reads, such as a pipeline run that writes the table or a sync
  of a table data source: once per update, not once per period or feature;
- after a table it reads is deleted, whose card is then left out;
- after a new version of its feature collection, whose rows of earlier versions it leaves out,
  as they were computed for other boundaries;
- at startup, for a changed definition or an update a stopped instance missed.

A rebuild runs in the background, a few seconds after the last of a burst of updates, and once
for all of them: a job that writes a table does not wait for it, and several table updates in a
row rebuild a profile once. At startup it runs in the background too, so a large profile does not
delay the server; until it is rebuilt, the profile is served as last built, or not at all after a
change of its definition. An update during a rebuild leads to another one after it.

A write to a table without a period column, such as an elevation, is not announced as an
update, so it does not rebuild the profiles that read it. They show its new values after the
next start, or after an update of another table the profile reads.

The files of each definition are kept in a folder of their own, named by the definition's data
keys, and a profile is only ever served from the current definition's folder. At startup, files
of an earlier definition and of a profile or collection no longer defined are removed.

A rebuild reads each table once, so it costs one read per card, whatever the number of features.

Only the writer builds profiles. A [reader](../setup/instance-guide.md#a-reader-beside-the-writer)
serves the files the writer built, from the folder its own definitions name, so it needs the same
profile definitions as its writer. A profile whose data keys differ on the reader is not served there.

## Reading a profile

Read the Parquet file when a client shows many features, such as a table or a map of every
district, or moves between them: one request gives all of them. Read the JSON when a client
shows one feature at a time without a Parquet reader, such as a popup in another system, a
script or an AI assistant: the server picks the feature's rows out of the file and adds the
labels and latest values.

| Route | Returns |
|---|---|
| `GET /profiles` | Every profile's definition: its collections, sections and cards. |
| `GET /profiles/{profile_id}` | One definition, and whether its file is built for each collection. |
| `GET /profiles/{profile_id}/{collection_id}/features/{feature_id}` | One feature's profile as JSON. The id may hold a slash, as an OpenStreetMap id (`node/123`) does. |
| `GET /profiles/{profile_id}/{collection_id}/data.parquet` | The collection's file. |
| `GET /stac/profiles/{profile_id}/collection.json` | The profile in the STAC catalog, with each collection's file as an asset. |

```bash
curl -s http://127.0.0.1:9000/profiles/overview/districts/features/D1 | jq
```

In the JSON, each section lists its cards with `latest` (the latest period with a value, its
`comparison` and their `difference`), `series` (every period kept) and `links` to the tables. In a
split card, each period holds `parts` instead: the value, comparison and difference of each part,
with its `label`.
Cards that are left out are listed under `left_out` with the reason. To find a feature by name,
a client reads each feature's name by id from `GET /features/{collection_id}/names`.

The Parquet file holds every card's rows for every feature in long format: `card`, `feature_id`,
`period_start`, `part`, `value`, `comparison` and `unit`. It is sorted by feature in row groups of a few
features each, so a client reading ranges of it reads one feature's rows without the rest. The
file is stored in the catalog folder, on disk or in a bucket.

Each profile with a built file is in the [STAC catalog](../interfaces/stac-catalog.md), in its
`profiles` sub-catalog, as datasets are: its title and description, the tables and feature
collections it is built from as `derived_from` links, their licences and providers, the first
and last period of its cards, its columns described with the table extension, and one Parquet
asset per feature collection: the file of its current definition. To read a file
directly from storage, follow the asset's `href`, relative to the collection, as for a dataset's
data. A bucket open to public reads lets anyone read a profile's collection and the files of its
current definition while anyone may read every table and feature collection it reads; a profile
reading a restricted one is marked as needing sign-in, as a restricted dataset is. Files of an
earlier definition, in their own folder, are never described or opened, even while they are left.

Only readers of every table a profile reads, and of its feature collection, may read it (see
[Restricting data access](../security/restricting-data-access.md)).
