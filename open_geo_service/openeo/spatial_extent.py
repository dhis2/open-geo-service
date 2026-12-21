"""The bounding box of `load_collection` and `filter_bbox`, in its own CRS, and the raster cells it selects."""

from __future__ import annotations

from typing import Any, TypeVar

import xarray as xr
from fastapi import HTTPException

_WGS84 = "EPSG:4326"

_Cube = TypeVar("_Cube", xr.Dataset, xr.DataArray)


def bbox_to_dict(extent: Any) -> dict[str, float] | None:
    """Normalise a BoundingBox object or plain dict to a lowercase-keyed dict."""
    if extent is None:
        return None
    if isinstance(extent, dict):
        _coord_keys = {"west", "south", "east", "north"}
        return {k.lower(): float(v) for k, v in extent.items() if k.lower() in _coord_keys and v is not None}
    # openeo_pg_parser_networkx BoundingBox pydantic model
    return {
        "west": float(extent.west),
        "south": float(extent.south),
        "east": float(extent.east),
        "north": float(extent.north),
    }


def spatial_extent_with_crs(extent: Any, argument: str = "load_collection: spatial_extent") -> dict[str, Any] | None:
    """The bbox as `load_features` takes it: west/south/east/north, plus the CRS when declared.

    A plain object passes through unchanged for `load_features` to validate, so a missing or
    non-numeric coordinate is reported against `spatial_extent`. `load_collection` is registered
    without a process spec, so any other value can arrive here too and is refused by name.
    """
    if extent is None or isinstance(extent, dict):
        return extent
    if not all(hasattr(extent, key) for key in ("west", "south", "east", "north")):
        raise ValueError(f"{argument} must be a bounding box object, got {type(extent).__name__}")
    bbox: dict[str, Any] | None = bbox_to_dict(extent)
    if bbox is None:
        return None
    crs = getattr(extent, "crs", None)
    if crs is not None:
        bbox["crs"] = crs
    return bbox


def grid_dims(cube: Any) -> tuple[str, str] | None:
    """The x and y dimensions of a raster cube, or None for anything else (a vector cube)."""
    dims = getattr(cube, "dims", ())
    x_dim = next((d for d in ("x", "longitude") if d in dims), None)
    y_dim = next((d for d in ("y", "latitude") if d in dims), None)
    return None if x_dim is None or y_dim is None else (x_dim, y_dim)


def select_spatial_extent(
    ds: _Cube, spatial_extent: Any, dataset_id: str | None, argument: str = "load_collection: spatial_extent"
) -> _Cube:
    """The cells of *ds* inside *spatial_extent*, given in any CRS (EPSG:4326 when it names none).

    The one rule for cutting a raster cube to a box: `load_collection` and `filter_bbox` both call
    it, and *argument* names the calling process and its argument in an error.

    The extent is transformed into the dataset's own CRS, as a box containing the whole of it,
    and the cells in that box are selected. In another CRS that box reaches beyond the extent,
    so the cells whose centres fall outside the extent are then set to NaN. An extent that
    selects no cells is refused with the dataset's extent in the CRS the request used. An
    extent with a bound left out is refused.
    """
    from open_geo_service.shared.crs import crs_code, dataset_crs, transform_bbox

    extent = spatial_extent_with_crs(spatial_extent, argument)
    bbox = bbox_to_dict(extent)
    if bbox is None:
        return ds
    if missing := [side for side in ("west", "south", "east", "north") if side not in bbox]:
        # Not the whole dataset: an extent with a bound left out is a mistake, not a request for everything.
        raise HTTPException(status_code=400, detail=f"{argument} has no {', '.join(missing)}")
    dims = grid_dims(ds)
    if dims is None:
        return ds
    x_dim, y_dim = dims
    requested = crs_code((extent or {}).get("crs") or _WGS84)
    stored = dataset_crs(ds)
    try:
        west, south, east, north = transform_bbox(
            (bbox["west"], bbox["south"], bbox["east"], bbox["north"]), source=requested, target=stored
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"{argument}: {exc}") from None

    selected = ds.sel({x_dim: _ascending_or_descending(ds.coords[x_dim], west, east)})
    selected = selected.sel({y_dim: _ascending_or_descending(ds.coords[y_dim], south, north)})
    inside = None
    if requested != stored and selected.sizes[x_dim] and selected.sizes[y_dim]:
        inside = _centres_inside(selected, x_dim, y_dim, stored, requested, bbox)
    if selected.sizes[x_dim] == 0 or selected.sizes[y_dim] == 0 or (inside is not None and not inside.any()):
        available = _extent_in(ds, x_dim, y_dim, stored, requested)
        of = f"dataset '{dataset_id}'" if dataset_id else "the data cube"
        raise HTTPException(
            status_code=400,
            detail=(
                f"{argument} selects no cells of {of}. "
                f"Its extent in {_crs_name(requested)} is west {available[0]:.6g}, south {available[1]:.6g}, "
                f"east {available[2]:.6g}, north {available[3]:.6g}."
            ),
        )
    if inside is None:
        return selected
    if isinstance(selected, xr.DataArray):
        return selected.where(inside)
    # Only the variables on the grid: a mask broadcast onto any other would give it the grid's dimensions.
    return selected.assign(
        {name: var.where(inside) for name, var in selected.data_vars.items() if x_dim in var.dims and y_dim in var.dims}
    )


def _centres_inside(
    ds: _Cube, x_dim: str, y_dim: str, stored: str, requested: str, bbox: dict[str, float]
) -> xr.DataArray:
    """Whether each cell centre of *ds*, transformed into *requested*, lies inside *bbox*.

    Transformed a strip of rows at a time, so only the boolean mask is held for the whole grid
    (one byte a cell), not the four float grids of centres before and after the transform.
    """
    import numpy as np
    from pyproj import Transformer

    transformer = Transformer.from_crs(stored, requested, always_xy=True)
    xs = ds.coords[x_dim].values
    ys = ds.coords[y_dim].values
    inside = np.empty((len(ys), len(xs)), dtype=bool)
    rows = max(1, _STRIP_CELLS // len(xs))
    for start in range(0, len(ys), rows):
        x, y = transformer.transform(*np.meshgrid(xs, ys[start : start + rows]))
        inside[start : start + rows] = (
            (x >= bbox["west"]) & (x <= bbox["east"]) & (y >= bbox["south"]) & (y <= bbox["north"])
        )
    return xr.DataArray(inside, coords={y_dim: ds.coords[y_dim], x_dim: ds.coords[x_dim]}, dims=(y_dim, x_dim))


# Cell centres _centres_inside transforms at once: four float64 grids of this many cells, 32 MiB.
_STRIP_CELLS = 1 << 20


def _ascending_or_descending(coord: xr.DataArray, low: float, high: float) -> slice:
    """The slice from *low* to *high* along *coord*, which may run either way (ERA5 latitudes descend)."""
    values = coord.values
    return slice(high, low) if len(values) > 1 and values[0] > values[-1] else slice(low, high)


def _extent_in(ds: _Cube, x_dim: str, y_dim: str, stored: str, target: str) -> tuple[float, float, float, float]:
    """The dataset's bounds, from its outermost cell centres, expressed in *target*."""
    from open_geo_service.shared.crs import transform_bbox

    bounds = (
        float(ds.coords[x_dim].min()),
        float(ds.coords[y_dim].min()),
        float(ds.coords[x_dim].max()),
        float(ds.coords[y_dim].max()),
    )
    return transform_bbox(bounds, source=stored, target=target)


def _crs_name(code: str) -> str:
    return "lon/lat (EPSG:4326)" if code == _WGS84 else code
