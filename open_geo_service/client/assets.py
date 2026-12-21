"""A collection's files, found as any Portolan or STAC catalog describes them.

By media type and role, never by the key a writer gave the asset; the JavaScript library's
`assets.ts` decides the same way, and the shared fixture tests (`tests/fixtures/published-catalog`)
hold both to it.
"""

from __future__ import annotations

import re
from typing import Any, Literal

Kind = Literal["raster", "vector", "table"]

_PARQUET = re.compile("parquet", re.IGNORECASE)
_ICECHUNK = "application/vnd.zarr+icechunk"


def _assets(collection: dict[str, Any]) -> list[dict[str, Any]]:
    assets = collection.get("assets")
    return [asset for asset in assets.values() if isinstance(asset, dict)] if isinstance(assets, dict) else []


def _has_parquet_type(asset: dict[str, Any]) -> bool:
    return bool(_PARQUET.search(str(asset.get("type") or "")))


def parquet_asset(collection: dict[str, Any]) -> dict[str, Any] | None:
    """A table's or feature collection's Parquet file: its data asset of a Parquet type, else any Parquet file."""
    assets = _assets(collection)
    data = [asset for asset in assets if "data" in (asset.get("roles") or []) and _has_parquet_type(asset)]
    named = [asset for asset in assets if _has_parquet_type(asset) or str(asset.get("href", "")).endswith(".parquet")]
    return next(iter(data or named), None)


def icechunk_asset(collection: dict[str, Any]) -> dict[str, Any] | None:
    """A raster's Icechunk repository."""
    return next(
        (
            asset
            for asset in _assets(collection)
            if asset.get("type") == _ICECHUNK or re.search(r"\.icechunk/?$", str(asset.get("href", "")))
        ),
        None,
    )


def kind_of(collection: dict[str, Any]) -> Kind | None:
    """What a collection holds, from its files.

    A raster when it has an Icechunk repository; with a Parquet file, a table when it lists its
    columns but no geometry (STAC's ``table:primary_geometry``), even though a table describes
    its key columns as data cube dimensions, and otherwise features, as Portolan counts any
    GeoParquet; a raster again when it has a data cube in other files. None for anything else.
    """
    if icechunk_asset(collection):
        return "raster"
    # Present counts, even empty, as in JavaScript: an empty list of columns still makes a table.
    if parquet_asset(collection):
        if collection.get("table:columns") is not None and not collection.get("table:primary_geometry"):
            return "table"
        return "vector"
    return "raster" if collection.get("cube:dimensions") is not None else None
