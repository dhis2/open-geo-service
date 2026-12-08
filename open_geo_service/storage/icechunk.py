"""Opening, creating and finding the Icechunk repositories of raster datasets, on whichever backend holds them."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import icechunk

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
    on the local disk as in a bucket.
    """
    settings, _key = _bucket_of(store)
    if settings is not None:
        return bool(icechunk.Repository.exists(icechunk_storage(store), s3.icechunk_settings(settings)))
    if Path(store).is_file():
        return False
    return bool(icechunk.Repository.exists(icechunk_storage(store)))


def open_repository(store: str | Path) -> icechunk.Repository:
    """The Icechunk repository at *store*; Icechunk raises when there is none."""
    return icechunk.Repository.open(icechunk_storage(store), _repository_config(store))


def open_or_create_repository(store: str | Path) -> icechunk.Repository:
    """The Icechunk repository at *store*, created with its write branch when there is none yet."""
    if repository_exists(store):
        return open_repository(store)
    from open_geo_service.storage import writer_lease

    writer_lease.ensure_held()
    repo = icechunk.Repository.create(icechunk_storage(store), _repository_config(store))
    repo.create_branch(WRITE_BRANCH, repo.lookup_branch(PUBLISHED_BRANCH))
    return repo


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


def _repository_config(store: str | Path) -> icechunk.RepositoryConfig | None:
    """The timeouts and retries for a store in a bucket; the defaults on the local disk."""
    settings, _key = _bucket_of(store)
    return None if settings is None else icechunk.RepositoryConfig(storage=s3.icechunk_settings(settings))
