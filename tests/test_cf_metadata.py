"""Tests for CF-metadata stamping and units validation (issue #280)."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pytest
import xarray as xr

from open_geo_service.data_registry.services import datasets as registry_datasets
from open_geo_service.shared.cf import apply_cf_metadata, cf_attrs_from_template, validate_units


def test_cf_attrs_from_template_extracts_cf_fields() -> None:
    template = {
        "units": "mm",
        "standard_name": "lwe_thickness_of_precipitation_amount",
        "cell_methods": "time: sum",
        "name": "x",
    }
    assert cf_attrs_from_template(template) == {
        "units": "mm",
        "standard_name": "lwe_thickness_of_precipitation_amount",
        "cell_methods": "time: sum",
        "long_name": "x",
    }
    assert cf_attrs_from_template(None) == {}
    assert cf_attrs_from_template({"units": ""}) == {"units": ""}  # dimensionless kept


def test_the_template_names_and_describes_the_variable() -> None:
    template = {"name": "Heat-stress days", "description": "Days above\n  30 degrees C.\n"}
    assert cf_attrs_from_template(template) == {
        "long_name": "Heat-stress days",
        "description": "Days above 30 degrees C.",
    }


def test_a_null_standard_name_removes_one_left_on_the_variable() -> None:
    attrs = cf_attrs_from_template({"standard_name": None})
    da = xr.DataArray([1.0], dims=["t"], attrs={"standard_name": "air_temperature", "units": "d"})

    apply_cf_metadata(da, attrs)
    assert da.attrs["standard_name"] == "air_temperature"  # only an overwrite removes it

    apply_cf_metadata(da, attrs, overwrite=True)
    assert "standard_name" not in da.attrs
    assert da.attrs["units"] == "d"


def test_apply_cf_metadata_sets_and_preserves() -> None:
    da = xr.DataArray(np.zeros((2, 2), dtype="float32"), dims=("y", "x"))
    apply_cf_metadata(da, {"units": "mm", "standard_name": "lwe_thickness_of_precipitation_amount"})
    assert da.attrs["units"] == "mm"
    assert da.attrs["standard_name"] == "lwe_thickness_of_precipitation_amount"

    # existing attrs win unless overwrite=True
    da2 = xr.DataArray(np.zeros(2), dims=("x",), attrs={"units": "kg m-2 s-1"})
    apply_cf_metadata(da2, {"units": "mm"})
    assert da2.attrs["units"] == "kg m-2 s-1"
    apply_cf_metadata(da2, {"units": "mm"}, overwrite=True)
    assert da2.attrs["units"] == "mm"


def test_apply_cf_metadata_targets_dataset_variable() -> None:
    ds = xr.Dataset({"precip": (("y", "x"), np.zeros((1, 1), dtype="float32"))}, coords={"y": [0.0], "x": [0.0]})
    apply_cf_metadata(ds, {"units": "mm"}, variable="precip")
    assert ds["precip"].attrs["units"] == "mm"


@pytest.mark.parametrize("units", ["mm", "mm/d", "degC", "kg m-2 s-1", ""])
def test_validate_units_accepts_valid(units: str) -> None:
    assert validate_units(units) is None


@pytest.mark.parametrize("units", ["people", "not-a-unit"])
def test_validate_units_rejects_invalid(units: str) -> None:
    msg = validate_units(units)
    assert msg is not None and "not a recognised" in msg


# An attribute value, and whether `to_netcdf` accepts it.
_NETCDF_ATTR_CASES = [
    pytest.param(value, writeable, id=label)
    for label, value, writeable in [
        ("str", "mm/d", True),
        ("bytes", b"raw", True),
        ("int", 3, True),
        ("float", 1.5, True),
        ("numpy scalar", np.float32(0.5), True),
        ("array", np.array([1.0, 2.0], dtype="float32"), True),
        ("text array", np.array(["a", "b"]), True),
        ("list", [0, 100], True),
        ("tuple", (1, 2), True),
        ("list of str", ["a", "b"], True),
        ("mapping", {"min": -180.0}, False),
        ("list of mappings", [{"a": 1}], False),
        ("none", None, False),
        ("bool", True, False),
        ("numpy bool", np.bool_(True), False),
        ("bool array", np.array([True]), False),
        ("complex", 1 + 2j, False),
        ("complex array", np.array([1j]), False),
        ("object array", np.array([{"a": 1}], dtype=object), False),
        ("date", np.datetime64("2026-01-01"), False),
        ("date array", np.array(["2026-01-01"], dtype="datetime64[ns]"), False),
        ("half-precision float", np.float16(1), False),
        ("integer over 64 bits", 2**70, False),
        ("nested list", [[1, 2], [3, 4]], False),
        ("ragged list", [[1, 2], [3]], False),
        ("list of bytes", [b"a"], False),
        ("set", {1, 2}, False),
    ]
]


class TestDropUnserializableAttrs:
    """One guard at the write boundary, rather than a copy inside each plugin that noticed.

    The failure it prevents: Zarr attributes are JSON, so a nested mapping from a source's own
    catalogue writes into the store happily — and then every NetCDF export of that store raises
    ``TypeError: Invalid value for attr``, which surfaces as a 500 from openEO rather than as
    anything wrong with the ingest.
    """

    def _cube(self):  # type: ignore[no-untyped-def]
        import numpy as np
        import xarray as xr

        return xr.Dataset(
            {"v": (("t", "y", "x"), np.zeros((1, 2, 2), dtype="float32"))},
            coords={"t": np.array(["2026-01-01"], dtype="datetime64[ns]"), "y": [1.0, 0.0], "x": [0.0, 1.0]},
        )

    def test_a_nested_mapping_is_dropped_from_a_coordinate(self) -> None:
        """dynamical.org's GEFS store publishes `statistics_approximate` exactly like this."""
        from open_geo_service.shared.cf import drop_unserializable_attrs

        ds = self._cube()
        ds["x"].attrs["statistics_approximate"] = {"min": -180.0, "max": 179.75}
        ds["x"].attrs["units"] = "degrees_east"

        drop_unserializable_attrs(ds)

        assert "statistics_approximate" not in ds["x"].attrs
        assert ds["x"].attrs["units"] == "degrees_east"

    @pytest.mark.parametrize(("value", "writeable"), _NETCDF_ATTR_CASES)
    def test_exactly_what_netcdf_can_write_is_kept(self, tmp_path: Path, value: object, writeable: bool) -> None:
        """Checked against the real writer too, so the table cannot drift from what it accepts."""
        from open_geo_service.shared.cf import drop_unserializable_attrs

        ds = self._cube()
        ds["v"].attrs["probe"] = value
        if writeable:
            ds.to_netcdf(tmp_path / "raw.nc")
        else:
            with pytest.raises((TypeError, ValueError)):
                ds.to_netcdf(tmp_path / "raw.nc")

        drop_unserializable_attrs(ds)

        assert ("probe" in ds["v"].attrs) == writeable
        ds.to_netcdf(tmp_path / "cleaned.nc")

    def test_dataset_level_attributes_are_cleaned_too(self) -> None:
        from open_geo_service.shared.cf import drop_unserializable_attrs

        ds = self._cube()
        ds.attrs.update({"provenance": {"nested": True}, "title": "kept"})

        drop_unserializable_attrs(ds)

        assert set(ds.attrs) == {"title"}


def test_netcdf_export_survives_a_store_carrying_geozarr_metadata(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """An OGS store's own root attributes are not NetCDF-writeable, by design.

    ``write_geozarr_attrs`` declares the GeoZarr convention as ``zarr_conventions``, a list of
    mappings. That is correct Zarr metadata with no NetCDF equivalent, so the store keeps it and
    the export drops it — which is why the guard runs on the export path as well as at ingest.
    """
    import numpy as np
    import xarray as xr

    from open_geo_service.openeo.jobs import _write_xarray

    ds = xr.Dataset(
        {"v": (("t", "y", "x"), np.zeros((1, 2, 2), dtype="float32"))},
        coords={"t": np.array(["2026-01-01"], dtype="datetime64[ns]"), "y": [1.0, 0.0], "x": [0.0, 1.0]},
    )
    ds.attrs["zarr_conventions"] = [{"uuid": "689b58e2", "schema_url": "https://example.invalid/geozarr"}]
    ds.attrs["spatial:transform"] = [1.0, 0.0, 33.0, 0.0, -1.0, -9.0]

    path = _write_xarray(ds, tmp_path, "NETCDF")

    assert path is not None
    assert "zarr_conventions" in ds.attrs  # the caller's dataset is left as it was
    written = xr.open_dataset(path)
    try:
        assert "zarr_conventions" not in written.attrs
        # A flat list of numbers is writeable, so it is kept rather than blanket-stripped.
        assert list(written.attrs["spatial:transform"]) == [1.0, 0.0, 33.0, 0.0, -1.0, -9.0]
    finally:
        written.close()


# The methods CF defines for cell_methods (CF 1.11, Appendix E).
CF_CELL_METHODS = {
    "point",
    "sum",
    "maximum",
    "maximum_absolute_value",
    "median",
    "mid_range",
    "minimum",
    "minimum_absolute_value",
    "mean",
    "mean_absolute_value",
    "mean_of_upper_decile",
    "mode",
    "range",
    "root_mean_square",
    "standard_deviation",
    "sum_of_squares",
    "variance",
}


def test_builtin_templates_use_cf_method_names_in_cell_methods() -> None:
    """`time: max` is not CF; a CF-aware reader does not recognise it (CLIM-1484)."""
    invalid = {}
    for template in registry_datasets._load_builtin_datasets():  # pyright: ignore[reportPrivateUsage]
        cell_methods = template.get("cell_methods")
        if not cell_methods:
            continue
        # Each "name: method" pair; parenthesised interval and comment text is not a method.
        methods = re.findall(r":\s*([a-z_]+)", re.sub(r"\([^)]*\)", "", cell_methods))
        if not methods or not set(methods) <= CF_CELL_METHODS:
            invalid[template["id"]] = cell_methods
    assert not invalid
