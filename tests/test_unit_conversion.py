import logging
from collections.abc import Callable

import numpy as np
import pytest
import xarray as xr

from open_geo_service.transforms.unit_conversion import amount_as_rate, convert_variable_units, is_accumulated


@pytest.mark.parametrize(("step_type", "expected"), [("accum", True), ("instant", False)])
def test_is_accumulated_reads_the_grib_step_type(step_type: str, expected: bool) -> None:
    da = xr.DataArray(1.0, name="v", attrs={"GRIB_stepType": step_type})

    assert is_accumulated(da) is expected


def test_a_missing_step_type_is_instantaneous_with_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        assert is_accumulated(xr.DataArray(1.0, name="v")) is False

    assert [r.getMessage() for r in caplog.records] == ["v declares no GRIB_stepType; treating it as instantaneous"]


@pytest.mark.parametrize(
    ("units", "expected"),
    [
        ("mm", "mm d-1"),
        ("J m**-2", "J m**-2 d-1"),  # an amount, though a joule carries time in its base dimensions
        ("kg m-2", "kg m-2 d-1"),
        ("kg m-2 s-1", "kg m-2 s-1"),  # already a rate
        ("mm/d", "mm/d"),
        ("W m-2", "W m-2"),  # a watt is J/s, so already a rate
        ("m of water equivalent", "m of water equivalent"),  # not parseable, so left as declared
    ],
)
def test_amount_as_rate_labels_only_amounts(units: str, expected: str) -> None:
    ds = xr.Dataset({"v": ((), 1.0, {"units": units})})

    out = amount_as_rate(ds, "v", "d")

    assert out["v"].attrs["units"] == expected
    assert float(out["v"]) == 1.0


def test_amount_as_rate_leaves_a_variable_without_units() -> None:
    ds = xr.Dataset({"v": ((), 1.0)})

    assert "units" not in amount_as_rate(ds, "v", "d")["v"].attrs


@pytest.mark.parametrize(
    ("source", "target", "old_factor"),
    [
        ("K", "degC", lambda v: v - 273.15),
        ("m", "mm", lambda v: v * 1000.0),
    ],
)
def test_convert_variable_units_matches_the_factors_it_replaced(
    source: str, target: str, old_factor: Callable[[np.ndarray], np.ndarray]
) -> None:
    values = np.array([0.0, 0.0123, 273.15, 310.5], dtype="float32")
    ds = xr.Dataset({"v": ("x", values, {"units": source, "GRIB_stepType": "instant"})})

    out = convert_variable_units(ds, "v", target)["v"]

    np.testing.assert_array_equal(out.values, old_factor(values))
    assert out.dtype == np.float32
    assert out.attrs["units"] == target
    assert out.attrs["GRIB_stepType"] == "instant"


def test_convert_variable_units_refuses_a_variable_without_units() -> None:
    with pytest.raises(ValueError, match="declares no units"):
        convert_variable_units(xr.Dataset({"v": ((), 1.0)}), "v", "degC")
