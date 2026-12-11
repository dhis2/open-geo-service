"""The media type a STAC client is told for a published Zarr store.

A *read* concern about an already-written store, and a *serving* one: it decides what the STAC
collection and the openEO job result advertise, which is what gates whether a pyramid-only client
will render the store at all. It lives here rather than beside the writer (``shared/geozarr.py``)
because it runs per request against a store that may have been written long ago, and needs
filesystem and Icechunk access the writer's pure geometry helpers do not.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from open_geo_service import storage
from open_geo_service.shared.statistics import SUMMARY

# --- Media type: telling a STAC client whether the store is pyramided ---------------------#
# STAC has no way to distinguish a flat store from a pyramided one through the plain Zarr
# media type, and clients that only render pyramided stores therefore cannot decide whether an
# asset is safe to open. The `profile` parameter closes that gap. It is a
# STAC Zarr best-practices recommendation, which notes it is not (yet) part of the official
# Zarr media type registration:
#
#     https://github.com/radiantearth/stac-best-practices/blob/main/best-practices-zarr.md
#
# Consumers match it as a literal, not by parsing parameters. stac-js holds
# `wozMediaTypes = ['application/vnd.zarr; version=3; profile=multiscales']` and compares with
# `allowedTypes.includes(type.toLowerCase())` — so case is forgiven but parameter order and
# spacing are not. WEB_OPTIMIZED_ZARR_MEDIA_TYPE must stay byte-identical.

ZARR_V3_MEDIA_TYPE = "application/vnd.zarr; version=3"
"""Media type for a published Zarr v3 store with no resolution pyramid."""

WEB_OPTIMIZED_ZARR_MEDIA_TYPE = f"{ZARR_V3_MEDIA_TYPE}; profile=multiscales"
"""Media type for a pyramided ("web-optimized") Zarr v3 store.

Byte-identical to the string web clients match on; do not reformat or reorder the parameters.
"""

FULL_RESOLUTION_GROUP = "0"
"""The pyramid level holding the data at native resolution, the one analysis reads."""

MULTISCALES_CONVENTION_UUID = "d35379db-88df-4056-af3a-620245f8e347"
"""UUID of the Zarr multiscales convention (https://github.com/zarr-conventions/multiscales)."""


def is_multiscales_convention(convention: Any) -> bool:
    """True for one ``zarr_conventions`` entry declaring the multiscales convention.

    Shared with the streaming writer, which has to carry this entry across an append rather
    than let a flat store's convention list replace it.
    """
    return isinstance(convention, Mapping) and (
        convention.get("uuid") == MULTISCALES_CONVENTION_UUID or convention.get("name") == "multiscales"
    )


def attributes_declare_multiscales(attributes: Mapping[str, Any]) -> bool:
    """True when root group *attributes* describe a real multiscales pyramid.

    Requires both the convention declared in ``zarr_conventions`` *and* a non-empty
    ``multiscales.layout``. Those are the same two conditions pyramid-aware renderers check, so
    the claim matches what a renderer can actually use. A store that declares the convention but
    lists no levels is treated as flat — there is nothing extra for a client to read.
    """
    conventions = attributes.get("zarr_conventions")
    if not isinstance(conventions, list):
        return False
    if not any(is_multiscales_convention(convention) for convention in conventions):
        return False
    multiscales = attributes.get("multiscales")
    if not isinstance(multiscales, Mapping):
        return False
    layout = multiscales.get("layout")
    return isinstance(layout, list) and len(layout) > 0


def read_root_attributes(store_path: str) -> Mapping[str, Any]:
    """Root group attributes of the version readers see of an Icechunk store; empty when there is none.

    Reads group metadata only, never chunk data. Deliberately the *root* group: the store
    accessors descend into pyramid level ``0``, whose attributes do not carry the multiscales
    layout, so this needs its own path.
    """
    import zarr

    from open_geo_service.streaming.store import read_snapshot

    if not storage.repository_exists(store_path):
        return {}
    repo = storage.open_repository(store_path)
    session = repo.readonly_session(snapshot_id=read_snapshot(repo))
    group = zarr.open_group(session.store, mode="r")
    return dict(group.attrs)


def zarr_media_type(store_path: str) -> str:
    """The media type of the store at *store_path*: flat, or a pyramid when it declares levels.

    Raises when the root cannot be read, rather than calling the store flat: a pyramid described
    as flat sends every reader to its root, which has no data variables, and the description is
    cached and written into the catalog.
    """
    attributes = read_root_attributes(store_path)
    if attributes_declare_multiscales(attributes):
        return WEB_OPTIMIZED_ZARR_MEDIA_TYPE
    return ZARR_V3_MEDIA_TYPE


def data_group_open_kwargs(media_type: str) -> dict[str, Any]:
    """The ``xarray:open_kwargs`` that reach the data variables of a store with *media_type*.

    A pyramided root holds only the time coordinate and ``spatial_ref``, so a client opening it
    as-is gets a dataset with no variables and no error. Naming the full-resolution level sends
    it to the data. The period summaries are left out: on their own axis, they would multiply
    every value in a table such as ``to_dataframe()``.
    """
    kwargs: dict[str, Any] = {"drop_variables": [SUMMARY]}
    if media_type == WEB_OPTIMIZED_ZARR_MEDIA_TYPE:
        kwargs["group"] = FULL_RESOLUTION_GROUP
    return kwargs
