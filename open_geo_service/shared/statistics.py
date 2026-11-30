"""Measure the statistics of a stored raster (CLIM-1439).

Measured once, when an ingest, sync or openEO publish has finished writing, and recorded on the
artifact as `statistics`, like `size_bytes`. Never measured on a request.

Measured from at most `SAMPLE_PERIODS` periods spread over the whole record, so a sync reads
the same amount however long the store has grown: over every period, a one-day sync of ten
years of daily data read the whole store (CLIM-2086). One period is drawn from each of
`SAMPLE_PERIODS` equal stretches of the record, not at an even stride, which can fall on the
same month every time: 32 evenly spaced months of 1981 to 2012 are all Januaries, and a wet
season left out collapses a `[0, p98]` range. The statistics describe the sample,
so the minimum and maximum can miss an extreme in a period left out; the percentiles that set
the display range move little. Sampled afresh on every run rather than combined with the
previous run's figures, because a sync can replace periods (CHIRPS preliminary by final) as well
as append them. Measured on the full-resolution data, a pyramid's level 0: coarser levels are
averaged and understate the extremes.

Percentiles come from `dask.array.percentile`, in the same single pass as the exact minimum,
maximum and mean. It summarises each chunk by its own percentiles and merges the summaries, so it
is approximate, more so the more chunks differ (urban against rural tiles, wet against dry
seasons). Asked for the seven percentiles alone it put WorldPop's p98 at 62 people against an
exact 36.5; asked for 1001 evenly spaced percentiles and interpolated, it was within 0.15% of the
range on the stores measured, well under one step of a 256-colour map.
"""

from __future__ import annotations

import logging
from contextlib import closing
from pathlib import Path
from typing import Any

import numpy as np

from open_geo_service.ingestions.schemas import ArtifactStatistics
from open_geo_service.shared.branches import WRITE_BRANCH

logger = logging.getLogger(__name__)

_PERCENTILE_STATS = {name: float(name[1:]) for name in ArtifactStatistics.model_fields if name[0] == "p"}
_PERCENTILE_SAMPLE_AT = np.linspace(0.0, 100.0, 1001)

SAMPLE_PERIODS = 32
"""The most periods a measurement reads."""


def measure_statistics(
    store_path: str | Path, variable: str, *, branch: str = WRITE_BRANCH
) -> ArtifactStatistics | None:
    """The statistics of *variable* at *branch* of the Icechunk store at *store_path*, or None.

    The write branch by default: a writer measures what it just committed, before publishing it.
    A store with more than `SAMPLE_PERIODS` periods is measured from a sample of them.

    Missing and infinite cells are skipped; the store's fill value is already decoded to NaN on open. None
    when the variable is absent or has no finite value. **Never raises**: statistics feed the
    display, and an ingest that otherwise succeeded must not fail over them, so a failure is
    logged with its traceback and recorded as None.
    """
    try:
        from open_geo_service.data_accessor.services.accessor import open_icechunk_dataset

        # One period per dask chunk, so the periods left out of the sample are never read.
        with closing(open_icechunk_dataset(store_path, branch=branch, merge_time=False)) as ds:
            if variable not in ds.data_vars:
                logger.warning("No variable '%s' in %s to measure statistics from", variable, store_path)
                return None
            return statistics_of(_sample(ds[variable]).data)
    except Exception:
        logger.exception("Could not measure statistics of '%s' in %s", variable, store_path)
        return None


def _sample(values: Any) -> Any:
    """*values* at the `sampled_periods` of its time dimension.

    The time dimension need not lead: an openEO publication stores a multi-band or merged
    result as ``(bands, t, y, x)`` or ``(__cubes__, t, y, x)``. Without one, as for a
    climatology's ``dayofyear``, the leading dimension; a grid with neither is returned whole.
    """
    from open_geo_service.data_manager.services.utils import get_time_dim

    if values.ndim <= 2:
        return values
    try:
        dim = get_time_dim(values)
    except ValueError:
        dim = values.dims[0]
    if dim not in values.dims:  # a scalar time coordinate
        dim = values.dims[0]
    return values.isel({dim: sampled_periods(values.sizes[dim])})


def sampled_periods(count: int) -> list[int]:
    """The indexes of the periods measured out of *count*.

    All of them, or one drawn from each of `SAMPLE_PERIODS` equal stretches. Drawn from a
    generator seeded by *count*, so a store of the same length is measured from the same periods.
    """
    if count <= SAMPLE_PERIODS:
        return list(range(count))
    edges = np.linspace(0, count, SAMPLE_PERIODS + 1).astype(int)
    draw = np.random.default_rng(count)
    return [int(draw.integers(low, high)) for low, high in zip(edges[:-1], edges[1:], strict=True)]


def statistics_of(values: Any) -> ArtifactStatistics | None:
    """The statistics of a dask or numpy array's finite values, or None if it has none."""
    import dask.array as da
    from dask.base import compute

    array = da.asarray(values)
    # As missing, so an infinity (a division by zero in a user's process) neither becomes the
    # minimum or maximum nor makes the statistics unserialisable as JSON.
    array = da.where(da.isfinite(array), array, np.nan)
    flat = array.ravel()
    try:
        sampled, low, high, mean = compute(
            da.percentile(flat[~da.isnan(flat)], _PERCENTILE_SAMPLE_AT),
            da.nanmin(array),
            da.nanmax(array),
            da.nanmean(array),
        )
    except ValueError:
        # Every value is missing, so `da.percentile` has no chunk summary to merge.
        return None
    return ArtifactStatistics(
        min=float(low),
        max=float(high),
        mean=float(mean),
        **{name: float(np.interp(q, _PERCENTILE_SAMPLE_AT, sampled)) for name, q in _PERCENTILE_STATS.items()},
    )
