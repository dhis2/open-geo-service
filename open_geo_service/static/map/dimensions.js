// The steps of a STAC datacube's non-spatial dimensions (`cube:dimensions`), and their labels:
// what the map viewer steps through with a slider or a dropdown. No page or map code, so any
// client of GeoService's catalog can use it.

// Every non-spatial dimension, in cube order, that the user steps through.
// Each gets its own control; the layer selector must pin all of them so the
// cube reduces to 2-D for rendering. Skip the synthetic openEO `bands`
// dimension (type "bands"): it lists the collection's variables rather than a
// real axis of the rendered variable, which is selected separately.
export function getSteppingDims(dimensions) {
  return Object.entries(dimensions ?? {})
    .filter(([, v]) => v.type !== "spatial" && v.type !== "bands" && (Array.isArray(v.values) || v.extent))
    .map(([key]) => key);
}

// Slider for a continuous / evenly-spaced axis (temporal, or an ordinal axis
// with a regular numeric `step` such as day-of-year); dropdown for a categorical
// or irregular one (sex, the irregular age bands). An explicit
// `ogs:control` on the dimension overrides the heuristic.
export function controlForDim(dim) {
  const hint = dim["ogs:control"];
  if (hint === "slider" || hint === "dropdown") return hint;
  if (dim.type === "temporal" || typeof dim.step === "number") return "slider";
  return "dropdown";
}

export function dimLabel(key, dim) {
  if (dim.type === "temporal") return "Time step";
  if (key === "dayofyear") return "Day of year";
  return key.charAt(0).toUpperCase() + key.slice(1).replace(/_/g, " ");
}

// Human label for one step. Integer age bands render as ranges (0, 1–4, …, 90+).
export function stepDisplay(key, steps, i) {
  const v = stepLabelAt(steps, i);
  if (key === "age_group" && Array.isArray(steps)) {
    const next = steps[i + 1];
    if (next === undefined) return `${v}+`;
    return next - v === 1 ? `${v}` : `${v}–${next - 1}`;
  }
  return String(v);
}

// Build the step list for a dimension: explicit `values` (temporal or ordinal),
// else a temporal extent + ISO duration step.
export function buildSteps(dimensions, dimKey) {
  const dim = (dimensions ?? {})[dimKey];
  if (!dim) return [];
  if (Array.isArray(dim.values)) return dim.values;
  const [start, end] = dim.extent ?? [];
  const step = dim.step;
  if (!start) return [];
  if (!step || !end) return [start];
  return generateDateRange(start, end, step);
}

export function generateDateRange(start, end, step) {
  const m = step.match(/^P(?:T(\d+)H|(\d+)D|(\d+)M|(\d+)Y)$/);
  if (!m) return [start];
  const sd = new Date(start);
  const ed = new Date(end);
  if (isNaN(sd.getTime()) || isNaN(ed.getTime())) return [start];
  // Months and years must step by the calendar, not a fixed 30-/365-day
  // approximation: the approximation drifts over multi-year ranges and
  // overcounts steps, leaving the slider with more positions than the store
  // has time slices (so the last position reads out of bounds and renders blank).
  if (m[3]) {
    const n = parseInt(m[3]);
    const months =
      (ed.getUTCFullYear() - sd.getUTCFullYear()) * 12 +
      (ed.getUTCMonth() - sd.getUTCMonth());
    return { lazy: true, start, calUnit: "M", n, count: Math.max(1, Math.floor(months / n) + 1) };
  }
  if (m[4]) {
    const n = parseInt(m[4]);
    const years = ed.getUTCFullYear() - sd.getUTCFullYear();
    return { lazy: true, start, calUnit: "Y", n, count: Math.max(1, Math.floor(years / n) + 1) };
  }
  const inc = m[1] ? parseInt(m[1]) * 3_600_000 : parseInt(m[2]) * 86_400_000;
  const count = Math.max(1, Math.floor((ed.getTime() - sd.getTime()) / inc) + 1);
  return { lazy: true, start, inc, count };
}

// Select a step by *index*, explicitly. ZarrLayer resolves a bare value against the
// dimension's coordinate array first, and a CF time axis holds raw offsets (hours since
// epoch) that never match a slider position — so it logged a resolution failure on every
// layer load, then fell through to treating a numeric value as the index. That fallback
// happened to be what we meant, so this worked by accident (CLIM-1003).
//
// Saying it outright drops the wasted coordinate read and the logged failure, and no
// longer depends on a fallback that has since been removed: carbonplan/zarr-layer#87,
// released in 0.9.1, rejects an unresolvable *string* selector instead of silently
// returning index 0, and keeps the direct-index behaviour this relies on. Every write to
// `selector` goes through here so they cannot drift apart.
export function indexSelection(index) {
  return { selected: index, type: "index" };
}

export function stepCount(steps) {
  return Array.isArray(steps) ? steps.length : steps.count;
}

export function stepLabelAt(steps, i) {
  if (Array.isArray(steps)) {
    const v = steps[i];
    // Explicit `values` cover two kinds of axis: ordinal ones list numbers
    // (day-of-year) or category names (sex), which pass through untouched, while an
    // irregular temporal axis lists ISO timestamps. Those want the same granularity
    // trimming the generated branches below apply, so a dekadal axis reads
    // "2024-12-21" rather than "2024-12-21T00:00:00Z" on every step.
    if (typeof v === "string") {
      const midnight = v.match(/^(\d{4}-\d{2}-\d{2})T00:00(?::00(?:\.0+)?)?Z?$/);
      if (midnight) return midnight[1];
      if (/^\d{4}-\d{2}-\d{2}T/.test(v)) return v.slice(0, 16).replace("T", " ");
    }
    return v;
  }
  const sd = new Date(steps.start);
  // Label at the granularity of the step: year for P1Y, year-month for P1M,
  // date for daily, date+time for sub-daily — so a yearly axis shows "2026",
  // not "2026-01-01".
  if (steps.calUnit === "M") {
    const d = new Date(sd);
    d.setUTCMonth(d.getUTCMonth() + i * steps.n);
    return d.toISOString().slice(0, 7);
  }
  if (steps.calUnit === "Y") {
    const d = new Date(sd);
    d.setUTCFullYear(d.getUTCFullYear() + i * steps.n);
    return d.toISOString().slice(0, 4);
  }
  const iso = new Date(sd.getTime() + i * steps.inc).toISOString();
  return steps.inc < 86_400_000 ? iso.slice(0, 16).replace("T", " ") : iso.slice(0, 10);
}
