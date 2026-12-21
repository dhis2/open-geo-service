"""Opening a published raster's Icechunk repository as xarray, on the reader's machine, over HTTP.

Needs the ``xarray`` extra, imported only when a raster is opened.
"""

from __future__ import annotations

import importlib.util
from typing import TYPE_CHECKING, Any

from open_geo_service.client.assets import icechunk_asset

if TYPE_CHECKING:
    import xarray as xr

_XARRAY_INSTALL_HINT = (
    "Opening datasets as xarray needs extra dependencies that are not part of the "
    "base client. Install them with: pip install 'open-geo-service[xarray]'"
)


def raster_source(collection: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """A raster's repository address and the arguments its collection gives for opening it (``xarray:open_kwargs``)."""
    asset = icechunk_asset(collection)
    if not asset or not isinstance(asset.get("href"), str):
        raise ValueError(f"Dataset {collection.get('id')!r} has no Icechunk repository in its STAC collection")
    open_kwargs = asset.get("xarray:open_kwargs", {})
    if not isinstance(open_kwargs, dict):
        raise ValueError(f"The Icechunk asset of {collection.get('id')!r} has a malformed xarray:open_kwargs field")
    return asset["href"], open_kwargs


def open_icechunk(href: str, open_kwargs: dict[str, Any], headers: dict[str, str]) -> xr.Dataset:
    """Open the version the instance serves (branch ``main``) of the repository at *href*, sending *headers*."""
    if importlib.util.find_spec("xarray") is None or importlib.util.find_spec("icechunk") is None:
        raise ModuleNotFoundError(_XARRAY_INSTALL_HINT)
    import icechunk
    import xarray as xr

    repo = icechunk.Repository.open(icechunk.http_storage(href, headers=headers or None))
    dataset: xr.Dataset = xr.open_zarr(repo.readonly_session("main").store, **open_kwargs)
    return dataset
