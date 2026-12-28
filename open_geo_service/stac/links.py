"""Where the links and assets of a STAC document point, for where the document is read.

The builders name every document and data file by its key in `catalog/`, such as
`rasters/rain/collection.json` or `vectors/districts/<file>.parquet`, and every route only
GeoService serves by its path, such as `/datasets/rain`. A `Links` turns each into an href:

- `CatalogLinks`, for the catalog written into `catalog/`: a key becomes a path relative to the
  document, so a copied folder is a complete catalog wherever it is hosted. A route becomes the
  instance's address only where a written document may name it (the instance itself, and a
  dataset's bucket credentials), and only when `GEOSERVICE_BASE_URL` is set. Where a reader
  needs an absolute URL (a style's tiles, a code example), `published` gives the key's URL in
  the bucket or on that address.
- `RequestLinks`, for a document built on request (openEO `/collections`): a key becomes its URL
  under `/stac/`, or in the bucket while anyone may read the dataset there (`bucket_reads.py`).

How each deployment serves `catalog/` is in docs/reference/data-folder-layout.md.
"""

from __future__ import annotations

import posixpath
import urllib.parse
from collections.abc import Callable, Collection
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Protocol

from fastapi import Request

from open_geo_service.ingestions.schemas import ArtifactFormat, ArtifactRecord
from open_geo_service.shared.urls import absolute_base, absolute_url, path_segment
from open_geo_service.stac import bucket_reads, portolan
from open_geo_service.storage import layout

CATALOG = "catalog.json"


def subcatalog(kind: layout.Kind) -> str:
    """The key of the sub-catalog of one kind of dataset."""
    return f"{kind.value}/{CATALOG}"


def collection(kind: layout.Kind, dataset_id: str) -> str:
    """The key of a collection's STAC document: `collection.json` in its dataset's folder."""
    return f"{layout.dataset_key(kind, dataset_id)}/collection.json"


def style(kind: layout.Kind, dataset_id: str) -> str:
    """The key of the MapLibre style the catalog writer puts in a feature collection's folder."""
    return f"{layout.dataset_key(kind, dataset_id)}/{portolan.STYLES}/default.json"


def raster_store(dataset_id: str) -> str:
    """The key of a raster dataset's Icechunk store, which every raster keeps in its folder."""
    return f"{layout.dataset_key(layout.Kind.RASTER, dataset_id)}/{layout.raster_store(dataset_id).name}/"


def dataset_file(kind: layout.Kind, dataset_id: str, path: Path, *, store: bool = False) -> str | None:
    """The key of *path*, a file in a dataset's folder, in `catalog/`; None for a file outside it.

    A *store*, the directory of an Icechunk repository, keeps a trailing slash, so no client is
    redirected to it.
    """
    if path.parent.resolve() != layout.dataset_dir(kind, dataset_id).resolve():
        return None
    key = f"{layout.dataset_key(kind, dataset_id)}/{path.name}"
    return f"{key}/" if store else key


def data_path(artifact: ArtifactRecord) -> Path | None:
    """The file or Icechunk store holding a dataset's data.

    A table's record names its folder, and its current file as its one asset.
    """
    if artifact.format == ArtifactFormat.PARQUET:
        raw = artifact.asset_paths[0] if artifact.asset_paths else None
    else:
        raw = artifact.path or (artifact.asset_paths[0] if artifact.asset_paths else None)
    return Path(raw) if raw else None


def data_key(dataset_id: str, artifact: ArtifactRecord) -> str | None:
    """The key in `catalog/` of the file or store holding a dataset's data; None outside its folder."""
    path = data_path(artifact)
    if path is None:
        return None
    store = artifact.format == ArtifactFormat.ICECHUNK
    return dataset_file(layout.kind_of(artifact.format), dataset_id, path, store=store)


class Links(Protocol):
    """Turns keys in `catalog/` and routes on the instance into the hrefs of one document."""

    def document(self, key: str) -> str:
        """A catalog, sub-catalog or collection document, or a file beside one."""
        ...

    def self_link(self, key: str) -> str | None:
        """The document's own `self` link; None where a document has none."""
        ...

    def file(self, key: str) -> str:
        """A data file or thumbnail in a dataset's folder."""
        ...

    def key_of(self, href: str) -> str | None:
        """The key of a file in this document's own dataset folder that `file` named *href*; else None."""
        ...

    def credentials(self, dataset_id: str) -> str | None:
        """Where a reader gets a credential for the dataset's folder in the bucket; None when it cannot be named."""
        ...

    def style(self, kind: layout.Kind, dataset_id: str) -> str | None:
        """A feature collection's MapLibre style; None when there is none to link."""
        ...

    def instance(self, route: str) -> str | None:
        """A route only GeoService serves; None where the document cannot name it."""
        ...

    def shown(self, route: str) -> str:
        """A route as prose names it: its address where `instance` gives one, else the path."""
        ...

    def on_instance(self, href: str) -> bool:
        """Whether *href* is read from this instance or its catalog, and so behind its sign-in."""
        ...

    def published(self, key: str) -> str | None:
        """A data file's absolute URL, for a reader outside the catalog; None where none can be named."""
        ...


def _no_bucket(dataset_id: str) -> str | None:  # noqa: ARG001 - the signature `bucket` takes
    return None


@dataclass(frozen=True)
class WrittenCatalog:
    """What every document of one catalog write shares; `at` gives the hrefs of one of them.

    *base* is the instance's address when configured. *bucket_is_public* says the bucket lets
    anyone read the published datasets anyone may read. *styled* are the feature collections whose
    style this write puts in their folder. *bucket* gives a dataset's `catalog/` address in the
    bucket while anyone may read it there.
    """

    base: str | None
    bucket_is_public: bool
    styled: Collection[str]
    bucket: Callable[[str], str | None] = _no_bucket

    def at(self, key: str) -> CatalogLinks:
        return CatalogLinks(self, key)

    def published(self, key: str) -> str | None:
        """The key's URL in the bucket, else on the configured address; None without either."""
        bucket = self.bucket(PurePosixPath(key).parts[1])
        if bucket:
            return f"{bucket}/{key}"
        return f"{self.base}/stac/{key}" if self.base else None


@dataclass(frozen=True)
class CatalogLinks:
    """The hrefs of the written document at *key*: relative to it, as a static host serves the folder."""

    catalog: WrittenCatalog
    key: str

    def document(self, key: str) -> str:
        return self._relative(key)

    def self_link(self, key: str) -> str | None:  # noqa: ARG002 - a document in a folder has no self link
        # It is wherever it is read from (PORTO-CORE-081).
        return None

    def file(self, key: str) -> str:
        return self._relative(key)

    def key_of(self, href: str) -> str | None:
        if not href.startswith("./"):
            return None
        key = posixpath.normpath(posixpath.join(posixpath.dirname(self.key), href))
        return key + ("/" if href.endswith("/") else "")

    def style(self, kind: layout.Kind, dataset_id: str) -> str | None:
        return self._relative(style(kind, dataset_id)) if dataset_id in self.catalog.styled else None

    def instance(self, route: str) -> str | None:
        # Only the instance itself, as a provider: a written document names no other route.
        base = self.catalog.base
        return f"{base}/" if base and route == "/" else None

    def credentials(self, dataset_id: str) -> str | None:
        # The one other route a written document names, as only the instance issues credentials.
        base = self.catalog.base
        return f"{base}{_credentials_route(dataset_id)}" if base else None

    def shown(self, route: str) -> str:
        return self.instance(route) or route

    def on_instance(self, href: str) -> bool:
        split = urllib.parse.urlsplit(href)
        base = self.catalog.base
        return not (split.scheme or split.netloc) or (base is not None and href.startswith(f"{base}/"))

    def published(self, key: str) -> str | None:
        return self.catalog.published(key)

    def _relative(self, target: str) -> str:
        here = posixpath.dirname(self.key) or "."
        base = self.catalog.base
        if base and self.catalog.bucket_is_public and self._behind_sign_in(target, here):
            # Read from the bucket, a relative link to a restricted dataset reaches a 403 that no
            # sign-in opens, so it names the dataset on the instance instead, which knows its readers.
            return f"{base}/stac/{target}"
        relative = posixpath.relpath(target.rstrip("/"), here) + ("/" if target.endswith("/") else "")
        return ("" if relative.startswith("..") else "./") + relative

    @staticmethod
    def _behind_sign_in(target: str, here: str) -> bool:
        """Whether *target* is in another dataset's folder that the bucket does not let anyone read."""
        folder = PurePosixPath(target).parts[:3]
        return (
            len(folder) == 3
            and PurePosixPath(here).parts[:2] != folder[:2]
            and not bucket_reads.readable_by_anyone(folder[1])
        )


@dataclass(frozen=True)
class RequestLinks:
    """The hrefs of a document built for *request*: absolute, under `/stac/` or in the bucket."""

    request: Request

    def document(self, key: str) -> str:
        return absolute_url(self.request, f"/stac/{key}")

    def self_link(self, key: str) -> str | None:
        return self.document(key)

    def file(self, key: str) -> str:
        bucket = bucket_reads.bucket_url(PurePosixPath(key).parts[1])
        return f"{bucket}/{key}" if bucket else self.document(key)

    def key_of(self, href: str) -> str | None:
        # Asked only of a dataset that needs sign-in, whose files are never named in the bucket.
        stac = self.document("")
        return href.removeprefix(stac) if href.startswith(stac) else None

    def credentials(self, dataset_id: str) -> str | None:
        return self.instance(_credentials_route(dataset_id))

    def style(self, kind: layout.Kind, dataset_id: str) -> str | None:
        bucket = bucket_reads.bucket_url(dataset_id)
        if bucket and bucket_reads.styled_in_bucket(dataset_id):
            return f"{bucket}/{style(kind, dataset_id)}"
        # Generated for this request's address, as a style names its tiles by absolute URL.
        return self.instance(f"/features/{path_segment(dataset_id)}/styles/default.json")

    def instance(self, route: str) -> str:
        return absolute_url(self.request, route)

    def shown(self, route: str) -> str:
        return self.instance(route)

    def on_instance(self, href: str) -> bool:
        split = urllib.parse.urlsplit(href)
        return not (split.scheme or split.netloc) or href.startswith(f"{absolute_base(self.request)}/")

    def published(self, key: str) -> str:
        return self.file(key)


def _credentials_route(dataset_id: str) -> str:
    return f"/datasets/{path_segment(dataset_id)}/credentials"
