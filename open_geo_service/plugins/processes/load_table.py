"""load_table -- a table dataset's stored values as a vector cube over the features they report on (CLIM-1558)."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

import numpy as np
import xarray as xr
import xvec  # type: ignore[import-untyped]  # noqa: F401  # pyright: ignore[reportUnusedImport]

from open_geo_service.process import process
from open_geo_service.tables.schemas import TableSchema


@process(
    summary="Load a table dataset's values per feature and period",
    parameters={
        "id": {"description": "Table dataset id, as listed under GET /datasets with itemType table."},
        "geometries": {
            "description": (
                "The features the table reports on, as GeoJSON: each feature's `id` is matched to the "
                "table's feature column, and becomes the result's `feature_id`."
            )
        },
        "temporal_extent": {
            "description": "Periods to load as [start, end], both inclusive, as period strings or dates; all when null."
        },
    },
)
def load_table(id: str, geometries: Any, temporal_extent: Any = None) -> xr.DataArray:
    """A published table dataset's values as the vector cube an aggregation returns: time by feature.

    The stored values are what an earlier aggregation computed, so a workflow that sends them on
    (to DHIS2, say) needs no raster and does not compute them again. The cube has the shape
    `aggregate_spatial_weighted` gives, with the table's cadence, unit and reducer, so the
    destinations that take an aggregation's result take this one too.

    The table must hold one value per feature and period: a table with a class, a second reducer
    or another key column that varies is refused. A feature the table reports on must be among
    *geometries*; a feature without values for a period is missing (NaN) there. Only values for
    the feature collection's current version are read: after a boundary refresh, the values for
    the earlier boundaries are out of date until the table's pipeline has written new ones.
    """
    from open_geo_service.ingestions import access
    from open_geo_service.ingestions.services import published_table_artifacts_by_dataset
    from open_geo_service.shared.provenance import record_features, record_source, record_spatial_aggregation
    from open_geo_service.shared.time import stamp_cadence
    from open_geo_service.shared.vectors import SPATIAL_REDUCER_ATTR, attach_feature_ids, geometries_to_frame
    from open_geo_service.tables import store

    # Refused for a reader the table is restricted against, and noted as an input either way, so a
    # result is held to the table's policy, now and if it is restricted later (CLIM-1482).
    access.load(id)
    record = published_table_artifacts_by_dataset().get(id)
    if record is None:
        raise ValueError(f"load_table: '{id}' is not a published table dataset")
    declared = store.schema_of(record)
    feature_column, period_column = declared.represented_by("feature_id"), declared.represented_by("period_start")
    if feature_column is None or period_column is None or len(declared.values) != 1:
        raise ValueError(
            f"load_table: table dataset '{id}' needs a feature column, a period column and one value column"
        )
    value_column = declared.values[0]
    start, end = _bounds(temporal_extent, record.period_type)
    rows = _current_version_rows(store.read_rows(record, start=start, end=end).to_pylist(), declared)

    _require_bound_collection(id, rows, declared)
    record_features(geometries)
    frame = geometries_to_frame(geometries)
    ids = [str(label) for label in frame.index]
    if unknown := sorted({str(row[feature_column]) for row in rows} - set(ids)):
        raise ValueError(
            f"load_table: table dataset '{id}' holds values for features the geometries lack: {unknown[:5]}; "
            "bind the feature collection the table was computed for"
        )
    periods = sorted({row[period_column] for row in rows})
    cells: dict[tuple[date, str], Any] = {}
    for row in rows:
        cell = (row[period_column], str(row[feature_column]))
        if cell in cells:
            varying = [
                name
                for name in declared.key
                if name not in (feature_column, period_column) and len({row[name] for row in rows}) > 1
            ]
            raise ValueError(
                f"load_table: table dataset '{id}' holds more than one value for feature '{cell[1]}' in "
                f"{cell[0]}; it varies by {varying}, and a cube holds one value per feature and period"
            )
        cells[cell] = row[value_column]
    values = np.full((len(periods), len(ids)), np.nan)
    position = {feature: index for index, feature in enumerate(ids)}
    for index, period in enumerate(periods):
        for feature in ids:
            value = cells.get((period, feature))
            if value is not None:
                values[index, position[feature]] = value

    cube: xr.DataArray = xr.DataArray(
        values,
        dims=("t", "geometry"),
        coords={"t": np.array(periods, dtype="datetime64[ns]"), "geometry": frame.geometry.to_numpy()},
        name=value_column,
    ).xvec.set_geom_indexes("geometry", crs=frame.crs)
    cube = attach_feature_ids(cube, ids, "geometry")
    if unit := store.unit_of(record, value_column):
        cube.attrs["units"] = unit
    # The aggregation schema's `reducer`: the statistic each value was aggregated with.
    reducers = {row["reducer"] for row in rows} if declared.column("reducer") is not None else set()
    if len(reducers) == 1 and (reducer := next(iter(reducers))) is not None:
        cube.attrs[SPATIAL_REDUCER_ATTR] = reducer
        # The aggregation that produced the values, so a DHIS2 export can check what it declares.
        record_spatial_aggregation(reducer)
    record_source(id, record)
    stamp_cadence(cube, record.period_type)
    return cube


def _require_bound_collection(table_id: str, rows: list[dict[str, Any]], declared: TableSchema) -> None:
    """Refuse geometries from a registered collection other than the one the table's rows report on.

    A collection with the same feature ids but other shapes would pass the id check and give the
    rows shapes they were not computed for. The collections this execution loaded (`load_features`)
    say which one the geometries are; inline GeoJSON names none, so it is checked by id alone.
    """
    from open_geo_service.features.services import registered_collections
    from open_geo_service.shared.provenance import observed_sources

    collection_column = declared.represented_by("collection_id")
    if collection_column is None or not rows:
        return
    registered = registered_collections()
    loaded = {str(source["collection_id"]) for source in observed_sources()} & set(registered)
    reported = {str(row[collection_column]) for row in rows}
    if loaded and not reported <= loaded:
        raise ValueError(
            f"load_table: table dataset '{table_id}' reports on {sorted(reported)}, but the geometries are "
            f"from {sorted(loaded)}; bind the feature collection the table was computed for"
        )


def _current_version_rows(rows: list[dict[str, Any]], declared: TableSchema) -> list[dict[str, Any]]:
    """The *rows* computed for their feature collection's current version; all of them without a version column."""
    from open_geo_service.features.bindings import version_instant
    from open_geo_service.features.services import registered_collections

    version_column, collection_column = (
        declared.represented_by("collection_version"),
        declared.represented_by("collection_id"),
    )
    if version_column is None or collection_column is None:
        return rows
    collections = registered_collections()

    def current(row: dict[str, Any]) -> bool:
        record = collections.get(str(row[collection_column]))
        version = row[version_column]
        return record is None or version is None or version_instant(version) == version_instant(record.created_at)

    return [row for row in rows if current(row)]


_QUARTER = re.compile(r"(?P<year>\d{4})-Q(?P<quarter>[1-4])")


def _bounds(temporal_extent: Any, period_type: str | None) -> tuple[date | None, date | None]:
    """The first and last period starts to load, from an openEO temporal extent; None for an open end.

    Each bound is a date or a period as the table names it (`2026-01`, `2026-W02`, `2026-Q2`).
    """
    from open_geo_service.openeo.execution import _temporal_to_list
    from open_geo_service.shared.time import parse_period_string_to_datetime
    from open_geo_service.tables.store import start_of_period

    # The openEO parser hands a temporal interval over as an object, not a list.
    extent = _temporal_to_list(list(temporal_extent) if isinstance(temporal_extent, tuple) else temporal_extent)
    if extent is None:
        return None, None
    if len(extent) != 2:
        raise ValueError("load_table: temporal_extent must be [start, end]")
    bounds: list[date | None] = []
    for value in extent:
        if value is None:
            bounds.append(None)
        elif quarter := _QUARTER.fullmatch(value):
            bounds.append(date(int(quarter["year"]), 3 * int(quarter["quarter"]) - 2, 1))
        else:
            day = parse_period_string_to_datetime(value).date()
            bounds.append(start_of_period(day, period_type))
    return bounds[0], bounds[1]
