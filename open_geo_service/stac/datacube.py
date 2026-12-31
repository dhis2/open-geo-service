"""The datacube fields of a raster collection, read from its store.

`cube:dimensions` with their steps or values, `cube:variables` with their CF attributes, bands
with statistics and nodata, and the temporal extent and reference system.
"""

from __future__ import annotations

import itertools
import logging
import math
from typing import Any

import numpy as np
import pandas as pd
import xarray as xr

from open_geo_service.ingestions.schemas import ArtifactRecord
from open_geo_service.shared import forecast
from open_geo_service.shared.crs import canonical_crs_code
from open_geo_service.shared.time import (
    Cadence,
    parse_period_string_to_datetime,
    period_cadence,
)
from open_geo_service.stac import document_parts

logger = logging.getLogger(__name__)

# CF attributes surfaced from the store onto cube:variables, as `cf:`-prefixed STAC fields.
# The CF extension's schema defines `cf:cell_methods` as an array of strings, so the CF string
# ("time: mean") is emitted as its one entry: ["time: mean"]. The extension's README also shows
# a plain string for methods that span axes, but its schema refuses one, and the schema is what
# a validating client applies (CLIM-1484). Nor is the string split into the README's per-
# dimension array: that needs CF axis names mapped onto cube dimension names, and cannot express
# a method spanning several axes, so one entry holding the whole CF string loses nothing.
_CF_VARIABLE_ATTRS = ("standard_name", "cell_methods")


def _cf_field(key: str, value: str) -> str | list[str]:
    """A CF attribute as the CF extension's schema types its field."""
    return [value] if key == "cell_methods" else value


# CF section 2.6.2 "Description of file contents". Of the six attributes there, these four are
# the ones CF permits on a variable: "We wish to allow the newly defined attributes, i.e.,
# institution, source, references, and comment, to be either global or assigned to individual
# variables." (`title` and `history` are global-only, so they have no place on cube:variables.)
# Checked against both CF 1.10 and current, which agree.
#
# CF is formally the *netCDF* Climate and Forecast Metadata Conventions, and GeoZarr does not
# require it — "CF in Zarr" is listed there as a convention still under consideration. So this
# is not inherited: it is OGS choosing CF and applying it consistently, which it already does
# via `shared/cf.py` and by emitting `cf:standard_name` / `cf:cell_methods` through the STAC CF
# extension. xarray writes the same attribute names to Zarr as to netCDF, so CF is the de facto
# vocabulary here regardless of which container the bytes land in. Given that choice, 2.6.2 is
# the right authority for which of these are legitimate at variable scope rather than global.
#
# Passed through UNPREFIXED, unlike `_CF_VARIABLE_ATTRS` above. The STAC CF extension v1.0.0
# defines only `cf:standard_name` and `cf:cell_methods` — checked against the published schema
# — so emitting `cf:comment` or `cf:references` would invent fields and then declare
# conformance to an extension that does not define them, and a validating client would reject
# the collection. `attrs` is documented as a passthrough of the store's own CF attribute names,
# which is precisely what these are.
#
# This is an allowlist, not a passthrough of everything: WorldPop rasters arrive carrying
# TIFFTAG_*, STATISTICS_* and AREA_OR_POINT, none of which belongs in a catalogue.
#
# `comment` is the caveat about what the values mean, and the per-variable counterpart to the
# collection description (CLIM-973). `references` is the standard home for attribution, so a
# plugin should use it rather than inventing one. Licensing is deliberately absent: CF has no
# licence attribute, and CLIM-946 is designing proper fields for it.
_CF_CONTENT_ATTRS = ("comment", "references", "institution", "source")


SPATIAL_STEP_DECIMALS = 8


def _override_time_step(collection: dict[str, Any], step: str | None, *, cadence: Cadence) -> None:
    """Set the temporal dimension's ``step`` to the duration, or to an explicit null.

    A regular cadence gets its ISO 8601 duration. An **irregular** one gets ``null``,
    which the datacube extension defines as "irregularly spaced steps" — the only
    truthful answer for a cadence whose periods differ in length, and better than
    leaving whatever xstac inferred, which would imply a regular spacing the data does
    not have.

    A null step alone is not enough for a client, though: without a duration there is
    nothing to extrapolate from, so the accompanying ``values`` must carry the real
    timestamps. See ``_add_temporal_values``, which supplies them.
    """
    if cadence is Cadence.IRREGULAR:
        # No duration can describe a variable-length cadence, so a declared
        # extents.temporal.resolution must not win here: a dekadal template that happens to
        # declare P10D would otherwise publish it and look regular.
        step = None
    elif step is None:
        return
    dimensions = collection.setdefault("cube:dimensions", {})
    for key, value in dimensions.items():
        if isinstance(value, dict) and value.get("type") == "temporal":
            value["step"] = step
            dimensions[key] = value
            return


def _lists_temporal_values(collection: dict[str, Any], time_dimension: str, period_type: Any) -> bool:
    """Whether the temporal dimension will be written without a step, so it must list its values.

    An irregular cadence never has one. An unknown one, such as an openEO result saved without a
    period type, keeps the step xstac inferred, which it leaves out for unevenly spaced timestamps.
    """
    cadence = period_cadence(period_type)
    dim = (collection.get("cube:dimensions") or {}).get(time_dimension)
    return cadence is Cadence.IRREGULAR or (
        cadence is Cadence.UNKNOWN and isinstance(dim, dict) and not dim.get("step")
    )


def _add_temporal_values(collection: dict[str, Any], ds: xr.Dataset, time_dimension: str) -> None:
    """List the temporal dimension's actual timestamps as ``values``.

    Required for an irregular cadence, not decorative. A client builds its time control
    either from explicit ``values`` or by stepping ``extent`` by ``step``; with an
    irregular cadence there is no step to walk, so omitting ``values`` leaves a consumer
    with a single position and no slider. This mirrors ``_build_ordinal_dimensions``,
    which lists values for the same reason on a day-of-year axis.

    Only emitted when there is no step (`_lists_temporal_values`). A regular one is fully described by extent plus
    duration, and listing every timestamp would add one ISO string per period to a cached
    response for no gain — thousands of entries for a multi-year daily store.
    """
    dimensions = collection.get("cube:dimensions") or {}
    dim = dimensions.get(time_dimension)
    if not isinstance(dim, dict) or dim.get("type") != "temporal":
        return
    stamps = pd.DatetimeIndex(np.asarray(ds[time_dimension].values, dtype="datetime64[ns]"))
    dim["values"] = [f"{s.isoformat()}Z" for s in stamps.tz_localize(None)]


def reference_system_for(store_crs: str | int | None) -> int | str:
    """The datacube ``reference_system`` describing a store's spatial axes.

    The datacube extension accepts an EPSG code as a number, or a WKT2 (ISO 19162) or
    PROJJSON string, and defaults to 4326 when absent. An EPSG code is published as the
    number because that is the unambiguous form, and because it is what a client comparing
    against a numeric code expects.

    Anything else is converted to WKT2 rather than passed through: a proj4 string is neither
    WKT2 nor PROJJSON, so publishing one verbatim puts an invalid value in a standard field.
    A CRS we cannot interpret at all leaves nothing honest to publish — the field has no
    "unknown", and omitting it means the same 4326 default — so it falls back to 4326 and
    says so in the log, loudly enough to be found.

    Both cube-building paths must resolve this the same way. They previously did not: the
    temporal path hardcoded ``4326`` for every dataset, so a projected store published its
    UTM metres as degrees, while the static path read the store's own ``proj:code`` and
    published a string. A client reading the field got a different answer, of a different
    type, depending on whether the dataset happened to have a time axis (CLIM-1004).
    """
    if not store_crs:
        return 4326
    code = canonical_crs_code(store_crs)
    prefix, _, tail = code.partition(":")
    if prefix.upper() == "EPSG" and tail.isdigit():
        return int(tail)

    from pyproj import CRS
    from pyproj.exceptions import CRSError

    try:
        parsed = CRS.from_user_input(code)
    except (CRSError, TypeError, ValueError):
        logger.warning(
            "Could not interpret CRS %r as a coordinate reference system; publishing "
            "cube:dimensions reference_system as 4326, which is wrong if the store is "
            "projected. Fix the store's proj:code.",
            code,
        )
        return 4326
    epsg = parsed.to_epsg()
    if epsg is not None:
        return int(epsg)
    return parsed.to_wkt()


def _regular_step(values: Any) -> float | None:
    """The step between a grid axis's coordinates, or None when they are not evenly spaced.

    Within a thousandth of a cell: float coordinates such as WorldPop's are not exactly even,
    and xstac publishes a step only when they are, which leaves a client unable to place a cell.
    """
    coords = np.asarray(values, dtype="float64")
    if coords.size < 2:
        return None
    step = float((coords[-1] - coords[0]) / (coords.size - 1))
    if step == 0 or not np.allclose(np.diff(coords), step, rtol=0, atol=abs(step) / 1000):
        return None
    return step


def _build_static_cube_dimensions(ds: xr.Dataset, x_dim: str, y_dim: str) -> dict[str, Any]:
    """Build minimal cube:dimensions for a dataset with no time axis."""
    crs = reference_system_for(ds.attrs.get("proj:code"))
    x_vals = ds[x_dim].values
    y_vals = ds[y_dim].values
    x_step = _regular_step(x_vals)
    y_step = _regular_step(y_vals)
    return {
        x_dim: {
            "type": "spatial",
            "axis": "x",
            "extent": [float(x_vals.min()), float(x_vals.max())],
            **({"step": x_step} if x_step is not None else {}),
            "reference_system": crs,
        },
        y_dim: {
            "type": "spatial",
            "axis": "y",
            "extent": [float(y_vals.min()), float(y_vals.max())],
            **({"step": y_step} if y_step is not None else {}),
            "reference_system": crs,
        },
    }


def _build_forecast_dimensions(ds: xr.Dataset) -> dict[str, Any]:
    """cube:dimensions entries for a forecast cube's two temporal axes.

    xstac derives the temporal dimension from a single time axis, so neither forecast axis is
    declared without this: ``reference_time`` is datetime-typed and skipped by the ordinal
    builder as "handled by xstac", while ``lead_time`` would appear as an anonymous integer
    axis. A client would then see no time at all.

    ``reference_time`` is declared temporal with explicit ``values``, because the issue times
    are a discrete set with no fixed spacing — a run can be missed. ``lead_time`` stays
    ``other`` with a unit, since the datacube extension has no lead-time type, and carries the
    slider hint so a viewer steps it rather than offering a dropdown of horizons.
    """
    if not forecast.is_forecast_cube(ds):
        return {}
    reference = pd.DatetimeIndex(np.asarray(ds[forecast.REFERENCE_DIM].values, dtype="datetime64[ns]"))
    stamps = [f"{value.isoformat()}Z" for value in reference.tz_localize(None)]
    # Through `lead_values`, never the raw values: a store round-trips the axis as timedelta64,
    # so `int()` on it would publish nanoseconds against the declared unit.
    leads = [int(value) for value in forecast.lead_values(ds)]
    # The unit is the axis's, not always "day" — a seasonal forecast steps in months.
    unit = forecast.lead_unit(ds)
    gaps = {b - a for a, b in itertools.pairwise(leads)}
    return {
        forecast.REFERENCE_DIM: {
            "type": "temporal",
            "extent": [stamps[0], stamps[-1]] if stamps else [None, None],
            "values": stamps,
            "description": "Forecast issue time — when the run that produced this value was made.",
        },
        forecast.LEAD_DIM: {
            "type": "other",
            "values": leads,
            "unit": unit,
            "description": (
                f"{unit.capitalize()}s ahead of the issue time. "
                f"The period described is reference_time plus lead_time {unit}s."
            ),
            # Evenly spaced leads get a step, which readers step through with a slider.
            "step": gaps.pop() if len(gaps) == 1 else None,
        },
    }


def _build_ordinal_dimensions(ds: xr.Dataset, x_dim: str, y_dim: str, time_dim: str | None) -> dict[str, Any]:
    """cube:dimensions entries for non-spatial, non-temporal axes (e.g. ``dayofyear``).

    The datacube/STAC machinery only declares spatial and temporal axes, so an ordinal
    coordinate like a day-of-year climatology axis would otherwise be dropped — and the
    map viewer could not slider it. Declared here with explicit ``values`` (and a ``step``
    for evenly spaced integer axes) so the viewer can step over them.
    """
    import numpy as np

    dims = getattr(ds, "dims", None)
    if not dims:
        return {}
    skip = {x_dim, y_dim} | ({time_dim} if time_dim else set())
    out: dict[str, Any] = {}
    for name in dims:
        if name in skip or name not in ds.coords:
            continue
        coord = ds[name]
        if np.issubdtype(coord.dtype, np.datetime64):
            continue  # a temporal axis — handled by xstac
        values = coord.values.tolist()
        entry: dict[str, Any] = {"type": "other", "values": values}
        if len(values) > 1 and all(isinstance(v, int) for v in values):
            # Only publish a step for a genuinely evenly spaced axis: every
            # consecutive delta must match. Deriving it from the first delta
            # alone would emit a wrong step for irregular integer coordinates.
            deltas = {b - a for a, b in zip(values, values[1:])}
            if len(deltas) == 1:
                (step,) = deltas
                if step:
                    entry["step"] = step
        out[str(name)] = entry
    return out


def _build_cube_variables(ds: xr.Dataset) -> dict[str, Any]:
    """Build cube:variables from an xr.Dataset's data variables."""
    result: dict[str, Any] = {}
    for name in ds.data_vars:
        var = ds[name]
        entry: dict[str, Any] = {
            "type": "data",
            "dimensions": [str(d) for d in var.dims],
            "unit": var.attrs.get("units"),
        }
        # See `_CF_CONTENT_ATTRS`. Both builders must agree or these appear on one path only.
        for key in _CF_CONTENT_ATTRS:
            value = var.attrs.get(key)
            if isinstance(value, str):
                entry.setdefault("attrs", {})[key] = value
        # Surface the CF semantics stamped onto the store so catalog clients can identify the
        # quantity, not just its unit (CLIM-828). Named per the STAC CF extension, which lists
        # `cube:variables` among the places its fields may be used — an unprefixed
        # `standard_name` here is not a field any STAC client is defined to understand.
        for cf_key in _CF_VARIABLE_ATTRS:
            value = var.attrs.get(cf_key)
            if isinstance(value, str):
                entry[f"cf:{cf_key}"] = _cf_field(cf_key, value)
        result[str(name)] = entry
    return result


def _store_bands(ds: xr.Dataset) -> list[dict[str, Any]]:
    """One STAC band per data variable, with the no-data value the store itself declares (CLIM-1860).

    `nodata` is the variable's `_FillValue` or `missing_value` as written, never the template's
    `display.nodata`: that is a rendering choice, which can hide a valid value such as 0, and as
    band `nodata` would tell a client every such cell is missing. A variable
    without dimensions is a helper, left out as `_remove_helper_variables` leaves it out of
    `cube:variables`, so the band names match its keys.
    """
    bands: list[dict[str, Any]] = []
    for name in ds.data_vars:
        variable = ds[name]
        if not variable.dims:
            continue
        band: dict[str, Any] = {"name": str(name)}
        nodata = _stac_nodata(variable.encoding.get("_FillValue", variable.encoding.get("missing_value")))
        if nodata is not None:
            band["nodata"] = nodata
        bands.append(band)
    return bands


def _stac_nodata(value: object) -> int | float | str | None:
    """A fill value as STAC 1.1 writes `nodata`: a number, or "nan", "inf" or "-inf"."""
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if isinstance(value, float) and math.isnan(value):
        return "nan"
    if isinstance(value, float) and math.isinf(value):
        return "inf" if value > 0 else "-inf"
    return value


def _round_spatial_steps(collection: dict[str, Any]) -> None:
    dimensions = collection.get("cube:dimensions")
    if not isinstance(dimensions, dict):
        return
    for key, value in dimensions.items():
        if not isinstance(value, dict) or value.get("type") != "spatial":
            continue
        step = value.get("step")
        if isinstance(step, int | float):
            value["step"] = round(float(step), SPATIAL_STEP_DECIMALS)
            dimensions[key] = value


def _override_temporal_extent_from_artifact(collection: dict[str, Any], artifact: ArtifactRecord) -> None:
    temporal = artifact.coverage.temporal

    def _fmt(v: str | None) -> str | None:
        return parse_period_string_to_datetime(v).isoformat().replace("+00:00", "Z") if v else None

    start = _fmt(temporal.start)
    end = _fmt(temporal.end)
    collection["extent"]["temporal"]["interval"] = [[start, end]]
    dimensions = collection.setdefault("cube:dimensions", {})
    for key, value in dimensions.items():
        if not isinstance(value, dict) or value.get("type") != "temporal":
            continue
        # The collection extent is the artifact's coverage, but a forecast cube's temporal
        # dimension is its *issue* times, which span a different range — coverage reaches past
        # the last run by the forecast horizon. Its extent is set from its own values, so leave
        # it alone rather than stamping the coverage over it.
        if key == forecast.REFERENCE_DIM:
            continue
        value["extent"] = [start, end]
        dimensions[key] = value
        return


def _declare_cf_extension_if_used(collection: dict[str, Any]) -> None:
    """Add the CF extension to ``stac_extensions`` when a ``cf:`` field was actually emitted.

    Declared conditionally rather than always: a dataset whose store carries no CF attributes
    emits no ``cf:`` field, and advertising an extension none of whose fields are present is
    noise a client has to fetch and check for nothing.
    """
    variables = collection.get("cube:variables")
    if not isinstance(variables, dict):
        return
    used = any(
        isinstance(variable, dict) and any(key.startswith("cf:") for key in variable) for variable in variables.values()
    )
    if not used:
        return
    existing = collection.get("stac_extensions")
    extensions = set(existing) if isinstance(existing, list) else set()
    collection["stac_extensions"] = sorted({*extensions, document_parts.CF_EXTENSION})


def _sanitize_variable_attrs(collection: dict[str, Any]) -> None:
    variables = collection.get("cube:variables")
    if not isinstance(variables, dict):
        return
    for _, variable in variables.items():
        if not isinstance(variable, dict):
            continue
        attrs = variable.get("attrs")
        if not isinstance(attrs, dict):
            continue
        kept_attrs: dict[str, str] = {}
        long_name = attrs.get("long_name")
        units = attrs.get("units")
        if isinstance(long_name, str):
            kept_attrs["long_name"] = long_name
        if isinstance(units, str):
            kept_attrs["units"] = units
            variable["unit"] = units
        for key in _CF_CONTENT_ATTRS:
            value = attrs.get(key)
            if isinstance(value, str):
                kept_attrs[key] = value
        # Same CF semantics as _build_cube_variables, for the xstac-produced path. Prefixed at
        # the cube:variable level (a defined STAC CF extension field); unprefixed inside
        # `attrs`, which is a passthrough of the store's own CF attribute names.
        for cf_key in _CF_VARIABLE_ATTRS:
            value = attrs.get(cf_key)
            if isinstance(value, str):
                kept_attrs[cf_key] = value
                variable[f"cf:{cf_key}"] = _cf_field(cf_key, value)
        variable["attrs"] = kept_attrs


def _add_template_attrs(collection: dict[str, Any], name: str | None, template: dict[str, Any]) -> None:
    """Add the template's short name and readable resolution, such as "5 km x 5 km", to the variable's `attrs`.

    No STAC field holds either, and the store does not carry them. The grid step a tool
    computes with is in `cube:dimensions`.
    """
    variables = collection.get("cube:variables")
    variable = variables.get(name) if isinstance(variables, dict) else None
    if not isinstance(variable, dict):
        return
    for key in ("short_name", "resolution"):
        value = template.get(key)
        if isinstance(value, str) and value.strip():
            variable.setdefault("attrs", {})[key] = value.strip()


def _add_band_statistics(collection: dict[str, Any], artifact: ArtifactRecord) -> None:
    """The artifact's recorded statistics on its variable's band, under STAC's names.

    Added after the cached store metadata rather than inside it, because the startup backfill
    records statistics on an existing artifact, which a cached payload would never show.
    Percentiles have no STAC field, so they stay on the record.
    """
    recorded = artifact.statistics
    if recorded is None:
        return
    statistics = {
        name: value
        for name, value in (("minimum", recorded.min), ("maximum", recorded.max), ("mean", recorded.mean))
        if value is not None
    }
    if not statistics:
        return
    for band in collection.get("assets", {}).get("icechunk", {}).get("bands", []):
        if band["name"] == artifact.variable:
            band["statistics"] = statistics


def _remove_helper_variables(collection: dict[str, Any]) -> None:
    variables = collection.get("cube:variables")
    if not isinstance(variables, dict):
        return
    for key in list(variables):
        variable = variables.get(key)
        if not isinstance(variable, dict):
            continue
        dimensions = variable.get("dimensions")
        # xstac can emit scalar CRS/grid-mapping helper variables with no dimensions.
        if isinstance(dimensions, list) and len(dimensions) == 0:
            variables.pop(key, None)
