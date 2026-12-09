"""The statistics of a stored raster, merged from a summary of each period (CLIM-1439, CLIM-2087).

Every period is summarised when it is written, in the same commit, as one row of the store's
`SUMMARY` coordinate: the count and sum of its finite values and its percentiles 0 to 100. The
statistics recorded on the artifact are merged from those rows, so a sync reads them and none of
the data however long the record has grown, and they describe every period: the minimum, maximum
and mean exactly, the percentiles as the distribution the rows describe. A replaced period
replaces its row, and a rollback takes the rows back with the data. See "summary" in
docs/zarr_and_geozarr.md.

Summarised on the full-resolution data, a pyramid's level 0, where the coarser levels are averaged
and understate the extremes; the coarser levels have no rows.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from contextlib import closing
from pathlib import Path
from typing import Any

import numpy as np

from open_geo_service.ingestions.schemas import ArtifactStatistics
from open_geo_service.shared.branches import WRITE_BRANCH

logger = logging.getLogger(__name__)

SUMMARY = "summary"
"""The coordinate holding one row per period: `SUMMARY_COLUMNS` of the summarised variable."""

SUMMARY_DIM = "statistic"
"""The summary's second dimension, along `SUMMARY_COLUMNS`."""

_LEVELS = np.linspace(0.0, 100.0, 101)
SUMMARY_COLUMNS = ("count", "sum", *(f"p{int(level)}" for level in _LEVELS))

SUMMARY_ROWS_PER_CHUNK = 1024
"""Rows per stored chunk: ten years of daily periods are four objects to read."""

_PERCENTILE_STATS = {name: float(name[1:]) for name in ArtifactStatistics.model_fields if name[0] == "p"}
# A dask array's percentiles are merged from its chunks' own. Asked for the seven alone, that put
# WorldPop's p98 at 62 people against an exact 36.5; from 1001, it was within 0.15% of the range.
_DASK_PERCENTILES = np.linspace(0.0, 100.0, 1001)


def summarise(values: Any) -> np.ndarray:
    """One summary row of the finite values of a numpy or dask array; count 0 and no percentiles without any.

    Missing and infinite cells are left out: an infinity (a division by zero in a user's
    process) would otherwise become the minimum or maximum and make the statistics
    unserialisable as JSON.
    """
    import dask.array as da
    from dask.base import compute

    if not isinstance(values, da.Array):
        flat = np.asarray(values, dtype="float64").ravel()
        finite = flat[np.isfinite(flat)]
        if finite.size == 0:
            return _empty_row()
        return np.array([finite.size, finite.sum(), *np.percentile(finite, _LEVELS)])
    flat = da.ravel(values.astype("float64"))
    finite = da.isfinite(flat)
    count, total = compute(finite.sum(), da.where(finite, flat, 0.0).sum())
    if count == 0:
        return _empty_row()
    (dense,) = compute(da.percentile(flat[finite], _DASK_PERCENTILES))
    return np.array([count, total, *np.interp(_LEVELS, _DASK_PERCENTILES, dense)])


def _empty_row() -> np.ndarray:
    return np.array([0.0, 0.0, *np.full(_LEVELS.size, np.nan)])


def summarise_periods(values: Any, time_dim: str | None) -> np.ndarray:
    """A row for each step of *values*' *time_dim*, or one row for the whole without it.

    *values* is a DataArray. The time dimension need not lead: an openEO publication stores a
    multi-band or merged result as ``(bands, t, y, x)``, and a period's row covers every band.
    """
    if time_dim is None or time_dim not in values.dims:
        return summarise(values.data)[None, :]
    return np.stack([summarise(values.isel({time_dim: index}).data) for index in range(values.sizes[time_dim])])


def merge_summaries(rows: np.ndarray) -> ArtifactStatistics | None:
    """The statistics of the values *rows* summarise, or None when none has a finite value.

    The minimum, maximum and mean are exact. A percentile is where the periods' distributions,
    weighted by their counts, reach it; each period's distribution is taken as linear between
    its stored percentiles, so a merged percentile can differ from one over every value by
    part of one percentile step of a single period.
    """
    rows = np.asarray(rows, dtype="float64").reshape(-1, len(SUMMARY_COLUMNS))
    rows = rows[rows[:, 0] > 0]
    if rows.size == 0:
        return None
    counts, quantiles = rows[:, 0], rows[:, 2:]
    low, high = float(quantiles[:, 0].min()), float(quantiles[:, -1].max())
    # Each step between two neighbouring percentiles of a period holds a hundredth of its count.
    starts, ends = quantiles[:, :-1].ravel(), quantiles[:, 1:].ravel()
    mass = np.repeat(counts / 100.0, _LEVELS.size - 1)
    width = ends - starts
    spread = width > 0

    def at_or_below(value: float) -> float:
        share = np.where(spread, np.clip((value - starts) / np.where(spread, width, 1.0), 0.0, 1.0), starts <= value)
        return float((mass * share).sum())

    def percentile(level: float) -> float:
        target, lo, hi = counts.sum() * level / 100.0, low, high
        if at_or_below(low) >= target:
            return low  # a share of values at the minimum, such as dry days
        for _ in range(64):
            middle = (lo + hi) / 2.0
            if middle in (lo, hi):
                break
            lo, hi = (lo, middle) if at_or_below(middle) >= target else (middle, hi)
        return hi

    return ArtifactStatistics(
        min=low,
        max=high,
        mean=float(rows[:, 1].sum() / counts.sum()),
        **{name: percentile(level) for name, level in _PERCENTILE_STATS.items()},
    )


def statistics_of(values: Any) -> ArtifactStatistics | None:
    """The statistics of a dask or numpy array's finite values, or None if it has none."""
    return merge_summaries(summarise(values)[None, :])


def record_summaries(
    store: Any, *, group: str | None, time_dim: str | None, variable: str, rows: Mapping[int, np.ndarray]
) -> None:
    """Write *rows*, by period index, into the `SUMMARY` of a data group of an open store, uncommitted.

    Creates the coordinate when the group has none or summarises another variable, and resizes it
    to the group's time axis, which a write of periods has just extended.
    """
    import zarr

    target = zarr.open_group(store, path=group or "", mode="r+", use_consolidated=False)
    width = len(SUMMARY_COLUMNS)
    length = target.get(time_dim) if time_dim is not None else None
    timed = isinstance(length, zarr.Array)
    shape = (int(length.shape[0]), width) if isinstance(length, zarr.Array) else (width,)
    existing = target.get(SUMMARY)
    if isinstance(existing, zarr.Array) and existing.attrs.get("variable") == variable and existing.ndim == len(shape):
        summary = existing
        if summary.shape != shape:
            summary.resize(shape)
    else:
        if existing is not None:
            del target[SUMMARY]
        summary = target.create_array(
            SUMMARY,
            shape=shape,
            chunks=(SUMMARY_ROWS_PER_CHUNK, width) if timed else (width,),
            dtype="float64",
            fill_value=np.nan,
            dimension_names=(time_dim, SUMMARY_DIM) if timed else (SUMMARY_DIM,),
            attributes={"variable": variable, "columns": " ".join(SUMMARY_COLUMNS)},
        )
        # Named as a coordinate, so xarray reads it as one rather than as a data variable.
        coordinates = str(target.attrs.get("coordinates") or "").split()
        if SUMMARY not in coordinates:
            target.attrs["coordinates"] = " ".join([*coordinates, SUMMARY])
    for index, row in rows.items():
        if timed:
            summary[index] = row
        else:
            summary[:] = row


def summarise_stored(
    store: Any, *, group: str | None, time_dim: str | None, variable: str, indices: Iterable[int] | None = None
) -> dict[int, np.ndarray]:
    """Rows for the periods at *indices* (by default every one) of *variable* as stored in an open store.

    One period at a time, read in its stored chunks. The summary is left out, as a write of
    periods has extended the time axis but not yet it.
    """
    import xarray as xr

    with xr.open_zarr(
        store, group=group, zarr_format=3, chunks={}, decode_timedelta=False, drop_variables=[SUMMARY]
    ) as ds:
        values = ds[variable]
        if time_dim is None or time_dim not in values.dims:
            return {0: summarise(values.data)}
        wanted = range(values.sizes[time_dim]) if indices is None else sorted(set(indices))
        return {index: summarise(values.isel({time_dim: index}).data) for index in wanted}


def ensure_summaries(store: Any, *, group: str | None, time_dim: str | None, variable: str) -> None:
    """Summarise every stored period of a group that has no summary of *variable*, uncommitted.

    A store written before periods were summarised gets its rows once, from its stored data, in
    the first commit that writes to it, so a write of periods extends a summary as long as the
    time axis.
    """
    import zarr

    target = zarr.open_group(store, path=group or "", mode="r", use_consolidated=False)
    existing = target.get(SUMMARY)
    if variable not in target or (isinstance(existing, zarr.Array) and existing.attrs.get("variable") == variable):
        return
    logger.info("Summarising every stored period of '%s' once, for its statistics", variable)
    rows = summarise_stored(store, group=group, time_dim=time_dim, variable=variable)
    record_summaries(store, group=group, time_dim=time_dim, variable=variable, rows=rows)


def measure_statistics(
    store_path: str | Path, variable: str, *, branch: str = WRITE_BRANCH
) -> ArtifactStatistics | None:
    """The statistics of *variable* at *branch* of the Icechunk store at *store_path*, or None.

    The write branch by default: a writer measures what it just committed, before publishing it.
    Merged from the store's summary rows, so only they are read.

    None when the store has no summary of the variable, or no finite value. **Never raises**:
    statistics feed the display, and an ingest that otherwise succeeded must not fail over them,
    so a failure is logged with its traceback and recorded as None.
    """
    try:
        from open_geo_service.data_accessor.services.accessor import open_icechunk_dataset

        with closing(open_icechunk_dataset(store_path, branch=branch, with_bookkeeping=True)) as ds:
            summary = ds.variables.get(SUMMARY)
            if summary is None or summary.attrs.get("variable") != variable:
                logger.warning("No summary of '%s' in %s to measure statistics from", variable, store_path)
                return None
            return merge_summaries(summary.values)
    except Exception:
        logger.exception("Could not measure statistics of '%s' in %s", variable, store_path)
        return None
