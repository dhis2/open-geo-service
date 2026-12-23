"""Zonal statistics over a mix of polygons and points, for the aggregation processes.

A point has no area to weight cells by, so it takes the cell it falls in, while a polygon is
aggregated over the cells it covers. `aggregate_spatial_weighted` and `aggregate_spatial_classes`
both split their features this way.
"""

from typing import Any, Callable, cast

import numpy as np
import rioxarray  # noqa: F401  # pyright: ignore[reportUnusedImport]
import xarray as xr


def areas_and_points(
    frame: Any,
    process_id: str,
    *,
    areas: Callable[[Any], xr.DataArray],
    points: Callable[[Any], xr.DataArray],
) -> xr.DataArray:
    """*areas* of the polygons and *points* of the points of *frame*, in the features' order.

    A point has no area to weight cells by, so it takes the cell it falls in (`sample_points`);
    lines and multipoints are refused, naming *process_id*. Each part is on a plain `geometry`
    dimension; the result carries the features' shapes there.
    """
    from open_geo_service.shared.vectors import FEATURE_ID_COORD

    kinds = frame.geom_type.fillna("no geometry")
    unsupported = sorted(set(kinds) - {"Point", "Polygon", "MultiPolygon"})
    if unsupported:
        raise ValueError(
            f"{process_id}: takes polygons and points, not {', '.join(unsupported)}; "
            "split a MultiPoint into one feature per point"
        )
    is_point = (kinds == "Point").to_numpy()
    parts = []
    if (~is_point).any() or is_point.size == 0:  # no features at all give an empty result, as before
        parts.append(areas(frame[~is_point]))
    if is_point.any():
        parts.append(points(frame[is_point]))
    # The shapes are put back once the parts join; xvec's geometry index would not concatenate.
    shapes = ["geometry", FEATURE_ID_COORD]
    parts = [part.drop_vars(shapes, errors="ignore").transpose("geometry", ...) for part in parts]
    combined = parts[0] if len(parts) == 1 else cast(xr.DataArray, xr.concat(parts, dim="geometry"))
    order = np.argsort(np.concatenate([np.flatnonzero(~is_point), np.flatnonzero(is_point)]))
    return combined.isel(geometry=order).assign_coords(geometry=("geometry", frame.geometry.to_numpy()))


def sample_points(raster: xr.DataArray, frame: Any) -> xr.DataArray:
    """The value of the cell each point falls in, with coverage 1 where it has one and 0 where not.

    The coordinates are cell centres, so the nearest centre is the point's own cell; one selection
    reads only those cells. A point outside the grid has no value.
    """
    from shapely.geometry import box

    from open_geo_service.shared.vectors import COVERAGE_COORD

    xs = xr.DataArray(frame.geometry.x.to_numpy(), dims="geometry")
    ys = xr.DataArray(frame.geometry.y.to_numpy(), dims="geometry")
    sampled = raster.sel(x=xs, y=ys, method="nearest").drop_vars(["x", "y"], errors="ignore").load()
    inside = frame.intersects(box(*raster.rio.bounds())).to_numpy()
    sampled = sampled.where(xr.DataArray(inside, dims="geometry"))
    sampled.coords[COVERAGE_COORD] = sampled.notnull().astype(float)
    return sampled.transpose("geometry", ...)
