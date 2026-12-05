// The steps the viewer's sliders and dropdowns offer for a datacube's dimensions.
import assert from "node:assert/strict";
import { test } from "node:test";

import { buildSteps, controlForDim, getSteppingDims, stepCount, stepLabelAt } from "../../open_geo_service/static/map/dimensions.js";

test("a monthly axis steps by the calendar, labelled by month", () => {
  const dimensions = {
    x: { type: "spatial" },
    t: { type: "temporal", extent: ["2020-01-01T00:00:00Z", "2026-12-01T00:00:00Z"], step: "P1M" },
    bands: { type: "bands", values: ["rain"] },
  };
  assert.deepEqual(getSteppingDims(dimensions), ["t"]);
  const steps = buildSteps(dimensions, "t");
  assert.equal(stepCount(steps), 84);
  assert.equal(stepLabelAt(steps, 83), "2026-12");
  assert.equal(controlForDim(dimensions.t), "slider");
});

test("a categorical axis is a dropdown over its values", () => {
  const sex = { type: "other", values: ["female", "male"] };
  assert.equal(controlForDim(sex), "dropdown");
  assert.equal(stepLabelAt(buildSteps({ sex }, "sex"), 1), "male");
});
