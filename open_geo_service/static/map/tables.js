// Drawing a table dataset's values over the feature collection it reports on (CLIM-2126).
//
// A table has no fixed schema, so nothing here reads a column by name: each column of a table's
// STAC collection says what it represents (`ogs:represents`) and whether it is a key column
// (`ogs:key`), and a feature collection marks its identifier column as representing `feature_id`.
// No page or map code, so any client of GeoService's catalog can use it.

export const REPRESENTS = "ogs:represents";
export const KEY = "ogs:key";

// Key columns that place a row rather than tell its values apart: one feature of one collection
// in one period. Every other key column with more than one value is a choice, such as a class.
const PLACING = new Set(["collection_id", "collection_version", "feature_id", "period_start", "dataset_id"]);

// What a collection's columns represent: { feature_id: "<column>", period_start: …, values: [...],
// choices: [...] }, where `values` are the value columns and `choices` the key columns a reader
// picks one value of.
export function columnMeanings(collection) {
  const meanings = { values: [], choices: [] };
  for (const column of collection["table:columns"] ?? []) {
    const meaning = column[REPRESENTS];
    if (meaning === "value") meanings.values.push(column.name);
    else if (meaning) meanings[meaning] ??= column.name;
    if (column[KEY] && !PLACING.has(meaning)) meanings.choices.push(column.name);
  }
  return meanings;
}

// A table can be drawn when its rows name a feature of a collection, a period and a value.
export function isMappable(meanings) {
  return Boolean(meanings.feature_id && meanings.collection_id && meanings.period_start && meanings.values.length);
}

// The periods in a table's rows, oldest first, as { start, label }: `label` is the `period` the
// rows route adds (`2026-01`), else the stored first day.
export function periodsOf(rows, meanings) {
  const labels = new Map();
  for (const row of rows) {
    const start = row[meanings.period_start];
    if (start != null && !labels.has(start)) labels.set(start, row.period ?? String(start));
  }
  return [...labels].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)).map(([start, label]) => ({ start, label }));
}

// The choices a reader has: each choice column holding more than one value, with its values in
// order of first appearance. An empty value (a row without a class) is offered as null.
export function choicesOf(rows, meanings) {
  const choices = [];
  for (const column of meanings.choices) {
    const values = [...new Set(rows.map((row) => row[column] ?? null))];
    if (values.length > 1) choices.push({ column, values });
  }
  return choices;
}

// The collections a table's rows report on, in order of first appearance.
export function collectionsOf(rows, meanings) {
  return [...new Set(rows.map((row) => row[meanings.collection_id]).filter((id) => id != null))];
}

function matches(row, selection) {
  return Object.entries(selection).every(([column, value]) => (row[column] ?? null) === value);
}

// The rows of one period, collection and selection of choices, as a Map of feature id to value.
// *selection* maps each choice column to the value chosen; a row is skipped without a value.
export function valuesByFeature(rows, meanings, { period, collection, value, selection = {} }) {
  const values = new Map();
  for (const row of rows) {
    if (row[meanings.period_start] !== period || row[meanings.collection_id] !== collection) continue;
    if (row[value] == null || !matches(row, selection)) continue;
    values.set(String(row[meanings.feature_id]), row[value]);
  }
  return values;
}

// The lowest and highest of a value column over every row of a collection and selection, so the
// colour of a value stays the same while the reader moves through the periods. Null when empty.
export function valueRange(rows, meanings, { collection, value, selection = {} }) {
  let lo = Infinity;
  let hi = -Infinity;
  for (const row of rows) {
    const v = row[value];
    if (v == null || row[meanings.collection_id] !== collection || !matches(row, selection)) continue;
    lo = Math.min(lo, v);
    hi = Math.max(hi, v);
  }
  return lo <= hi ? [lo, hi] : null;
}

// A MapLibre expression giving each feature the colour of its value, matched on the tiles'
// identifier property, and *fallback* to a feature without one. *color* maps a value to a colour.
export function colorExpression(idProperty, values, color, fallback) {
  if (values.size === 0) return fallback;
  const pairs = [...values].flatMap(([id, value]) => [id, color(value)]);
  return ["match", ["to-string", ["get", idProperty]], ...pairs, fallback];
}

// The rasters a table was computed from are its collection's `derived_from` links that lead to a
// datacube. Its colours are not looked up here: GeoService publishes them as the table's `renders`.

function rasterClasses(raster) {
  return Object.values(raster.assets ?? {}).flatMap((asset) => asset["classification:classes"] ?? []);
}

// The names of the classes of the categorical rasters in *rasters*, by code as a table stores it:
// a per-class table names a class by its code.
export function classNames(rasters) {
  const names = new Map();
  for (const c of rasters.flatMap(rasterClasses)) names.set(String(c.value), c.title ?? c.description ?? c.name ?? String(c.value));
  return names;
}
