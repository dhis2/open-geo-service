"""The writer lease in an S3 bucket, so one writer per instance holds across machines (CLIM-2062).

The lease is one object, `writer.json` beside `catalog/` under the bucket's prefix, which the
holder rewrites every :data:`RENEW_SECONDS` with a put that only succeeds while the object is
the one it last wrote (its ETag). A contender never reads a time from it: it watches the ETag
on its own clock, and takes the lease over only once the ETag has not changed for
:data:`EXPIRY_SECONDS`, so no decision compares two machines' clocks. A holder whose renewal is
refused has lost the lease to another writer; one that could not renew for
:data:`EXPIRY_SECONDS` minus :data:`MARGIN_SECONDS` may have. Either way it writes no more
(:meth:`S3Lease.check`).

What this cannot cover: a pause between that check and the write after it. A raster commit is
still guarded there by Icechunk's conditional commit; a record write is not, which the instance
guide names.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from collections.abc import Mapping
from typing import Any

import obstore
import obstore.exceptions
from obstore.store import S3Store

logger = logging.getLogger(__name__)

KEY = "writer.json"
EXPIRY_SECONDS = 60.0
"""How long a lease whose ETag does not change is taken to be held; then a contender takes it over."""
RENEW_SECONDS = 20.0
MARGIN_SECONDS = 10.0
"""How long before expiry a holder that could not renew stops writing."""
WATCH_SECONDS = 2.0
"""How often a contender looks at the ETag of a lease it found held."""


class LeaseRefusedError(RuntimeError):
    """The lease is held by another writer, or this one lost it."""


class S3Lease:
    """This process's hold on the writer lease in one bucket prefix."""

    def __init__(self, store: S3Store, holder: Mapping[str, object]) -> None:
        self._store = store
        self._holder = dict(holder)
        self._etag: str | None = None
        self._renewed = 0.0
        self._lost = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def acquire(self) -> None:
        """Take the lease, waiting until a lease left by a stopped writer expires; refused while another renews.

        Raises :class:`LeaseRefusedError` naming the holder when its lease changes while this
        process watches it.
        """
        try:
            self._put("create")
        except obstore.exceptions.AlreadyExistsError:
            self._take_over()
        self._thread = threading.Thread(target=self._renew_until_stopped, name="writer-lease", daemon=True)
        self._thread.start()

    def check(self) -> None:
        """Raise :class:`LeaseRefusedError` unless this process still holds the lease, and renewed it in time."""
        if self._lost:
            raise LeaseRefusedError("this process lost the writer lease to another writer")
        if time.monotonic() - self._renewed > EXPIRY_SECONDS - MARGIN_SECONDS:
            raise LeaseRefusedError(
                f"this process could not renew the writer lease for {EXPIRY_SECONDS - MARGIN_SECONDS:.0f} s, "
                "so another writer may have taken it"
            )

    def release(self) -> None:
        """Stop renewing and remove the lease, unless another writer took it."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=RENEW_SECONDS)
        if not self._lost:
            try:
                obstore.delete(self._store, KEY)
            except obstore.exceptions.BaseError:
                logger.warning("Could not remove the writer lease; the next writer takes it once it expires")

    def _take_over(self) -> None:
        etag, holder = self._read()
        logger.warning(
            "The writer lease is held by %s; waiting up to %.0f s to see whether it is still renewed",
            holder,
            EXPIRY_SECONDS,
        )
        unchanged_since = time.monotonic()
        while time.monotonic() - unchanged_since < EXPIRY_SECONDS:
            time.sleep(WATCH_SECONDS)
            current, holder = self._read()
            if current is None:  # released meanwhile
                self._put("create")
                return
            if current != etag:
                raise LeaseRefusedError(f"{holder} holds the writer lease and is renewing it")
        try:
            self._put({"e_tag": etag})
        except obstore.exceptions.PreconditionError as exc:
            raise LeaseRefusedError("another writer took the expired writer lease first") from exc
        logger.warning("Took over the writer lease of %s, which was not renewed for %.0f s", holder, EXPIRY_SECONDS)

    def _read(self) -> tuple[str | None, str]:
        try:
            result = obstore.get(self._store, KEY)
        except FileNotFoundError:
            return None, "nobody"
        etag = result.meta.get("e_tag")
        try:
            held = json.loads(bytes(result.bytes()))
            holder = f"{held['role']} (pid {held['pid']} on {held['host']}, since {held['since']})"
        except (ValueError, KeyError, TypeError):
            holder = "another process"
        return (str(etag) if etag else None), holder

    def _put(self, mode: Any) -> None:
        # A new nonce on every write: an ETag may be the content's hash, and a renewal must change it.
        body = json.dumps({**self._holder, "renewal": uuid.uuid4().hex}).encode()
        result = obstore.put(self._store, KEY, body, mode=mode)
        self._etag = result.get("e_tag")
        self._renewed = time.monotonic()

    def _renew_until_stopped(self) -> None:
        while not self._stop.wait(RENEW_SECONDS):
            try:
                self._put({"e_tag": self._etag})
            except obstore.exceptions.PreconditionError:
                self._lost = True
                logger.error("Lost the writer lease to another writer; this process writes no more")
                return
            except Exception:
                # Kept trying: `check` refuses writes once the lease could have expired.
                logger.warning("Could not renew the writer lease; trying again", exc_info=True)
