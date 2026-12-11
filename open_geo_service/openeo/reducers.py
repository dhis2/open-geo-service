"""Corrections to openeo-processes-dask's reducers, until they are made upstream."""

from __future__ import annotations

import functools
from typing import Any

import numpy as np


def no_data_sum(upstream: Any) -> Any:
    """Wrap openeo-processes-dask's `sum` so a sum over only no-data values is no-data.

    The openEO `sum` process says "An array with solely no-data values returns the no-data value
    (or `null`)", but upstream adds with `np.nansum`, which gives 0 there. A real 0 stays 0: the
    result is no-data only where no value was valid. Remove this once upstream follows the spec.
    """

    @functools.wraps(upstream)
    def _sum(data: Any, ignore_nodata: bool = True, axis: Any = None, keepdims: bool = False) -> Any:
        result = upstream(data, ignore_nodata=ignore_nodata, axis=axis, keepdims=keepdims)
        # Without ignore_nodata, any no-data value already makes the sum no-data.
        if not ignore_nodata or len(data) == 0:
            return result
        no_data = np.isnan(data).all(axis=axis, keepdims=keepdims)
        masked = np.where(no_data, np.nan, result)
        # A sum over every axis is a scalar, as upstream returns it.
        return masked[()] if np.ndim(masked) == 0 else masked

    return _sum
