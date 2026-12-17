"""Unit conversion in a process graph (CLIM-2308).

A dataset template's units are what a published result must carry: `save_result` refuses
another unit rather than relabel the values. xclim indicators return their own units (`tg_mean`
gives kelvin), so a workflow converts its result here before saving it.
"""

from __future__ import annotations

import xarray as xr
from xclim.core.units import convert_units_to, ensure_delta

from open_geo_service.process import process


@process(
    summary="Convert units",
    parameters={
        "data": {"description": "Data cube with a `units` attribute, such as the output of an xclim indicator."},
        "units": {"description": "Units to convert to, such as `degC`, `mm/d` or `m`."},
    },
)
def convert_units(data: xr.DataArray, units: str) -> xr.DataArray:
    """Convert *data* to *units*, for example kelvin to `degC` or metres to `mm`.

    Uses xclim's `convert_units_to`, which applies a temperature's offset and, for precipitation
    with a CF `standard_name`, converts between a flux in kg m-2 s-1 and a depth per time.
    A temperature difference (`units_metadata: "temperature: difference"`, as on xclim's diurnal
    temperature range) converts without the offset, so 5 K becomes 5 degC, and keeps that metadata.
    The result's `units` attribute is *units* as given. Data without units, unknown units and
    units of another quantity are refused.
    """
    from pint.errors import DimensionalityError, UndefinedUnitError

    current = data.attrs.get("units")
    if not isinstance(current, str):  # an empty string declares the data dimensionless
        raise ValueError(f"convert_units: the data has no units to convert to '{units}' from")
    difference = data.attrs.get("units_metadata") == "temperature: difference"
    try:
        target = ensure_delta(units) if difference else units
        converted: xr.DataArray = convert_units_to(data, target)
    except UndefinedUnitError as exc:
        raise ValueError(f"convert_units: unknown units in '{current}' to '{units}': {exc}") from None
    except DimensionalityError:
        raise ValueError(
            f"convert_units: cannot convert '{current}' to '{units}', which measures a different quantity"
        ) from None
    converted.attrs["units"] = units
    return converted
