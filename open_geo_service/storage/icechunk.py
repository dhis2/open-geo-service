"""Opening, creating and finding the Icechunk repositories of raster datasets, on whichever backend holds them."""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from pathlib import Path

import icechunk
import zarr
from zarr.core.sync import sync

from open_geo_service.shared.branches import PUBLISHED_BRANCH, WRITE_BRANCH
from open_geo_service.storage import s3


def _route_logs() -> None:
    """Send Icechunk's logs to Python logging, without its concurrent commits warning.

    Run when this module is first imported, which every store open goes through. The warning that
    local storage is unsafe for concurrent commits is printed on every store open. The writer lease
    (`writer_lease.py`) keeps a second process from committing, so it says nothing an operator can
    act on. Only that message is dropped: other warnings from the same module, such as failed
    requests, still show, through the root logger, which the server entry point configures
    (`cli.py`). ICECHUNK_LOG still filters them; ICECHUNK_LOG_DESTINATION, when set, decides where
    they go instead.
    """
    if os.environ.get("ICECHUNK_LOG_DESTINATION"):
        return
    icechunk.set_logs_destination("python")
    logging.getLogger("icechunk_arrow_object_store").addFilter(
        lambda record: "not safe for concurrent commits" not in record.getMessage()
    )


_route_logs()


def icechunk_storage(store: str | Path) -> icechunk.Storage:
    """The Icechunk storage of the repository at *store*, a path in the data folder or a recorded store path.

    A store in `catalog/` is on the configured backend; any other on the local disk.
    """
    settings, key = _bucket_of(store)
    if settings is None:
        return icechunk.local_filesystem_storage(str(store))
    return s3.icechunk_storage(settings, key)


def repository_exists(store: str | Path) -> bool:
    """Whether an Icechunk repository is at *store*, as Icechunk itself decides it.

    A file at *store* holds none; a location that cannot be read raises, rather than read as empty,
    on the local disk as in a bucket. A store in `catalog/` this process has opened exists.
    """
    if _cached(store) is not None:
        return True
    settings, _key = _bucket_of(store)
    if settings is not None:
        return bool(icechunk.Repository.exists(icechunk_storage(store), s3.icechunk_settings(settings)))
    if Path(store).is_file():
        return False
    return bool(icechunk.Repository.exists(icechunk_storage(store)))


def open_repository(store: str | Path) -> icechunk.Repository:
    """The Icechunk repository at *store*; Icechunk raises when there is none.

    A store in `catalog/` is opened once per process and the same object returned after
    (`_cached`), so its metadata is read once rather than on every step of a sync.
    """
    cached = _cached(store)
    if cached is not None:
        return cached
    return _remember(store, icechunk.Repository.open(icechunk_storage(store), _repository_config(store)))


def open_or_create_repository(store: str | Path) -> icechunk.Repository:
    """The Icechunk repository at *store*, created with its write branch when there is none yet."""
    if repository_exists(store):
        return open_repository(store)
    from open_geo_service.storage import writer_lease

    writer_lease.ensure_held()
    repo = icechunk.Repository.create(icechunk_storage(store), _repository_config(store))
    repo.create_branch(WRITE_BRANCH, repo.lookup_branch(PUBLISHED_BRANCH))
    return _remember(store, repo)


# One Repository per store in `catalog/`, for the life of the process. Icechunk keeps its cache of
# snapshots and manifests in the Repository object, and opening one reads the store's `repo`
# file, so a sync that opened the store at every step read the same metadata dozens of times:
# in a bucket, each read a billed request and a round trip (CLIM-2181). Sharing the object is
# safe: Icechunk reads a branch afresh on every lookup, so it sees commits made through another
# object or process, and the object holds no settings that change after it is opened. Only
# `catalog/` is cached, where a store is deleted only through `forget_repository`, which drops it;
# a store deleted any other way would still read as existing.
_repositories: dict[tuple[s3.S3Settings | None, str], icechunk.Repository] = {}
_repositories_lock = threading.Lock()


def _cache_key(store: str | Path) -> tuple[s3.S3Settings | None, str] | None:
    """The key *store*'s repository is cached under, or None for a store outside `catalog/`."""
    from open_geo_service.storage import layout

    settings, key = _bucket_of(store)
    if not key.startswith(f"{layout.CATALOG}/"):
        return None
    return settings, key if settings is not None else str(Path(store).resolve())


def _cached(store: str | Path) -> icechunk.Repository | None:
    key = _cache_key(store)
    if key is None:
        return None
    with _repositories_lock:
        return _repositories.get(key)


def _remember(store: str | Path, repo: icechunk.Repository) -> icechunk.Repository:
    """Cache *repo* for *store*, keeping the one already cached if another thread was first."""
    key = _cache_key(store)
    if key is None:
        return repo
    with _repositories_lock:
        return _repositories.setdefault(key, repo)


def forget_repository(store: str | Path) -> None:
    """Drop *store*'s cached repository, before its files are deleted, so it no longer reads as existing."""
    key = _cache_key(store)
    if key is not None:
        with _repositories_lock:
            _repositories.pop(key, None)


def added_chunk_bytes(store: str | Path, since_snapshot: str, branch: str) -> int:
    """Bytes of the chunks *branch* has written since *since_snapshot*, new or rewritten.

    Read from the manifests, which the repository holds once a sync has read the store, so no
    chunk is fetched: what a sync's commits added to the store's size, without measuring all
    of it (`stored_bytes` in `shared/storage_size.py`).
    """
    repo = open_repository(store)
    tip = repo.lookup_branch(branch)
    changed = repo.diff(from_snapshot_id=since_snapshot, to_snapshot_id=tip).updated_chunks
    session_store = repo.readonly_session(snapshot_id=tip).store
    keys: list[str] = []
    for path, coordinates in changed.items():
        array_path = path.strip("/")
        encode = zarr.open_array(session_store, path=array_path, mode="r").metadata.encode_chunk_key
        keys.extend(f"{array_path}/{encode(tuple(c))}".lstrip("/") for c in coordinates)

    async def sizes() -> list[int]:
        return await asyncio.gather(*(session_store.getsize(key) for key in keys))

    return sum(sync(sizes()))


RefNotFoundError = icechunk.RefNotFoundError
"""Raised when a branch or snapshot a repository is asked for is not there."""


def _bucket_of(store: str | Path) -> tuple[s3.S3Settings | None, str]:
    """The bucket *store* is in and its key there, or None for a store on the local disk."""
    from open_geo_service import storage

    storage.backend_settings()  # a malformed `storage` block raises here, not as "outside the data folder"
    try:
        objects, key = storage.locate(store)
    except ValueError:
        return None, ""  # a store outside the data folder, which only tests make
    if isinstance(objects, s3.S3Objects):
        return objects.settings, key
    return None, key


# Chunk references a repository keeps in memory, about 84 bytes each. A cached repository lives as
# long as the process and reads one new version's manifests a sync, so Icechunk's default of 15
# million, over 1 GB a store, would grow without a bound on a laptop. This holds a few versions
# of a ten-year daily store over Africa (about 65,000 references each), about 21 MB a store; a
# larger store reads its manifests again when it needs them, as it did before the cache.
CACHED_CHUNK_REFS = 250_000


def _repository_config(store: str | Path) -> icechunk.RepositoryConfig:
    """The cache bound, and for a store in a bucket the timeouts and retries."""
    caching = icechunk.CachingConfig(num_chunk_refs=CACHED_CHUNK_REFS)
    settings, _key = _bucket_of(store)
    if settings is None:
        return icechunk.RepositoryConfig(caching=caching)
    return icechunk.RepositoryConfig(caching=caching, storage=s3.icechunk_settings(settings))
