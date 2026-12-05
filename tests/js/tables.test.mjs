// Reading a table by what its columns represent, whatever they are called, and colouring features by it.
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  choicesOf,
  classNames,
  colorExpression,
  columnMeanings,
  isMappable,
  periodsOf,
  valueRange,
  valuesByFeature,
} from "../../open_geo_service/static/map/tables.js";

// A per-class table with its own column names, as a table template's schema may declare.
const collection = {
  "table:columns": [
    { name: "area", "ogs:represents": "collection_id", "ogs:key": true },
    { name: "district", "ogs:represents": "feature_id", "ogs:key": true },
    { name: "month", "ogs:represents": "period_start", "ogs:key": true },
    { name: "landcover", "ogs:key": true },
    { name: "method", "ogs:key": true },
    { name: "share", "ogs:represents": "value" },
    { name: "written_at" },
  ],
};
const row = (district, month, landcover, share) => ({ area: "districts", district, month, landcover, method: "share", share });
const rows = [
  row("D1", "2026-02-01", "forest", 0.6),
  row("D1", "2026-01-01", "forest", 0.5),
  row("D1", "2026-01-01", "crops", 0.2),
  row("D2", "2026-01-01", "forest", null),
  { ...row("D3", "2026-01-01", "forest", 0.9), area: "regions" },
];

test("finds the columns by what they represent, and the choices among the other key columns", () => {
  const meanings = columnMeanings(collection);
  assert.deepEqual(meanings, {
    collection_id: "area",
    feature_id: "district",
    period_start: "month",
    values: ["share"],
    choices: ["landcover", "method"],
  });
  assert.ok(isMappable(meanings));
  // A choice is offered only when the rows hold more than one value of it.
  assert.deepEqual(choicesOf(rows, meanings), [{ column: "landcover", values: ["forest", "crops"] }]);
  assert.deepEqual(
    periodsOf(rows, meanings).map((p) => p.start),
    ["2026-01-01", "2026-02-01"]
  );
});

test("a table without a feature column cannot be drawn", () => {
  const national = { "table:columns": [{ name: "month", "ogs:represents": "period_start" }, { name: "total", "ogs:represents": "value" }] };
  assert.equal(isMappable(columnMeanings(national)), false);
});

test("colours the features of one period, collection and class, on a scale over every period", () => {
  const meanings = columnMeanings(collection);
  const options = { collection: "districts", value: "share", selection: { landcover: "forest" } };
  const values = valuesByFeature(rows, meanings, { ...options, period: "2026-01-01" });
  assert.deepEqual([...values], [["D1", 0.5]]);
  assert.deepEqual(valueRange(rows, meanings, options), [0.5, 0.6]);
  assert.deepEqual(colorExpression("code", values, (v) => `c${v}`, "none"), [
    "match",
    ["to-string", ["get", "code"]],
    "D1",
    "c0.5",
    "none",
  ]);
  assert.equal(colorExpression("code", new Map(), String, "none"), "none");
});

test("names the classes of a per-class table as the categorical raster it was computed from does", () => {
  const rain = { "cube:variables": { v: { unit: "mm" } }, assets: {} };
  const landcover = {
    assets: { icechunk: { "classification:classes": [{ value: 10, title: "Cropland, rainfed" }, { value: 20, name: "Irrigated" }] } },
  };
  assert.deepEqual([...classNames([rain, landcover])], [["10", "Cropland, rainfed"], ["20", "Irrigated"]]);
});
