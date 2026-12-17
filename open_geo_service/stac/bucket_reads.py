"""Where clients read a published dataset's files: from the bucket when anyone may, else GeoService (CLIM-2083).

With `storage.public_reads`, the catalog writer keeps the bucket policy open to reads of every
published dataset anyone may read (`storage/bucket_policy.py`). With `storage.public_url`, where
clients read the bucket's `catalog/` from, the API also points them there for those datasets. A
file's address is `public_url` followed by its key in `catalog/`, so a document read from there
resolves its relative links in the bucket too. A document built on request names the bucket for
those datasets' files (`stac_links.RequestLinks`).
"""

from __future__ import annotations

from collections.abc import Iterable

from open_geo_service import storage
from open_geo_service.auth.tokens import ANONYMOUS, auth_required_for_read
from open_geo_service.ingestions import access
from open_geo_service.storage import layout

# The datasets the bucket lets anyone read and holds the written documents of, by the writer's
# last catalog write; none after the bucket refused the policy. Of those, the ones whose style is
# written there: a new feature collection's first write comes before its tiles, and has none.
_open: frozenset[str] = frozenset()
_styled: frozenset[str] = frozenset()


def readable_by_anyone(dataset_id: str) -> bool:
    """Whether a caller who has not signed in may read the dataset: those the bucket policy opens."""
    return not auth_required_for_read() and access.refusal(dataset_id, ANONYMOUS) is None


def folder_readable_by_anyone(kind: str, name: str) -> bool:
    """Whether a caller who has not signed in may read the folder `<kind>/<name>` of the catalog.

    A dataset's, or a profile's, which anyone may read while anyone may read every dataset it reads.
    """
    if kind == layout.PROFILES:
        from open_geo_service.profiles.definitions import get_profile

        profile = get_profile(name)
        return profile is not None and all(readable_by_anyone(read) for read in profile.datasets())
    return readable_by_anyone(name)


def record_open(dataset_ids: Iterable[str], styled: Iterable[str]) -> None:
    """Note the datasets the bucket lets anyone read, and those with a style, once their documents are written there."""
    global _open, _styled
    _open = frozenset(dataset_ids)
    _styled = _open & frozenset(styled)


def narrow_open(dataset_ids: Iterable[str], styled: Iterable[str]) -> None:
    """Keep only what stays open, until the catalog writer has written the documents of the rest."""
    record_open(_open & frozenset(dataset_ids), _styled & frozenset(styled))


def catalog_url(dataset_id: str) -> str | None:
    """Where `catalog/` is read from for a dataset anyone may read, with `public_url` set; else None.

    For the written catalog, which names the bucket for what its policy is about to open.
    """
    settings = storage.backend_settings()
    if settings is None or settings.public_url is None or not readable_by_anyone(dataset_id):
        return None
    return settings.public_url


def bucket_url(dataset_id: str) -> str | None:
    """Where a client reads `catalog/` from for the dataset: the bucket's address while it is open there; else None."""
    return catalog_url(dataset_id) if dataset_id in _open else None


def styled_in_bucket(dataset_id: str) -> bool:
    """Whether the catalog writer put the dataset's MapLibre style in its folder in the bucket."""
    return dataset_id in _styled


def collection_url(kind: layout.Kind, dataset_id: str) -> str | None:
    """The dataset's `collection.json` in the bucket, for a client to read from there; else None."""
    url = bucket_url(dataset_id)
    return None if url is None else f"{url}/{layout.dataset_key(kind, dataset_id)}/collection.json"
