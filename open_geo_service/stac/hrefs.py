"""Where the links and assets of a STAC document point, for where the document is read.

The builders name every document and data file by its key in `catalog/`, such as
`rasters/rain/collection.json` or `vectors/districts/<file>.parquet`, and every route only
GeoService serves by its path, such as `/datasets/rain`. An `Hrefs` turns each into an href:

- `WrittenHrefs`, for the catalog written into `catalog/`: a key becomes a path relative to the
  document, so a copied folder is a complete catalog wherever it is hosted. A route becomes the
  instance's address only where a written document may name it (the instance itself, and a
  dataset's bucket credentials), and only when `GEOSERVICE_BASE_URL` is set.
- `RequestHrefs`, for a document built on request (openEO `/collections`): a key becomes its URL
  under `/stac/`, or in the bucket while anyone may read the dataset there (`bucket_reads.py`).

How each deployment serves `catalog/` is in docs/data_folder_layout.md.
"""

from __future__ import annotations

import posixpath
import urllib.parse
from collections.abc import Collection
from dataclasses import dataclass, field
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


class Hrefs(Protocol):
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
        """The key *href* names, when `file` gave it."""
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


@dataclass(frozen=True)
class WrittenCatalog:
    """What every document of one catalog write shares; `at` gives the hrefs of one of them.

    *base* is the instance's address when configured. *bucket_is_public* says the bucket lets
    anyone read the published datasets anyone may read. *styled* are the feature collections whose
    style this write puts in their folder.
    """

    base: str | None
    bucket_is_public: bool
    styled: Collection[str]

    def at(self, key: str) -> WrittenHrefs:
        return WrittenHrefs(self, key)


@dataclass(frozen=True)
class WrittenHrefs:
    """The hrefs of the written document at *key*: relative to it, as a static host serves the folder."""

    catalog: WrittenCatalog
    key: str
    _files: dict[str, str] = field(default_factory=dict[str, str], compare=False)

    def document(self, key: str) -> str:
        return self._relative(key)

    def self_link(self, key: str) -> str | None:  # noqa: ARG002 - a document in a folder has no self link
        # It is wherever it is read from (PORTO-CORE-081).
        return None

    def file(self, key: str) -> str:
        href = self._relative(key)
        self._files[href] = key
        return href

    def key_of(self, href: str) -> str | None:
        return self._files.get(href)

    def style(self, kind: layout.Kind, dataset_id: str) -> str | None:
        return self._relative(style(kind, dataset_id)) if dataset_id in self.catalog.styled else None

    def instance(self, route: str) -> str | None:
        # The instance itself, as a provider, and where a reader gets a credential for the bucket
        # (`credentials.py`): the only routes a written document names, as no host of it serves others.
        base = self.catalog.base
        if not base or not (route == "/" or (route.startswith("/datasets/") and route.endswith("/credentials"))):
            return None
        return f"{base}/" if route == "/" else f"{base}{route}"

    def shown(self, route: str) -> str:
        return self.instance(route) or route

    def on_instance(self, href: str) -> bool:
        split = urllib.parse.urlsplit(href)
        base = self.catalog.base
        return not (split.scheme or split.netloc) or (base is not None and href.startswith(f"{base}/"))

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
class RequestHrefs:
    """The hrefs of a document built for *request*: absolute, under `/stac/` or in the bucket."""

    request: Request
    _files: dict[str, str] = field(default_factory=dict[str, str], compare=False)

    def document(self, key: str) -> str:
        return absolute_url(self.request, f"/stac/{key}")

    def self_link(self, key: str) -> str | None:
        return self.document(key)

    def file(self, key: str) -> str:
        bucket = bucket_reads.bucket_url(PurePosixPath(key).parts[1])
        href = f"{bucket}/{key}" if bucket else self.document(key)
        self._files[href] = key
        return href

    def key_of(self, href: str) -> str | None:
        return self._files.get(href)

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
