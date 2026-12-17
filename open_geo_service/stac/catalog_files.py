"""The STAC catalog written as files into `catalog/`, which `/stac` serves and any static host can.

The builders make each document for its place in the folder (`stac_links.CatalogLinks`): a link
between documents, and to a dataset's data beside its `collection.json`, is relative, and a link
to a route only GeoService serves is left out, so a copied `catalog/` is a complete catalog
wherever it is hosted. The instance's own address, as a provider, is written only when
`GEOSERVICE_BASE_URL` is set. A feature collection's MapLibre style is written as a file in
its `styles/` folder, also only then, as MapLibre resolves the tiles URL in a style against the
page rather than the style, so the style names its tiles by absolute URL. For a dataset anyone may
read from the bucket (`bucket_reads.py`), that URL is in the bucket, and the style is written with
or without `GEOSERVICE_BASE_URL`. The written layout is described in `docs/reference/data-folder-layout.md`.
"""

from __future__ import annotations

import logging
import math
import re
import threading
import time
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from fastapi import HTTPException

from open_geo_service import storage
from open_geo_service.auth.tokens import auth_required_for_read
from open_geo_service.features import services as features_services
from open_geo_service.features import tiles
from open_geo_service.ingestions import access
from open_geo_service.ingestions import services as ingestion_services
from open_geo_service.ingestions.schemas import ArtifactFormat, ArtifactRecord
from open_geo_service.shared.urls import configured_base, configured_public_root
from open_geo_service.stac import bucket_reads, documents, portolan
from open_geo_service.stac import links as stac_links
from open_geo_service.stac import services as stac_services
from open_geo_service.storage import bucket_policy, headers, layout, writer_lease

if TYPE_CHECKING:
    from open_geo_service.profiles.definitions import Profile

logger = logging.getLogger(__name__)

_writing = threading.Lock()


def write_catalog() -> None:
    """Rewrite every document in `catalog/` from the records, and remove those no longer published.

    Called by the writer at startup and after every change to the records, so a publish, sync or
    refresh is in the files before it returns. A collection that cannot be described is left out,
    with the links to it, and logged; the writer tries it again (`retry_catalog_if_behind`).
    """
    # Built and written under one lock, so of two writes the later one reads the later records.
    with _writing:
        _write()


def _write() -> None:
    sink = _CatalogSink(storage.objects())
    settings = storage.backend_settings()
    opened: set[str] = set()
    if settings is None or not settings.public_reads:
        writer_lease.ensure_held()
        written, left_out = catalog_documents()
    else:
        # Until the policy is written, any failure, such as a lost lease, may leave open a dataset
        # restricted since.
        try:
            writer_lease.ensure_held()
            written, left_out = catalog_documents()
            keys = _public_keys(written)
            # The datasets opened: a profile's folder is opened too, but names no dataset.
            opened = {
                parts[2]
                for parts in (PurePosixPath(key).parts for key in keys if key.endswith("/"))
                if parts[1] != layout.PROFILES
            }
            # Until its documents are in the bucket, the API sends clients there only for what stays open.
            bucket_reads.narrow_open(opened, _styled(written))
            # First, so a dataset restricted since is closed even if a document then fails to write.
            allowed = bucket_policy.allow_public_reads(settings, keys)
        except Exception as exc:
            opened = set()
            bucket_reads.record_open(opened, opened)
            if isinstance(exc, bucket_policy.PublicReadsNotClosed):
                raise
            raise bucket_policy.PublicReadsNotClosed(
                f"Cannot rewrite the catalog, so the bucket policy is not updated: {exc}"
            ) from exc
        if not allowed:
            opened = set()
            bucket_reads.record_open(opened, opened)
            # Read through GeoService, so the styles name their tiles there.
            written, left_out = catalog_documents(in_bucket=opened)
    portolan.write(written, sink.documents(), sink)
    bucket_reads.record_open(opened, _styled(written))
    _note_left_out(left_out)


def _styled(written: dict[str, portolan.Document]) -> set[str]:
    """The datasets whose MapLibre style is among the *written* documents."""
    return {
        parts[1]
        for parts in (PurePosixPath(key).parts for key in written)
        if parts[2:] == (portolan.STYLES, "default.json")
    }


def _public_keys(written: dict[str, portolan.Document]) -> list[str]:
    """The catalog's own documents and the folder of every dataset and profile anyone may read, as data folder keys.

    A dataset's folder is public while the catalog has its `collection.json`, from its publication,
    and `access` lets an anonymous caller read it. A profile's documents and the folder of its
    current definition's files are while anyone may read every dataset it reads; the folders of
    its earlier definitions never are. Nothing is while every read needs sign-in.
    """
    from open_geo_service.profiles.definitions import get_profile

    if auth_required_for_read():
        return []
    keys: list[str] = []
    for key in written:
        parts = PurePosixPath(key).parts
        if len(parts) <= 2:
            keys.append(f"{layout.CATALOG}/{key}")
        elif not bucket_reads.folder_readable_by_anyone(parts[0], parts[1]):
            continue
        elif parts[0] == layout.PROFILES and (profile := get_profile(parts[1])) is not None:
            keys.append(f"{layout.CATALOG}/{key}")
            if parts[2:] == ("collection.json",):
                keys.append(f"{storage.key(layout.profile_folder(profile.id, profile.data_digest()))}/")
        elif parts[2:] == ("collection.json",):
            keys.append(f"{layout.CATALOG}/{parts[0]}/{parts[1]}/")
    return keys


class _CatalogSink:
    """Applies the writer's plan through the object interface, under `catalog/`, leaving unchanged documents."""

    def __init__(self, objects: storage.ObjectStore) -> None:
        self._objects = objects
        self._prefix = f"{layout.CATALOG}/"

    def put(self, key: str, content: bytes, media_type: str) -> None:  # noqa: ARG002 - a file has no media type
        try:
            if self._objects.get(self._prefix + key) == content:
                return
        except FileNotFoundError:
            pass
        self._objects.put(self._prefix + key, content)

    def delete(self, key: str) -> None:
        self._objects.delete(self._prefix + key)

    def documents(self) -> list[str]:
        """The keys of the files in the catalog, its sub-catalogs and its dataset folders, relative to it.

        A level at a time, so the chunks of an Icechunk store are never listed.
        """
        keys: list[str] = []
        folders = [layout.CATALOG]
        for _depth in range(3):
            below: list[str] = []
            for folder in folders:
                files, subfolders = self._objects.level(folder)
                keys += files
                below += subfolders
            folders = below
        for folder in folders:
            if PurePosixPath(folder).name == portolan.STYLES:
                keys += self._objects.level(folder)[0]
        return [key.removeprefix(self._prefix) for key in keys]


# Set while the files lag the records after a failed rewrite; the writer retries until one succeeds.
_behind = threading.Event()
# Why the last rewrite could not close the bucket's public reads; None once a rewrite has.
_unclosed: bucket_policy.PublicReadsNotClosed | None = None


def write_catalog_after_change() -> None:
    """`write_catalog`, logging rather than raising: the records it follows are already written.

    A failure leaves the catalog behind the records until a rewrite succeeds: the next records
    write, or the writer's retry (`retry_catalog_if_behind`). Until then no replaced version of a
    vector or table dataset is removed, as the catalog may still advertise it. A caller that must
    not report success while the bucket may still let anyone read a dataset the records restrict
    asks `require_public_reads_closed` after it.
    """
    global _unclosed
    # The flag is set under the write's lock, so it follows the last write, not the last to finish.
    with _writing:
        try:
            _write()
        except Exception as exc:
            _behind.set()
            _unclosed = exc if isinstance(exc, bucket_policy.PublicReadsNotClosed) else None
            logger.exception("Could not rewrite the STAC catalog in the data folder; retrying")
        else:
            _behind.clear()
            _unclosed = None


def require_public_reads_closed() -> None:
    """Raise :class:`bucket_policy.PublicReadsNotClosed` if the last rewrite could not close the bucket's public reads.

    For the access route and the writer's start; a records write only logs it, as its record is
    already written.
    """
    unclosed = _unclosed
    if unclosed is not None:
        raise unclosed


def catalog_behind() -> bool:
    """Whether the last rewrite of the catalog failed, so its files may name versions the records replaced."""
    return _behind.is_set()


RETRY_INTERVAL_S = 60
"""How often the writer retries a failed rewrite of the catalog; between retries it lags the records."""

MAX_RETRY_INTERVAL_S = 3600
"""The longest wait before the writer tries again to describe a collection the catalog left out."""


@dataclass(frozen=True)
class _LeftOut:
    """The datasets the last rewrite could not describe, and when the writer next tries them (`time.monotonic`)."""

    datasets: frozenset[str] = frozenset()
    rewrites: int = 0
    """How many rewrites in a row left a dataset out."""
    retry_at: float = 0.0


_left_out = _LeftOut()


def _note_left_out(datasets: Collection[str]) -> None:
    """Remember the datasets a written catalog leaves out, to try them again after a wait that doubles each time.

    As each one doubles the time of a rewrite (`catalog_documents`).
    """
    global _left_out
    if not datasets:
        _left_out = _LeftOut()
        return
    rewrites = _left_out.rewrites + 1
    wait = min(RETRY_INTERVAL_S * 2 ** (rewrites - 1), MAX_RETRY_INTERVAL_S)
    _left_out = _LeftOut(frozenset(datasets), rewrites, time.monotonic() + wait)


def _retry_after(dataset_id: str) -> int:
    """Seconds until the writer next tries to describe *dataset_id*, which the catalog does not yet."""
    left_out = _left_out
    if dataset_id not in left_out.datasets:
        return RETRY_INTERVAL_S
    return max(RETRY_INTERVAL_S, math.ceil(left_out.retry_at - time.monotonic()))


def retry_catalog_if_behind() -> None:
    """Rewrite the catalog if the last rewrite failed or left a collection out. Run periodically by the writer."""
    if _behind.is_set() or (_left_out.datasets and time.monotonic() >= _left_out.retry_at):
        write_catalog_after_change()


def catalog_documents(
    in_bucket: Collection[str] | None = None,
) -> tuple[dict[str, portolan.Document], set[str]]:
    """Every document of the catalog, keyed by its path in `catalog/`, and the datasets it leaves out.

    From one reading of the records.

    Written for every reader alike, so read as the instance: it lists a restricted dataset, marked
    as needing sign-in, and `served_file` serves its folder to its readers only. A feature
    collection's style names its tiles in the bucket when anyone may read it there, or only for the
    datasets in *in_bucket* when given. A collection that cannot be described is left out, and
    the catalog described again without it, so no document names it or its files. Each such
    collection costs one more description of every other: a dataset that keeps failing doubles
    the time of each rewrite until it is fixed or unpublished.
    """
    left_out: set[str] = set()
    with (
        access.reading_as(None),
        ingestion_services.reading_published_records(stac_services._eligible_artifacts_by_dataset()) as published,
    ):
        while True:
            described = {dataset_id: record for dataset_id, record in published.items() if dataset_id not in left_out}
            with ingestion_services.reading_published_records(described, every=published):
                written, failed = _catalog_documents(described, in_bucket)
            if not failed:
                return written, left_out
            left_out |= failed


def _catalog_documents(
    published: dict[str, ArtifactRecord], in_bucket: Collection[str] | None
) -> tuple[dict[str, portolan.Document], set[str]]:
    """The documents of *published*, and the datasets that could not be described."""
    base = configured_public_root() if configured_base() else None
    settings = storage.backend_settings()
    bucket_is_public = settings is not None and settings.public_reads and not auth_required_for_read()

    def bucket(dataset_id: str) -> str | None:
        """Where readers read the dataset's style from the bucket, as anyone may read it there."""
        return bucket_reads.catalog_url(dataset_id) if in_bucket is None or dataset_id in in_bucket else None

    # A style can name its tiles only by absolute URL: in the bucket, or on the configured address.
    styled = {
        dataset_id
        for dataset_id, artifact in published.items()
        if artifact.format == ArtifactFormat.GEOPARQUET and (base or bucket(dataset_id))
    }
    written_catalog = stac_links.WrittenCatalog(base=base, bucket_is_public=bucket_is_public, styled=styled)
    built: dict[str, portolan.Document] = {}
    failed: set[str] = set()
    for dataset_id, artifact in published.items():
        kind = layout.kind_of(artifact.format)
        folder = layout.dataset_key(kind, dataset_id)
        try:
            collection = stac_services.build_collection_for_artifact(
                dataset_id, artifact, written_catalog.at(f"{folder}/collection.json")
            )
            built |= {
                f"{folder}/collection.json": collection,
                f"{folder}/README.md": documents.collection_readme(
                    kind, dataset_id, written_catalog.at(f"{folder}/README.md")
                ),
                f"{folder}/AGENTS.md": documents.collection_agents(
                    kind, dataset_id, written_catalog.at(f"{folder}/AGENTS.md")
                ),
            }
            assets = collection.get("assets")
            if isinstance(assets, dict) and "style" in assets and artifact.path:
                # Written as built: a MapLibre style, not STAC.
                tiles_key = stac_links.dataset_file(kind, dataset_id, tiles.archive_path(Path(artifact.path)))
                bucket_url = bucket(dataset_id)
                tiles_url = f"{bucket_url}/{tiles_key}" if bucket_url else f"{base}/stac/{tiles_key}"
                built[stac_links.style(kind, dataset_id)] = features_services.published_collection_style_or_404(
                    dataset_id, tiles_url
                )
        except Exception:
            logger.exception("Could not describe '%s' for the catalog; leaving it out", folder)
            failed.add(dataset_id)
    if failed:
        return {}, failed
    built |= _profile_documents(written_catalog)
    # Only kinds with a published collection, so no sub-catalog is empty.
    for kind in stac_services.published_kinds(published):
        here = kind.value
        built |= {
            stac_links.subcatalog(kind): stac_services.build_subcatalog(
                kind, written_catalog.at(stac_links.subcatalog(kind))
            ),
            f"{here}/README.md": documents.subcatalog_readme(kind, written_catalog.at(f"{here}/README.md")),
            f"{here}/AGENTS.md": documents.subcatalog_agents(kind, written_catalog.at(f"{here}/AGENTS.md")),
        }
    built |= {
        stac_links.CATALOG: stac_services.build_catalog(written_catalog.at(stac_links.CATALOG)),
        "README.md": documents.catalog_readme(written_catalog.at("README.md")),
        "AGENTS.md": documents.catalog_agents(written_catalog.at("AGENTS.md")),
    }
    return {key: _noting_relative_paths(text) if isinstance(text, str) else text for key, text in built.items()}, set()


def _profile_documents(written_catalog: stac_links.WrittenCatalog) -> dict[str, portolan.Document]:
    """The documents of every profile with a current file, and their sub-catalog; none without one.

    A profile that cannot be described is left out and logged, and described again with the next
    rewrite, which its next build makes.
    """
    from open_geo_service.stac import profile_collection

    built: dict[str, portolan.Document] = {}
    described: list[tuple[Profile, list[str]]] = []
    for profile, collections in profile_collection.described():
        key = profile_collection.collection(profile.id)
        folder = PurePosixPath(key).parent.as_posix()
        try:
            built |= {
                key: profile_collection.build_collection(profile, collections, written_catalog.at(key)),
                f"{folder}/README.md": profile_collection.readme(
                    profile, collections, written_catalog.at(f"{folder}/README.md")
                ),
                f"{folder}/AGENTS.md": profile_collection.agents(
                    profile, collections, written_catalog.at(f"{folder}/AGENTS.md")
                ),
            }
            described.append((profile, collections))
        except Exception:
            logger.exception("Could not describe '%s' for the catalog; leaving it out", folder)
            built = {name: document for name, document in built.items() if not name.startswith(f"{folder}/")}
    if not described:
        return {}
    here = layout.PROFILES
    return built | {
        profile_collection.SUBCATALOG: profile_collection.build_subcatalog(
            described, written_catalog.at(profile_collection.SUBCATALOG)
        ),
        f"{here}/README.md": profile_collection.subcatalog_readme(described, written_catalog.at(f"{here}/README.md")),
        f"{here}/AGENTS.md": profile_collection.subcatalog_agents(written_catalog.at(f"{here}/AGENTS.md")),
    }


def _noting_relative_paths(text: str) -> str:
    """*text*, saying what its paths are relative to when a code example opens one.

    The reader's code does not know where this file came from.
    """
    if re.search(r"[\"'](?:\./|\.\./)", text):
        return text.rstrip("\n") + f"\n\n{RELATIVE_PATHS_NOTE}\n"
    return text


RELATIVE_PATHS_NOTE = (
    "Paths in the examples are relative to this file: run them in its folder, "
    "or join them to the URL this file was read from."
)


def served_file(path: str) -> tuple[Path, str]:
    """The file at *path* in `catalog/` and its media type, or 404, as a static host of the folder serves it.

    Except that a dataset folder is served only for a published dataset: not an openEO result
    saved with `publish: false`, nor a store's write branch before its first publication
    (`docs/reference/data-folder-layout.md`). The folder's `collection.json` says so, so a store reader's
    request per chunk does not read the records. Without it the records decide, as openEO lists
    the dataset from them: one the catalog leaves out, or published before a failed rewrite is
    retried. Its `collection.json`, which a later rewrite writes, is 503 with `Retry-After`;
    any other missing file is 404, as store readers take that for an absent key.
    """
    # Checked on the path as given rather than resolved, so a folder that is a symlink to another
    # disk is served; a `..` segment is what could leave the folder.
    parts = PurePosixPath(path).parts
    target = layout.catalog_root().joinpath(*parts)
    missing = HTTPException(status_code=404, detail=f"No file '{path}' in the catalog")
    if path.startswith("/") or "\\" in path or ".." in parts:
        raise missing
    if parts[:1] == (layout.PROFILES,) and len(parts) > 2:
        _require_profile_file(parts, missing)
    elif len(parts) > 2:
        # A restricted dataset's folder is served to its readers only (`access.py`).
        access.require_readable(parts[1])
        if not storage.exists(layout.catalog_root().joinpath(*parts[:2], "collection.json")):
            if not _published(parts[0], parts[1]):
                raise missing
            if parts[2:] == ("collection.json",):
                raise HTTPException(
                    status_code=503,
                    detail=f"The catalog does not describe '{parts[1]}' yet; ask again after its next rewrite",
                    headers={"Retry-After": str(_retry_after(parts[1]))},
                )
    if not storage.exists(target):
        raise missing
    return target, headers.media_type(path)


def _require_profile_file(parts: tuple[str, ...], missing: HTTPException) -> None:
    """Refuse a file of a profile's folder to a reader who may not read every dataset it reads, or 404.

    Only the files of its current definition are served: an earlier one may have read a table
    the current one no longer does, and so no longer checks access to.
    """
    from open_geo_service.profiles.definitions import get_profile

    profile = get_profile(parts[1])
    if profile is None:
        raise missing
    access.require_readable_inputs(profile.datasets())
    if len(parts) > 3 and parts[2] != layout.profile_folder(profile.id, profile.data_digest()).name:
        raise missing


def _published(kind: str, dataset_id: str) -> bool:
    """Whether the records publish *dataset_id* as a dataset of *kind*."""
    record = ingestion_services.stac_eligible_artifact(dataset_id)
    return record is not None and layout.kind_of(record.format).value == kind
