"""Unit conversion through xclim's pint registry, for every process that converts a cube's units."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from open_geo_service.shared.import_lock import IMPORT_LOCK

if TYPE_CHECKING:
    import xarray as xr

logger = logging.getLogger(__name__)


def convert_to(data: xr.DataArray, units: str) -> xr.DataArray:
    """Return *data* converted from its `units` attribute to *units*, labelled *units* as given.

    Uses xclim's `convert_units_to`, so any spelling its registry parses works, a temperature
    converts with its offset, and precipitation with a CF `standard_name` converts between a flux
    and a depth per time. A temperature difference (`units_metadata: "temperature: difference"`)
    converts without the offset, so 5 K becomes 5 degC. Other attributes are kept.

    Raises ValueError naming both units when either is unknown or they measure different
    quantities; callers prefix it with what was being converted.
    """
    # Not alongside the process warm-up's own first import of xclim (CLIM-1549).
    with IMPORT_LOCK:
        from pint.errors import DimensionalityError, UndefinedUnitError
        from xclim.core.units import convert_units_to, ensure_delta

    current = data.attrs.get("units")
    difference = data.attrs.get("units_metadata") == "temperature: difference"
    try:
        converted: xr.DataArray = convert_units_to(data, ensure_delta(units) if difference else units)
    except UndefinedUnitError as exc:
        raise ValueError(f"unknown units in '{current}' to '{units}': {exc}") from None
    except DimensionalityError:
        raise ValueError(f"cannot convert '{current}' to '{units}', which measures a different quantity") from None
    converted.attrs["units"] = units
    return converted


def convert_to_declared(data: xr.DataArray, units: str) -> xr.DataArray:
    """Return *data* converted to the *units* a dataset declares, when its own units measure the same quantity.

    Converts with `convert_to` when the `units` attribute and *units* both parse, differ and have
    the same dimensionality (`K` to `degC`, `m` to `mm`). Otherwise *data* is returned unchanged,
    for the caller to label with *units*: a source without units or with units the registry does
    not know, and an amount per step (`mm`) declared as the rate it is per period (`mm/d`).
    """
    current = data.attrs.get("units")
    if not isinstance(current, str) or not current.strip():
        logger.debug("%s declares no units, so it is labelled %r without conversion", data.name, units)
        return data
    with IMPORT_LOCK:
        from xclim.core.units import units2pint
    try:
        source, target = units2pint(current), units2pint(units)
    except Exception:  # noqa: BLE001 — a unit the registry cannot parse is labelled, not converted
        logger.debug("%s: %r or %r is not a known unit, so it is labelled unconverted", data.name, current, units)
        return data
    if source == target or source.dimensionality != target.dimensionality:
        return data
    return convert_to(data, units)
