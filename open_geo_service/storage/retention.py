"""Keeping a raster store's history in bounds: its write locks, expiry and garbage collection.

An ingest or publication writes a new version beside the one readers use, then moves a branch
(`docs/reference/data-folder-layout.md`). What that leaves behind, an abandoned attempt, a replaced version
past the retention setting (`snapshot_retention_days`), branches of an ingest killed part way, is
freed here, under the store's write lock. The recorded size is the caller's to refresh: these
functions say whether they freed anything.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from open_geo_service import config as api_config
from open_geo_service.storage import collection_markers, layout, writer_lease
from open_geo_service.storage.icechunk import open_or_create_repository, open_repository, repository_exists

logger = logging.getLogger(__name__)


class StoreWriteLock:
    """Exclusive writer lock for one Icechunk store.

    Two writes to one store would make Icechunk reject one commit as a conflict. The writer
    lease keeps every process but the instance's writer out (`writer_lease.py`), so two writes
    can only meet inside the writer, as two threads, and a thread lock is all this needs.
    """

    def __init__(self) -> None:
        self._thread_lock = threading.Lock()

    def acquire(self, blocking: bool = True) -> bool:
        """Take the lock; with ``blocking=False`` return False at once when another write holds it.

        Raises `WriterLeaseHeld` when another process is the instance's writer: one that holds
        no lease, such as a script, takes it here, so it cannot write beside the server.
        """
        writer_lease.ensure_held()
        return self._thread_lock.acquire(blocking=blocking)

    def release(self) -> None:
        self._thread_lock.release()


_store_locks: dict[str, StoreWriteLock] = {}
_store_locks_mutex = threading.Lock()


def store_lock(store_path: Path) -> StoreWriteLock:
    """Return the exclusive writer lock for store_path, creating it if needed.

    Every writer of a managed Icechunk store must hold this lock, whichever path it takes:
    ingestion, sync, or an openEO job publishing a managed dataset.
    """
    key = str(store_path.resolve())
    with _store_locks_mutex:
        if key not in _store_locks:
            _store_locks[key] = StoreWriteLock()
        return _store_locks[key]


# Every branch an ingest creates for itself starts with this, and only lives while the ingest runs.
INGEST_BRANCH_PREFIX = "ogs-ingest-"

# A branch naming the version a failed rollback could not restore; cleanup leaves it for the operator.
_RESTORE_BRANCH_PREFIX = "ogs-restore-"


def keep_for_restore(repo: Any, branch: str | None, snapshot: str) -> str | None:
    """Name *snapshot* by a branch cleanup leaves alone, in place of the ingest's own *branch*.

    Returns the branch that names it, *branch* itself if a new one could not be made.
    """
    kept = f"{_RESTORE_BRANCH_PREFIX}{uuid4().hex}"
    try:
        writer_lease.ensure_held()
        repo.create_branch(kept, snapshot)
    except Exception:
        logger.error("Could not keep snapshot '%s' on a branch of its own", snapshot, exc_info=True)
        return branch
    if branch is not None:
        delete_branch(repo, branch)
    return kept


def delete_branch(repo: Any, branch: str, store_path: Path | None = None) -> bool:
    """Delete *branch*, and return whether it is gone; one already gone is fine.

    Never raises: a branch that could not be deleted is logged and left for the next cleanup
    (:func:`clean_up_interrupted_ingest`), so one failure does not stop the cleanup around it.
    """
    try:
        writer_lease.ensure_held()
        repo.delete_branch(branch)
    except Exception as exc:
        if "ref not found" not in str(exc).lower():
            logger.warning("Could not delete branch '%s' of '%s'", branch, store_path or "a store", exc_info=True)
            return False
    return True


def clean_up_interrupted_ingest(store_path: Path) -> bool:
    """Remove the branches an ingest killed part way left in *store_path*, and free what only they kept.

    An ingest that is killed rather than failing never runs its own cleanup. Its branches hold
    nothing readers use: the write branch is either where the ingest found it or where it moved
    it, and either is a complete version. They only keep an abandoned replacement, or the version
    the write branch replaced, from being collected. A collection left pending by an earlier ingest runs here too,
    once its retention window has passed.

    Call with the store's write lock held. Returns True when it removed a branch or ran a
    collection, either of which calls for measuring the store again.
    """
    if not repository_exists(store_path):
        return False
    changed = False
    try:
        repo = open_or_create_repository(store_path)
        stale = [branch for branch in repo.list_branches() if branch.startswith(INGEST_BRANCH_PREFIX)]
        deleted = [branch for branch in stale if delete_branch(repo, branch, store_path)]
        if deleted:
            changed = True
            logger.warning("Removed %d branch(es) of an interrupted ingest from '%s'", len(deleted), store_path)
            collect_replaced_versions(store_path)
        if collect_pending_garbage(store_path):
            changed = True
    except Exception:
        logger.warning("Could not clean up an interrupted ingest in '%s'", store_path, exc_info=True)
    return changed


def expire_replaced_versions(store_path: Path) -> bool:
    """Drop versions older than `snapshot_retention_days` from the history; return whether any went.

    Expiry keeps every branch's tip. Never raises: a failure is logged and leaves the history as
    it was, and collection still runs.
    """
    try:
        expired = _expire_snapshots(open_or_create_repository(store_path))
    except Exception:
        logger.warning("Could not expire old snapshots in '%s'", store_path, exc_info=True)
        return False
    if expired:
        logger.info(
            "Expired %d snapshots older than the retention setting from '%s'", len(expired), store_path.parent.name
        )
    return bool(expired)


def expire_and_collect(store_path: Path) -> bool:
    """Expire the versions past the retention setting and free what only they kept; return whether any went.

    For a writer other than ingestion, such as an openEO publication, after it has committed.
    Call with the store's write lock held. Never raises.
    """
    if not expire_replaced_versions(store_path):
        return False
    collect_replaced_versions(store_path)
    return True


def collect_replaced_versions(store_path: Path) -> None:
    """Free the data no branch reaches any more.

    A replaced version stays in the history of the write branch, readable and a rollback target, for the
    retention period (`snapshot_retention_days`); an abandoned or expired one is reachable from
    no branch. Objects written within :data:`GC_RETENTION` are kept for readers that opened
    them, and a pending collection frees them later. Never raises.
    """
    try:
        repo = open_or_create_repository(store_path)
    except Exception:
        logger.warning("Could not open '%s' to collect it", store_path, exc_info=True)
        return
    collect_unreachable_objects(repo, store_path)
    mark_collection_pending(store_path)


# Unreachable objects younger than this are kept. Readers take no store lock, and one that
# opened the write branch while an ingest was committing sits on a snapshot the rollback makes
# unreachable. Icechunk keeps every snapshot newer than the cutoff, and all it references, so
# such a reader can keep reading for this long after the commit it opened. It is a window, not
# a guarantee: a reader still on that interim snapshot after it can fail with "object not
# found". Snapshots a branch still reaches, such as the version published before the failed
# attempt, are never collected.
GC_RETENTION = timedelta(hours=1)

# How often a store whose only change is expiry is collected. Collecting walks every kept
# version's manifests and lists every object in the store, while expiring a version of an
# appending store makes only its snapshot and manifests unreachable, a few small files: once a
# daily store's retention window is full, collecting after every sync was about a quarter of its
# requests in a bucket (CLIM-2181). A rollback, replacement or rewrite, which can free a great
# deal, is collected at once whatever this says.
EXPIRY_COLLECTION_INTERVAL = timedelta(days=7)

# When each store was last collected, by this process. Kept in memory: after a restart the first
# expiry collects, which costs one collection and saves a table.
_last_collected: dict[str, datetime] = {}


def collection_due_after_expiry(store_path: Path) -> bool:
    """Whether to collect *store_path* when its only change is expiry (`EXPIRY_COLLECTION_INTERVAL`)."""
    last = _last_collected.get(os.path.abspath(store_path))
    return last is None or datetime.now(UTC) - last >= EXPIRY_COLLECTION_INTERVAL


def defer_expiry_collection(store_path: Path) -> None:
    """Mark *store_path* pending for when its expiry collection falls due, after a sync skipped it.

    The periodic sweep then collects it even if no later sync does, as for a dataset whose syncs
    stop or find nothing new. What a replaced version kept is so freed at most
    `EXPIRY_COLLECTION_INTERVAL` after the version expires. A pending collection due sooner, such
    as a rollback's, is kept. Never raises.
    """
    last = _last_collected.get(os.path.abspath(store_path))
    if last is None:
        return  # not collected by this process, so the next expiry collects
    due = last + EXPIRY_COLLECTION_INTERVAL - GC_RETENTION  # the sweep collects GC_RETENTION after the mark
    try:
        marked = collection_markers.marked_at(dataset_of(store_path))
    except sqlite3.Error:
        logger.warning("Could not read the pending collection of '%s'", store_path, exc_info=True)
        return
    if marked is None or marked > due:
        mark_collection_pending(store_path, at=due)


def collect_unreachable_objects(repo: Any, store_path: Path) -> bool:
    """Delete the snapshots, manifests and chunks that no branch or tag reaches.

    A rolled-back ingest resets the write branch to where it was, so every period the attempt
    committed becomes unreachable, and Icechunk keeps it until collected: on the Norway
    instance a daily store held 44 GB of such data, two thirds of its size. Only unreachable
    objects are removed, so every version any branch or tag can reach is kept, and so is
    anything committed within :data:`GC_RETENTION`, which a pending collection frees later
    (see :func:`collect_pending_garbage`).

    Call with the store's write lock held. Never raises, and returns whether it ran; a failure
    leaves the objects for a later collection and must not mask the ingest's own outcome.
    """
    try:
        writer_lease.ensure_held()
        summary = repo.garbage_collect(datetime.now(UTC) - GC_RETENTION)
    except Exception:
        logger.warning("Could not collect unreachable objects in '%s'", store_path, exc_info=True)
        return False
    _last_collected[os.path.abspath(store_path)] = datetime.now(UTC)
    freed = int(getattr(summary, "bytes_deleted", 0) or 0)
    if freed:
        logger.info(
            "Collected %.1f MB of unreachable data from '%s' (%d snapshots)",
            freed / 1e6,
            store_path.parent.name,
            int(getattr(summary, "snapshots_deleted", 0) or 0),
        )
    return True


def dataset_of(store_path: Path) -> str:
    """The id of the raster dataset whose store is *store_path*."""
    return store_path.parent.name


def mark_collection_pending(store_path: Path, *, at: datetime | None = None) -> None:
    """Record that *store_path* holds unreachable objects too recent to collect yet.

    Kept in the state database, so the collection survives a restart and runs whether or not the
    dataset is ever synced again. A later rollback moves the time forward. A mark that cannot be
    written is logged, as the rollback it follows has happened: the objects then stay until a
    later rollback or replacement of the store marks it again.
    """
    try:
        collection_markers.mark(dataset_of(store_path), at)
    except sqlite3.Error:
        logger.warning("Could not mark a pending collection for '%s'", store_path, exc_info=True)


def _move_collection_after_writes(store_path: Path) -> None:
    """Move a pending collection of *store_path* to its newest update, when that is later than the marker.

    The newest update is the first entry of Icechunk's operations log, a commit, reset or branch
    change. Its time is written by GeoService, so it compares with the marker's on one clock; an
    object's last-modified time comes from the storage's clock, which on S3 is the bucket's.
    """
    marked = collection_markers.marked_at(dataset_of(store_path))
    if marked is None or not repository_exists(store_path):
        return
    newest = next(iter(open_repository(store_path).ops_log()), None)
    if newest is not None and newest.updated_at > marked:
        mark_collection_pending(store_path, at=newest.updated_at)


def collect_pending_garbage(store_path: Path) -> bool:
    """Run a collection marked pending for *store_path* once its retention window has passed.

    Call with the store's write lock held. Everything the marked rollback or replacement left
    unreachable was committed before the marker's time, so a collection at least
    :data:`GC_RETENTION` later frees all of it; the marker is then removed. Returns True when a
    collection ran, after which the caller measures the store again: a sync that only appended
    adds to the recorded size, which can run ahead of the store until a collection.
    """
    dataset_id = dataset_of(store_path)
    marked = collection_markers.marked_at(dataset_id)
    if marked is None or datetime.now(UTC) - marked < GC_RETENTION:
        return False
    if not repository_exists(store_path):
        collection_markers.clear(dataset_id)
        return False
    if not collect_unreachable_objects(open_or_create_repository(store_path), store_path):
        return False
    collection_markers.clear(dataset_id)
    return True


def clean_up_interrupted_ingests() -> list[Path]:
    """Clean up after every ingest a previous process left part way; return the stores it changed.

    Run by the writer at startup, so a store that is never ingested again is cleaned up too: a
    killed overwrite's branches, and what a killed pyramid build wrote. Nothing of the previous
    process is still writing, so a pending collection is moved to start after the store's newest
    write, which covers whatever it wrote after marking; a clean restart moves nothing. A store an
    ingest already holds is skipped.
    """
    changed: list[Path] = []
    for store_path in layout.raster_stores():
        lock = store_lock(store_path)
        if not lock.acquire(blocking=False):
            continue
        try:
            _move_collection_after_writes(store_path)
            if clean_up_interrupted_ingest(store_path):
                changed.append(store_path)
        finally:
            lock.release()
    return changed


def collect_pending_garbage_everywhere(on_collected: Callable[[Path], None] = lambda _: None) -> int:
    """Run every collection that is due, skipping a store an ingest holds; returns how many ran.

    Called at startup and periodically on a writable instance, which is what guarantees a
    failed attempt's data is freed even when it was the last ingest the store will see.
    *on_collected* is called with each collected store, under its lock.
    """
    collected = 0
    for dataset_id in collection_markers.pending():
        store_path = layout.raster_store(dataset_id)
        lock = store_lock(store_path)
        if not lock.acquire(blocking=False):
            continue  # an ingest is running; its own recovery or the next sweep collects
        try:
            if collect_pending_garbage(store_path):
                collected += 1
                on_collected(store_path)
        except Exception:
            logger.warning("Pending collection failed for '%s'", store_path, exc_info=True)
        finally:
            lock.release()
    return collected


def _expire_snapshots(repo: Any) -> set[str]:
    """Expire the snapshots older than the retention setting; every branch keeps its tip."""
    writer_lease.ensure_held()
    return set(repo.expire_snapshots(older_than=datetime.now(UTC) - api_config.get_snapshot_retention()))
