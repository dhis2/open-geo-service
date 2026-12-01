"""load_table -- a table dataset's stored values as a vector cube over the features they report on (CLIM-1558)."""

from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np
import xarray as xr
import xvec  # type: ignore[import-untyped]  # noqa: F401  # pyright: ignore[reportUnusedImport]

from open_geo_service.process import process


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
    *geometries*; a feature without values for a period is missing (NaN) there.
    """
    from open_geo_service.ingestions.services import published_table_artifacts_by_dataset
    from open_geo_service.shared.provenance import record_features, record_source, record_spatial_aggregation
    from open_geo_service.shared.time import stamp_cadence
    from open_geo_service.shared.vectors import SPATIAL_REDUCER_ATTR, attach_feature_ids, geometries_to_frame
    from open_geo_service.tables import store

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
    rows = store.read_rows(record, start=start, end=end).to_pylist()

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
    if record.units:
        cube.attrs["units"] = record.units
    # The aggregation schema's `reducer`: the statistic each value was aggregated with.
    reducers = {row["reducer"] for row in rows} if declared.column("reducer") is not None else set()
    if len(reducers) == 1 and (reducer := next(iter(reducers))) is not None:
        cube.attrs[SPATIAL_REDUCER_ATTR] = reducer
        # The aggregation that produced the values, so a DHIS2 export can check what it declares.
        record_spatial_aggregation(reducer)
    record_source(id, record)
    stamp_cadence(cube, record.period_type)
    return cube


def _bounds(temporal_extent: Any, period_type: str | None) -> tuple[date | None, date | None]:
    """The first and last period starts to load, from an openEO temporal extent; None for an open end."""
    from open_geo_service.shared.time import parse_period_string_to_datetime
    from open_geo_service.tables.store import start_of_period

    if temporal_extent is None:
        return None, None
    if not isinstance(temporal_extent, (list, tuple)) or len(temporal_extent) != 2:
        raise ValueError("load_table: temporal_extent must be [start, end]")
    bounds: list[date | None] = []
    for value in temporal_extent:
        if value is None:
            bounds.append(None)
        else:
            day = parse_period_string_to_datetime(str(value)).date()
            bounds.append(start_of_period(day, period_type))
    return bounds[0], bounds[1]
