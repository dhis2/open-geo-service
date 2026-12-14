"""aggregate_spatial_weighted — weighted zonal statistics plugin process."""

from typing import Any, Callable, cast

import numpy as np
import rioxarray  # noqa: F401  # pyright: ignore[reportUnusedImport]
import xarray as xr
import xvec  # type: ignore[import-untyped]  # noqa: F401  # pyright: ignore[reportUnusedImport]

from open_geo_service.process import process

REDUCERS = ("mean", "sum", "min", "max", "median")
"""The statistics the weighted aggregation offers: the methods a DHIS2 export can declare."""

READ_CHUNK_BYTES = 512 * 2**20
"""The most raster data read into memory at once, the same bound as the reference implementation.

exactextract reads a cube one step of its non-spatial axis at a time. Handed a lazy cube, each of
those reads goes back to the store and decompresses whole store chunks for one step, so a store
chunked 61 days deep had each chunk decompressed 61 times: a year of daily seNorge over Norway's
357 municipalities took 300 s. Reading a chunk of steps at once, made of whole store chunks, reads
each store chunk once (20 s), and the bound keeps a long series from being loaded whole.
"""


def _read_chunks(raster: xr.DataArray) -> tuple[str | None, list[slice]]:
    """Slices of the longest non-spatial axis, each within `READ_CHUNK_BYTES`, along the store chunks.

    Consecutive store chunks are grouped while they fit, so a read chunk never splits a store chunk
    unless that store chunk alone is over the bound; then it is split into steps that fit. A 2-D
    raster is read in one go.
    """
    other = [dim for dim in raster.dims if dim not in ("x", "y")]
    if not other:
        return None, [slice(None)]
    dim = str(max(other, key=lambda name: raster.sizes[name]))
    step_bytes = raster.dtype.itemsize * raster.size // raster.sizes[dim]
    per_read = max(1, READ_CHUNK_BYTES // max(1, step_bytes))
    store_chunks = raster.chunksizes.get(dim) if raster.chunks else None
    sizes = list(store_chunks) if store_chunks else [raster.sizes[dim]]

    reads: list[slice] = []
    start = end = 0
    for size in sizes:
        if end > start and end - start + size > per_read:
            reads.append(slice(start, end))
            start = end
        end += size
        while end - start > per_read:
            reads.append(slice(start, start + per_read))
            start += per_read
    if end > start:
        reads.append(slice(start, end))
    return dim, reads


@process(
    summary="Aggregate a raster data cube over vector geometries using spatially weighted statistics.",
    description="For each polygon, pixels overlapping the polygon are spatially "
    "aggregated using their fractional spatial overlap as weights. A point takes the value "
    "of the pixel it falls in.",
    parameters={
        "data": {
            "description": "A raster data cube.",
            "schema": {
                "type": "object",
                "subtype": "datacube",
                "dimensions": [{"type": "spatial", "axis": ["x", "y"]}],
            },
        },
        "geometries": {
            "description": (
                "A vector data cube (a GeoDataFrame or xvec cube), or GeoJSON: a FeatureCollection, "
                "Feature or geometry. Each feature's id is kept as the result's `feature_id`."
            ),
            "schema": [
                {"type": "object", "subtype": "datacube", "dimensions": [{"type": "geometry"}]},
                {"type": "object", "subtype": "geojson"},
            ],
        },
        "reducer": {
            "description": (
                "The statistic, by name. The pixels are weighted by their overlap with the geometry, "
                "which exactextract does for these named statistics only, not for a reducer process."
            ),
            "schema": {"type": "string", "enum": list(REDUCERS)},
        },
    },
)
def aggregate_spatial_weighted(
    data: xr.Dataset | xr.DataArray,
    geometries: Any,
    reducer: str | Callable,
) -> xr.DataArray:
    """Spatially aggregate raster values over vector geometries using fractional pixel overlap as weights.

    For each polygon, only the portion of each pixel covered by the
    polygon contributes to the aggregation. The specified reducer
    determines how the values are aggregated. A point takes the value of the
    pixel it falls in, whatever the reducer; lines and multipoints are refused.

    Parameters
    ----------
    data
        Raster data cube to aggregate (either xr.DataArray or single-variable xr.Dataset).
    geometries
        Vector geometries over which to aggregate the raster values.
    reducer
        The statistic to calculate, by name: one of mean, sum, min, max or median. A reducer
        process is refused, since exactextract weights by overlap only for named statistics.

    Returns:
    -------
    VectorCube
        Vector data cube (xr.DataArray named after the input variable) containing one aggregated
        value per geometry, with the geometries on `geometry`, each feature's id as `feature_id`,
        the share of the feature with valid cells as `coverage` (for a point, 1 or 0), and the
        non-spatial dimensions of the input cube preserved. A feature without valid cells has no value (NaN), whatever
        the reducer.
    """
    # NOTE: adapted from openeo_processes_dask.processes.aggregate_spatial to support exactextract
    from open_geo_service.data_manager.services.utils import get_x_y_dims
    from open_geo_service.shared.classes import cube_classes
    from open_geo_service.shared.provenance import record_features, record_spatial_aggregation
    from open_geo_service.shared.vectors import (
        SPATIAL_REDUCER_ATTR,
        features_on_raster,
        single_raster,
        vector_result,
    )

    # Validate the reducer argument
    if not isinstance(reducer, str) or reducer not in REDUCERS:
        raise ValueError(
            f"aggregate_spatial_weighted: reducer must be one of {', '.join(REDUCERS)}, by name; "
            "to aggregate with an openEO reducer process, use aggregate_spatial instead"
        )

    # Ensure the input data is a single raster variable (DataArray)
    raster = single_raster(data)

    # Protect against aggregating categorical datasets using this process
    if cube_classes(raster) is not None:
        # Averaging codes gives a plausible but wrong class: land cover 10 and 50 average to 30.
        raise ValueError(
            f"aggregate_spatial_weighted: '{raster.name or 'the input'}' is a categorical dataset, so "
            f"'{reducer}' would aggregate class codes as numbers; use aggregate_spatial_classes for a "
            "share, majority or total per class"
        )

    # Process and prepare the input geometries
    record_features(geometries)
    frame = features_on_raster(geometries, raster)

    # The cube's own spatial axes may be x/y, lon/lat or longitude/latitude. exactextract finds
    # only x and y, so they are renamed; the aggregation consumes them, so no name reaches the result.
    x_dim, y_dim = get_x_y_dims(raster)
    if (x_dim, y_dim) != ("x", "y"):
        raster = raster.rename({x_dim: "x", y_dim: "y"}).rio.set_spatial_dims(x_dim="x", y_dim="y")

    # Points are sampled, areas aggregated; the parts are put back in the features' order.
    kinds = frame.geom_type
    unsupported = sorted(set(kinds) - {"Point", "Polygon", "MultiPolygon"})
    if unsupported:
        raise ValueError(
            f"aggregate_spatial_weighted: takes polygons and points, not {', '.join(unsupported)}; "
            "split a MultiPoint into one feature per point"
        )
    is_point = (kinds == "Point").to_numpy()
    parts = []
    if (~is_point).any() or is_point.size == 0:  # no features at all give an empty result, as before
        parts.append(_aggregate_areas(raster, frame[~is_point], reducer))
    if is_point.any():
        parts.append(_sample_points(raster, frame[is_point]))
    combined = parts[0] if len(parts) == 1 else cast(xr.DataArray, xr.concat(parts, dim="geometry"))
    order = np.argsort(np.concatenate([np.flatnonzero(~is_point), np.flatnonzero(is_point)]))
    vec_cube = combined.isel(geometry=order).assign_coords(geometry=("geometry", frame.geometry.to_numpy()))

    # The named method, so a DHIS2 export can check the aggregation it declares against this one.
    record_spatial_aggregation(reducer)
    result = vector_result(vec_cube, raster, frame.index)
    result.attrs[SPATIAL_REDUCER_ATTR] = reducer
    return result


def _aggregate_areas(raster: xr.DataArray, frame: Any, reducer: str) -> xr.DataArray:
    """The weighted statistic of each polygon, with its coverage, on a plain `geometry` dimension."""
    from open_geo_service.shared.vectors import COVERAGE_COORD, FEATURE_ID_COORD

    # Run xvec zonal stats with exactextract backend. `count` is the valid share of each cell
    # summed over the feature, for its coverage.
    dim, reads = _read_chunks(raster)
    parts = [
        (raster if dim is None else raster.isel({dim: read}))
        .load()
        .xvec.zonal_stats(frame.geometry, x_coords="x", y_coords="y", method="exactextract", stats=[reducer, "count"])
        for read in reads
    ]
    stats: xr.DataArray = parts[0] if len(parts) == 1 else cast(xr.DataArray, xr.concat(parts, dim=str(dim)))
    count = stats.sel(zonal_statistics="count", drop=True)
    # A feature without valid cells has no value: exactextract gives such a feature a sum of 0.
    vec_cube = stats.sel(zonal_statistics=reducer, drop=True).where(count > 0)
    vec_cube.coords[COVERAGE_COORD] = _coverage(count, frame, raster)
    # The shapes are put back once the points join; xvec's geometry index would not concatenate.
    vec_cube = vec_cube.drop_vars(["geometry", FEATURE_ID_COORD], errors="ignore")
    return vec_cube.transpose("geometry", ...)


def _sample_points(raster: xr.DataArray, frame: Any) -> xr.DataArray:
    """The value of the cell each point falls in, with coverage 1 where it has one and 0 where not.

    One selection reads only the points' cells. A point within a thousandth of a cell of an edge
    takes the cell to its north-east, as stored coordinates carry float noise and a point given on
    an edge would otherwise fall a hair to either side of it. A point outside the grid has no value.
    """
    from open_geo_service.shared.vectors import COVERAGE_COORD

    resolution = raster.rio.resolution()
    indexers: dict[str, xr.DataArray] = {}
    inside = np.ones(len(frame), dtype=bool)
    for dim, positions, step in (("x", frame.geometry.x, resolution[0]), ("y", frame.geometry.y, resolution[1])):
        centres = raster[dim].to_numpy()
        first, size = float(centres.min()), len(centres)
        cell = np.floor(np.round((positions.to_numpy() - first) / abs(float(step)) + 0.5, 3)).astype(int)
        inside &= (cell >= 0) & (cell < size)
        # Counted from the lowest centre, which is the last one on a north-up grid.
        cell = np.clip(cell, 0, size - 1)
        indexers[dim] = xr.DataArray(cell if centres[0] <= centres[-1] else size - 1 - cell, dims="geometry")
    sampled = raster.isel(indexers).drop_vars(["x", "y"], errors="ignore").load()
    sampled = sampled.where(xr.DataArray(inside, dims="geometry"))
    sampled.coords[COVERAGE_COORD] = sampled.notnull().astype(float)
    return sampled.transpose("geometry", ...)


def _coverage(count: xr.DataArray, frame: Any, raster: xr.DataArray) -> xr.DataArray:
    """The share of each feature's area with valid cells, 0 to 1, from exactextract's `count`.

    Both areas are planar in the raster's CRS, as exactextract measures cell coverage, so the
    share is exact for a geographic grid too. A feature partly outside the raster counts the part
    outside as not covered. A feature without area (a point) has no coverage.
    """
    import warnings

    x_res, y_res = raster.rio.resolution()
    with warnings.catch_warnings():
        # Planar degrees on purpose, see above.
        warnings.filterwarnings("ignore", message="Geometry is in a geographic CRS", category=UserWarning)
        areas = frame.geometry.area.to_numpy()
    area = xr.DataArray(areas, dims="geometry").where(areas > 0)
    return (count * abs(float(x_res) * float(y_res)) / area).clip(max=1.0)
