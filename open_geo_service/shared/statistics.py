"""The statistics of a stored raster, merged from a summary of each period (CLIM-1439, CLIM-2087).

Every period is summarised when it is written, in the same commit, in the store's `STATISTICS`
group: the count and sum of its finite values and its percentiles at `_LEVELS`, one array per
statistic along the time axis. The statistics recorded on the artifact are merged from these
summaries, so a sync reads them and none of the data however long the record has grown, and they
describe every period: the minimum and maximum exactly, the mean to the float32 precision of each
period's sum, the percentiles as the distribution the summaries describe. A replaced period
replaces its summary, and a rollback takes the summaries back with the data. See "statistics"
in docs/reference/zarr-and-geozarr.md.

Summarised on the full-resolution data, a pyramid's level 0, where the coarser levels are averaged
and understate the extremes; the coarser levels have none.

In memory a store's summaries are rows, one per period, in `SUMMARY_COLUMNS`.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import numpy as np

from open_geo_service.ingestions.schemas import ArtifactStatistics
from open_geo_service.shared.branches import WRITE_BRANCH

logger = logging.getLogger(__name__)

STATISTICS = "statistics"
"""The group, inside the group holding the full-resolution data, with each period's statistics.

One array per statistic of one dimension, the time axis, and a copy of the time coordinate, so
the group opens on its own as a table of the periods. A subgroup, so readers of the data never
see it, and arrays of one dimension, as GDAL lists any array of two or more dimensions in a
subgroup too as a subdataset, instead of opening the raster.
"""

# Dense at both ends, where a display range is drawn (p2 to p98, say), and sparse between. On daily
# rainfall, where the dry days and a long wet tail meet, merged percentiles from these are as close
# to the exact ones as from every whole percentile, at an eighth of the size (CLIM-2087).
_LEVELS = np.array(
    [0, 1, 2, 3, 4, 5, 10, 20, 25, 30, 40, 50, 60, 70, 75, 80, 90, 95, 96, 97, 98, 99, 100], dtype="float64"
)
SUMMARY_COLUMNS = ("count", "sum", *(f"p{int(level)}" for level in _LEVELS))
SUMMARY_DTYPE = "float32"
"""Precise enough for a statistic of the data, which is float32 in most stores."""

_DESCRIPTION = (
    "Statistics of each period of '{variable}': the count and sum of its finite values and its "
    "percentiles (p0 the minimum, p100 the maximum). Missing for a period not yet summarised."
)

_SUMMARISE_BATCH_BYTES = 64 * 2**20
"""The most data `summarise_stored` loads at once, so periods of a small grid are summarised from
memory in batches rather than one dask computation each, which took a minute and a half over
thirty years of daily periods at 9 km."""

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
    try:
        # In one pass, so the data is read once.
        count, total, dense, low, high = compute(
            finite.sum(),
            da.where(finite, flat, 0.0).sum(),
            da.percentile(flat[finite], _DASK_PERCENTILES),
            da.where(finite, flat, np.inf).min(),
            da.where(finite, flat, -np.inf).max(),
        )
    except ValueError:
        # Every value is missing, so `da.percentile` has no chunk summary to merge.
        return _empty_row()
    percentiles = np.interp(_LEVELS, _DASK_PERCENTILES, dense)
    # Merged from each chunk's own, dask's 0th and 100th percentiles are not the extremes.
    percentiles[0], percentiles[-1] = low, high
    return np.array([count, total, *percentiles])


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

    The minimum and maximum are exact, the mean to the float32 precision of each period's sum.
    A percentile is where the periods' distributions, weighted by their counts, reach it; each
    period's distribution is taken as linear between its stored percentiles, so a merged
    percentile can differ from one over every value by part of one percentile step of a single
    period.
    """
    rows = np.asarray(rows, dtype="float64")
    rows = rows[rows[:, 0] > 0]
    if rows.size == 0:
        return None
    counts, quantiles = rows[:, 0], rows[:, 2:]
    low, high = float(quantiles[:, 0].min()), float(quantiles[:, -1].max())
    # Each step between two neighbouring percentiles of a period holds its share of the period's count.
    starts, ends = quantiles[:, :-1].ravel(), quantiles[:, 1:].ravel()
    mass = (counts[:, None] * np.diff(_LEVELS)[None, :] / 100.0).ravel()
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
    """Write *rows*, by period index, into the `STATISTICS` of a data group of an open store, uncommitted.

    Rewrites the group whole, at the length of the group's time axis, which a write of periods has
    just extended, and with a copy of that axis. Rows not given keep what the group held for
    them when it summarised *variable* in this release's statistics, else stay missing (NaN)
    until `fill_missing_summaries` fills them. A store without time axis, or with a time
    coordinate without length, as a result reduced to one step keeps, has one row. Raises
    ValueError, as `summaries_of` does, rather than replace a variable named `STATISTICS`.
    """
    import zarr

    target = zarr.open_group(store, path=group or "", mode="r+", use_consolidated=False)
    table = np.full((_periods(target, time_dim), len(SUMMARY_COLUMNS)), np.nan, dtype=SUMMARY_DTYPE)
    existing = summaries_of(target, variable)
    if existing is not None:
        kept = _read_rows(existing)[: len(table)]
        table[: len(kept)] = kept
    for index, row in rows.items():
        table[index] = row
    _write_rows(target, table, time_dim=time_dim, variable=variable)


def _write_rows(target: Any, table: np.ndarray, *, time_dim: str | None, variable: str) -> None:
    """Replace *target*'s `STATISTICS` with *table*, each statistic in one chunk for the whole series.

    One chunk, so a measurement reads one object per statistic, and a sync, which rewrites every
    statistic anyway, has no chunk boundaries to follow.
    """
    import zarr

    if STATISTICS in target:
        del target[STATISTICS]
    statistics = target.create_group(
        STATISTICS, attributes={"variable": variable, "description": _DESCRIPTION.format(variable=variable)}
    )
    dim = time_dim or "t"
    chunks = (max(len(table), 1),)
    axis = target.get(time_dim) if time_dim is not None else None
    if isinstance(axis, zarr.Array) and axis.ndim == 1 and axis.shape[0] == len(table):
        statistics.create_array(
            dim,
            data=axis[...],
            chunks=chunks,
            fill_value=axis.fill_value,
            attributes=dict(axis.attrs),
            dimension_names=(dim,),
        )
    for column, values in zip(SUMMARY_COLUMNS, table.T, strict=True):
        statistics.create_array(column, data=values, chunks=chunks, fill_value=np.nan, dimension_names=(dim,))


def _read_rows(statistics: Any) -> np.ndarray:
    """The rows a `STATISTICS` group holds, as float64."""
    return np.stack([np.asarray(statistics[column][...], dtype="float64") for column in SUMMARY_COLUMNS], axis=1)


def summaries_of(group: Any, variable: str) -> Any:
    """The `STATISTICS` group of an open zarr group holding summaries of *variable*, or None.

    None too when they summarise another variable or other statistics, as a store summarised by
    an earlier release has them, so they are summarised again. Raises ValueError when
    `STATISTICS` is not period summaries at all: a variable stored under that name by a write
    that did not refuse it, which writing summaries would replace.
    """
    import zarr

    existing = group.get(STATISTICS)
    if existing is None:
        return None
    if not isinstance(existing, zarr.Group) or "variable" not in existing.attrs:
        raise ValueError(
            f"The store holds a '{STATISTICS}' that is not period summaries, so it cannot be summarised: "
            "the name is kept for the period statistics. Rename that variable and ingest it again."
        )
    summarises = existing.attrs.get("variable") == variable and set(SUMMARY_COLUMNS) <= set(existing.array_keys())
    return existing if summarises else None


def _periods(group: Any, time_dim: str | None) -> int:
    """How many periods, so summary rows, a data group holds: one without a time axis of its own."""
    import zarr

    axis = group.get(time_dim) if time_dim is not None else None
    return int(axis.shape[0]) if isinstance(axis, zarr.Array) and axis.ndim == 1 else 1


def summarise_stored(
    store: Any, *, group: str | None, time_dim: str | None, variable: str, indices: Iterable[int] | None = None
) -> dict[int, np.ndarray]:
    """Rows for the periods at *indices* (by default every one) of *variable* as stored in an open store.

    Read in its stored chunks: as many periods at a time as fit in `_SUMMARISE_BATCH_BYTES`, or
    one period at a time, lazily, when one alone is larger.
    """
    import math

    import xarray as xr

    with xr.open_zarr(store, group=group, zarr_format=3, chunks={}, decode_timedelta=False) as ds:
        values = ds[variable]
        if time_dim is None or time_dim not in values.dims:
            return {0: summarise(values.data)}
        wanted = list(range(values.sizes[time_dim])) if indices is None else sorted(set(indices))
        period_bytes = values.dtype.itemsize * math.prod(n for dim, n in values.sizes.items() if dim != time_dim)
        batch = _SUMMARISE_BATCH_BYTES // max(period_bytes, 1)
        if batch <= 1:
            return {index: summarise(values.isel({time_dim: index}).data) for index in wanted}
        rows: dict[int, np.ndarray] = {}
        for start in range(0, len(wanted), batch):
            part = wanted[start : start + batch]
            loaded = values.isel({time_dim: part}).transpose(time_dim, ...).values
            rows.update({index: summarise(period) for index, period in zip(part, loaded, strict=True)})
        return rows


def fill_missing_summaries(store: Any, *, group: str | None, time_dim: str | None, variable: str) -> int:
    """Summarise the stored periods of *variable* that have no row yet, uncommitted; return how many.

    Every period after a full write, and in a store written before periods were summarised, the
    periods it held before (`ingestions.services.summarise_unsummarised_stores`).
    """
    import zarr

    target = zarr.open_group(store, path=group or "", mode="r", use_consolidated=False)
    if variable not in target:
        return 0
    existing = summaries_of(target, variable)
    missing: list[int] | None = None  # every period
    if existing is not None:
        counts = np.asarray(existing["count"][...])
        missing = [
            index for index in range(_periods(target, time_dim)) if index >= counts.size or np.isnan(counts[index])
        ]
        if not missing:
            return 0
    rows = summarise_stored(store, group=group, time_dim=time_dim, variable=variable, indices=missing)
    record_summaries(store, group=group, time_dim=time_dim, variable=variable, rows=rows)
    return len(rows)


def stored_time_dim(store: Any, *, group: str | None, variable: str) -> str | None:
    """The time dimension of *variable* as stored, or None.

    ``t`` or a source's name for it, else the leading dimension of a three-dimensional variable
    (a climatology's ``dayofyear``).
    """
    import zarr

    from open_geo_service.shared.raster_contract import TIME_ALIASES

    array = zarr.open_group(store, path=group or "", mode="r", use_consolidated=False).get(variable)
    if not isinstance(array, zarr.Array):
        return None
    dims = tuple(str(name) for name in (array.metadata.dimension_names or ()))  # type: ignore[union-attr]
    named = [name for name in dims if name in ("t", *TIME_ALIASES)]
    if named:
        return named[0]
    return dims[0] if len(dims) == 3 else None


def summarised_variable(ds: Any, *, x_dim: str, y_dim: str) -> str | None:
    """The variable a full write summarises when its caller names none: the only data variable on the grid."""
    gridded = [str(name) for name, var in ds.data_vars.items() if {x_dim, y_dim} <= set(map(str, var.dims))]
    return gridded[0] if len(gridded) == 1 else None


def summarise_full_write(store: Any, *, group: str | None, variable: str, rows: np.ndarray | None) -> None:
    """Give a store just written in full the summaries of *variable*, uncommitted.

    Along the time axis `stored_time_dim` finds, as the startup pass does, so both count the same
    periods: a climatology's ``dayofyear`` too, which a full write is not told about. *rows*, when
    the caller has one for each period of the written data, as a pyramid rebuild of a store has
    from it (`summary_rows`); otherwise summarised from the written data.
    """
    import zarr

    time_dim = stored_time_dim(store, group=group, variable=variable)
    if rows is not None:
        target = zarr.open_group(store, path=group or "", mode="r", use_consolidated=False)
        if len(rows) == _periods(target, time_dim):
            record_summaries(store, group=group, time_dim=time_dim, variable=variable, rows=dict(enumerate(rows)))
    fill_missing_summaries(store, group=group, time_dim=time_dim, variable=variable)


def refuse_reserved_names(ds: Any) -> None:
    """Raise ValueError when a variable of *ds* takes the name of the statistics group.

    Written beside the data, it would take the group's place.
    """
    if STATISTICS in ds.variables:
        raise ValueError(f"A variable cannot be named '{STATISTICS}': the name is kept for the period statistics")


def summary_rows(store_path: str | Path, variable: str, *, branch: str) -> np.ndarray | None:
    """The summary rows of *variable* at *branch*, or None when a period has none (or the store no summaries).

    Read from the group holding the full-resolution data, the root or a pyramid's level 0.
    """
    import zarr

    from open_geo_service import storage

    root = zarr.open_group(storage.open_repository(store_path).readonly_session(branch).store, mode="r")
    level0 = root.get("0")
    statistics = summaries_of(level0 if isinstance(level0, zarr.Group) else root, variable)
    if statistics is None:
        return None
    rows = _read_rows(statistics)
    return None if bool(np.isnan(rows[:, 0]).any()) else rows


def measure_statistics(
    store_path: str | Path,
    variable: str,
    *,
    branch: str = WRITE_BRANCH,
    unsummarised: ArtifactStatistics | None = None,
) -> ArtifactStatistics | None:
    """The statistics of *variable* at *branch* of the Icechunk store at *store_path*.

    The write branch by default: a writer measures what it just committed, before publishing it.
    Merged from the store's summary rows, so only they are read. None when no value is finite.

    *unsummarised* when a period has no row: a store written before periods were summarised, until
    the startup pass gives it its rows, or a version from before then that a rollback published.
    Callers pass the statistics already recorded, so the display range is kept meanwhile.

    **Never raises**: statistics feed the display, and an ingest that otherwise succeeded must not
    fail over them, so a failure is logged with its traceback and gives *unsummarised*.
    """
    try:
        rows = summary_rows(store_path, variable, branch=branch)
        if rows is None:
            logger.info("Not every period of '%s' in %s is summarised yet", variable, store_path)
            return unsummarised
        return merge_summaries(rows)
    except Exception:
        logger.exception("Could not measure statistics of '%s' in %s", variable, store_path)
        return unsummarised
