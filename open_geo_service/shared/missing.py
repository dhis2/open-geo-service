"""Whether a period holds any values: the one check behind "empty periods at the end are not stored".

An ingest holds back the empty periods at the end of its run, and a workflow result saved as a
dataset is stored without them (docs/reference/architecture.md, "Empty periods at the end of a
run are not stored"). Both decide emptiness here.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import xarray as xr


def nodata_of(da: xr.DataArray) -> Any:
    """The variable's no-data sentinel, from its encoding or, failing that, its attributes."""
    return da.encoding.get("_FillValue", da.attrs.get("_FillValue"))


def all_values_missing(da: xr.DataArray) -> bool:
    """Whether every cell is NaN or the no-data sentinel, which an integer raster keeps unmasked."""
    missing = da.isnull()
    nodata = nodata_of(da)
    if nodata is not None and not np.isnan(float(nodata)):
        missing |= da == nodata
    return bool(missing.all())


def empty_tail_length(ds: xr.Dataset, time_dim: str) -> int:
    """How many periods at the end of ``ds`` hold no values in any variable on ``time_dim``.

    Checked from the last period back, and stops at the first period with values, so a lazy result
    computes only its last periods here.
    """
    timed = [da for da in ds.data_vars.values() if time_dim in da.dims]
    count = 0
    for index in range(ds.sizes[time_dim] - 1, -1, -1):
        if not all(all_values_missing(da.isel({time_dim: index})) for da in timed):
            break
        count += 1
    return count
