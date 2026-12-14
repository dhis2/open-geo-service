"""Ensures openEO's `sum` follows the spec: a sum over only no-data values is no-data (CLIM-2053).

openeo-processes-dask sums with `np.nansum`, which gives 0 there, so Open Geo Service overrides
`sum` (`openeo/reducers.py`). These tests run a graph through the process registry rather than
the override alone, so they keep holding once the override is removed for an upstream fix.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
import xarray as xr
from openeo_pg_parser_networkx.process_registry import Process

from open_geo_service.openeo import execution
from open_geo_service.openeo import workflows as workflow_store

_SUM = {
    "process_graph": {"r": {"process_id": "sum", "arguments": {"data": {"from_parameter": "data"}}, "result": True}}
}


def _cube() -> xr.DataArray:
    """Four days over three cells: no data on any day, rain on two days, and dry every day."""
    values = np.array([[np.nan, np.nan, 0.0], [np.nan, 1.0, 0.0], [np.nan, np.nan, 0.0], [np.nan, 2.0, 0.0]])
    return xr.DataArray(
        values.reshape(4, 1, 3),
        dims=("t", "y", "x"),
        coords={"t": np.arange("2025-01-01", "2025-01-05", dtype="datetime64[D]").astype("datetime64[ns]")},
        name="tp",
    )


@pytest.mark.parametrize(
    "summing",
    [
        {"process_id": "aggregate_temporal_period", "arguments": {"period": "month", "reducer": _SUM}},
        {"process_id": "reduce_dimension", "arguments": {"dimension": "t", "reducer": _SUM}},
    ],
    ids=["aggregate_temporal_period", "reduce_dimension"],
)
def test_a_sum_over_only_no_data_is_no_data_and_a_real_zero_stays_zero(
    monkeypatch: pytest.MonkeyPatch, summing: dict[str, Any]
) -> None:
    def load_collection(**_: Any) -> xr.DataArray:
        return _cube()

    base = execution._build_process_registry()
    mocked = execution._RegistryOverlay(base, {"load_collection": Process(spec={}, implementation=load_collection)})
    monkeypatch.setattr(execution, "_build_process_registry", lambda: mocked)
    monkeypatch.setattr(workflow_store, "_load_records", lambda: [])
    summing["arguments"]["data"] = {"from_node": "load"}
    graph = {
        "process_graph": {
            "load": {"process_id": "load_collection", "arguments": {"id": "rain_daily"}},
            "sum": {**summing, "result": True},
        }
    }

    result = execution.run_process_graph(graph)

    assert np.asarray(result).ravel().tolist() == pytest.approx([np.nan, 3.0, 0.0], nan_ok=True)
