"""Exclusive locks held through a stable sibling lock file."""

import time
from collections.abc import Generator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any

import portalocker

from open_geo_service.storage import writer_lease

LOCK_RETRY_SECONDS = 0.05


def lock_exclusive(handle: Any) -> None:
    """Lock the open file ``handle`` exclusively, waiting however long another holder keeps it.

    portalocker's blocking lock gives up after about 9 seconds on Windows, where the C runtime
    tries ``LK_LOCK`` ten times a second apart, so this retries the non-blocking lock instead.
    """
    while True:
        try:
            portalocker.lock(handle, portalocker.LOCK_EX | portalocker.LOCK_NB)
            return
        except portalocker.exceptions.AlreadyLocked:
            time.sleep(LOCK_RETRY_SECONDS)


@contextmanager
def index_lock(path: Path) -> Generator[None]:
    """Lock before opening the index; replacement must not replace the lock inode.

    For writes only. Raises `WriterLeaseHeld` before creating or waiting on the lock when this
    process may not write to the instance (`writer_lease.py`), and again once it holds the lock:
    a writer that stopped meanwhile has taken its records' digest under this lock, which a write
    landing after it would make wrong.
    """
    writer_lease.ensure_held()
    with exclusive_lock(path):
        writer_lease.ensure_held()
        yield


@contextmanager
def exclusive_lock(path: Path) -> Generator[None]:
    """The lock of the index at *path*, with no writer lease check, as for reading it whole."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_suffix(path.suffix + ".lock"), "a", encoding="utf-8") as handle:
        lock_exclusive(handle)
        try:
            yield
        finally:
            portalocker.unlock(handle)


class AlreadyLocked(Exception):
    """Raised by :func:`try_index_lock` when the lock is already held."""


@contextmanager
def try_index_lock(path: Path) -> Generator[None]:
    """Acquire the index lock without blocking; raise ``AlreadyLocked`` if held.

    Checks the writer lease first, as :func:`index_lock` does.
    """
    writer_lease.ensure_held()
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = portalocker.Lock(
        path.with_suffix(path.suffix + ".lock"),
        timeout=0,
        flags=portalocker.LOCK_EX | portalocker.LOCK_NB,
    )
    try:
        lock.acquire()
    except portalocker.exceptions.LockException as exc:
        raise AlreadyLocked(str(path)) from exc
    try:
        yield
    finally:
        lock.release()


@contextmanager
def execution_lease(path: Path) -> Generator[bool]:
    """Hold an exclusive execution lease for the block; yield whether it was won.

    A job may execute in at most one process at a time. The lease is a file lock, so the
    operating system releases it when its process exits, and a crash never leaves a job
    leased. A lost lease is reported by yielding False rather than raising, so the caller
    decides what not running the job means.
    """
    with ExitStack() as stack:
        try:
            stack.enter_context(try_index_lock(path))
        except AlreadyLocked:
            yield False
            return
        yield True
