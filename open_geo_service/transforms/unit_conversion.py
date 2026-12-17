"""Unit conversion and unit labelling for ingested variables."""

import logging

import xarray as xr

from open_geo_service.shared.import_lock import IMPORT_LOCK
from open_geo_service.shared.units import convert_to

logger = logging.getLogger(__name__)


def convert_variable_units(ds: xr.Dataset, variable: str, units: str) -> xr.Dataset:
    """Convert ``variable`` to ``units`` (a CF/udunits string) with `shared.units.convert_to`.

    The same conversion as the ``convert_units`` process. Raises ValueError when the variable
    declares no units, or units that cannot be converted to ``units``.
    """
    da = ds[variable]
    if not da.attrs.get("units"):
        raise ValueError(f"{variable!r} declares no units, so it cannot be converted to {units!r}")
    try:
        converted = convert_to(da, units)
    except ValueError as exc:
        raise ValueError(f"{variable!r}: {exc}") from None
    return ds.assign({variable: converted})


def is_accumulated(da: xr.DataArray) -> bool:
    """Whether a GRIB-derived variable holds amounts accumulated over each step (``GRIB_stepType: accum``).

    A variable without the attribute is treated as instantaneous, with a warning.
    """
    step_type = da.attrs.get("GRIB_stepType")
    if step_type is None:
        logger.warning("%s declares no GRIB_stepType; treating it as instantaneous", da.name)
    return step_type == "accum"


def amount_as_rate(ds: xr.Dataset, variable: str, per: str) -> xr.Dataset:
    """Label an amount over one interval as a rate per ``per`` (a udunits time unit, e.g. ``"d"``).

    ``mm`` accumulated over a day reads as the rate ``mm d-1``; the values are unchanged. Units that
    are missing, unparseable (``m of water equivalent``) or already a rate (``kg m-2 s-1``) are
    returned unchanged, since appending ``per`` to them would not describe the values.
    """
    with IMPORT_LOCK:
        from xclim.core.units import units as registry
        from xclim.core.units import units2pint

    da = ds[variable]
    units = da.attrs.get("units")
    if not units:
        return ds
    try:
        quantity = registry.Quantity(1, units2pint(units))
    except Exception:  # noqa: BLE001 — not a unit we can reason about, so leave it as declared
        return ds
    # A rate has a per-time factor: a time unit (s, d, Hz) or a power (W = J/s). Its dimensionality
    # alone cannot tell: J m-2 is an amount, yet a joule carries time in its base dimensions.
    power = units2pint("W").dimensionality
    for name, _ in quantity.unit_items():
        dimensionality = units2pint(name).dimensionality
        if dimensionality == power or set(dimensionality) == {"[time]"}:
            return ds
    return ds.assign({variable: da.assign_attrs(units=f"{units} {per}-1")})
