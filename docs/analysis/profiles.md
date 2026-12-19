# Profiles per area

A profile answers "what is this place like, and how is it changing?" for each feature of a
feature collection, such as every district: its population, elevation, rainfall this season
against the long-term mean, and more, side by side. Each card of a profile shows one table
dataset for the place. The profile computes nothing: the values come from table datasets that
workflows and pipelines keep current, so a profile shows what is already stored.

GeoService provides a profile as data; clients decide how to show it. A profile is a table
dataset with the profile's id, which holds every card's values for every feature, and its
definition says how its cards are laid out. A client turns them into a page, a chart or a sentence.

## Defining a profile

A profile is a YAML file in the `profiles/` folder of the instance's `plugins_dir`, or of an
installed plugin package, one profile per file. A profile with the same id as an earlier one
replaces it. Core ships none: the tables a profile reads are the instance's own.

```yaml
# plugins/profiles/overview.yaml
id: overview
title: Place overview
features: [districts]                 # optional: the collections its tables report on when left out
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

A profile is built for each feature collection its cards' tables report on, the collections in
their collection column. `features` names them instead, to build for fewer, or for a profile
whose tables have no collection column, such as a table of one value per feature.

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
Changing a data key rebuilds the profile's table then; until it is rebuilt, the table holds the
rows of the earlier definition. A display key is read from the definition, so changing it needs no rebuild.

A definition that is wrong, with an unknown key, a card without a table or two cards with one id,
stops the instance from starting, naming the file and line. A card whose table is not published
yet, is restricted or cannot be shown is left out; the others are built. Why it is left out is
noted on the table among the profile's inputs, under `provenance` at `/datasets/{profile_id}`
and on its dataset page; for a table that is restricted or not published it is only logged, as
the profile's provenance does not name such a table.

To remove a profile, remove its definition, then delete its table dataset as any dataset.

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
the card's values is not converted: it is left out, with a note on the comparison table. So is
a comparison table with another period type than the card's, such as daily values for a monthly card. A normal with
one value per calendar month cannot be stored as a table yet, so it cannot be compared with.

Weighting and seasonal sums are done by the workflow that fills a table; the `reducer` and
`weights` columns of its rows say how.

## When a profile is rebuilt

A profile's rows of each feature collection are rebuilt from its tables, replacing the rows
before:

- after an update of a table it reads, such as a pipeline run that writes the table or a sync
  of a table data source: once per update, not once per period or feature;
- after a table it reads is deleted, or restricted, whose card is then left out;
- after a feature collection is restricted, or no longer one the profile is built for, whose
  rows are then removed;
- after a new version of its feature collection, whose rows of earlier versions it leaves out,
  as they were computed for other boundaries;
- at startup, for a changed definition or an update a stopped instance missed.

A rebuild runs in the background, a few seconds after the last of a burst of updates, and once
for all of them: a job that writes a table does not wait for it, and several table updates in a
row rebuild a profile once. At startup it runs in the background too, so a large profile does not
delay the server; until it is rebuilt, the profile's table holds the rows last built. An update
during a rebuild leads to another one after it. A card whose table cannot be read, as during a
storage outage, is left out, and the next update or start builds its rows again.

A write to a table without a period column, such as an elevation, is not announced as an
update, so it does not rebuild the profiles that read it. They show its new values after the
next start, or after an update of another table the profile reads.

A rebuild reads each table once, so it costs one read per card, whatever the number of features,
and replaces the collection's rows as a whole: each row's `written_at` is the rebuild's.

Only the writer builds profiles. A [reader](../setup/instance-guide.md#a-reader-beside-the-writer)
serves a profile's table as any table, and its build as the writer recorded it, so it needs the
same profile definitions as its writer.

## Reading a profile

A profile's values are a table dataset of the built-in `profile` schema, read as any table:
its rows, one feature's with `?feature=`, its Parquet file, and its collection in the
[STAC catalog](../interfaces/stac-catalog.md), with the tables and feature collections it is
built from as `derived_from` links and their licences and providers. Each row is one value of
one card: `collection_id`, `feature_id`, `card`, `period`, `part`, `value`, `comparison` and
`card_unit` and `card_period_type`. `period` is the first day of the period the value is for, in
the card's period type; each card has the period type and unit of the table it reads, so neither
is the profile table's.

| Route | Returns |
|---|---|
| `GET /profiles` | Every profile's definition: its collections, sections and cards. |
| `GET /profiles/{profile_id}` | One definition, with links to its table dataset and its values. |
| `GET /tables/{profile_id}/rows?feature={feature_id}` | One feature's values, as JSON or CSV. |
| `GET /tables/{profile_id}/data.parquet` | Every feature's values, in one file. |

```bash
curl -s "http://127.0.0.1:9000/tables/overview/rows?feature=D1" | jq
```

`GET /profiles/{profile_id}` gives the layout: the sections and cards with their display keys,
each card's `label` defaulting to its table's name. A client lays out the cards with these, and
the values from the rows: a card's latest value is its row with the latest `period`, and its
difference from the comparison is `value` minus `comparison`. To find a feature by name, a client reads each
feature's name by id from `GET /features/{collection_id}/names`.

Read the Parquet file when a client shows many features, such as a table or a map of every
district, or moves between them: one request gives all of them. Read the rows of one feature
when a client shows one at a time, such as a popup in another system, a script or an AI assistant.

A restricted table's or feature collection's values are never built into a profile, which is
published like any dataset, and the profile's provenance does not name them. Restricting a
table or collection the profile holds values of closes the profile to all but its readers at
once. The rebuild that removes those values also removes the profile's earlier files, which
still hold them, and opens the profile again; if it fails, the profile stays closed until a
later rebuild succeeds. A profile's own table can be restricted as any dataset can (see
[Restricting data access](../security/restricting-data-access.md)).
