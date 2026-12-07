"""Delivery reservations in the state database, one row per idempotency key, written with the delivery's job."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from typing import cast

from open_geo_service.state import db

# Within one process is enough: the writer lease keeps every other process from writing.
_submission = threading.Lock()


@contextmanager
def submission_lock() -> Generator[None]:
    """Serialize a submission's lookup, verification, and the write of its job and reservation, in the writer.

    A lock as well as the write's transaction: the source is verified between the lookup and the write.
    """
    with _submission:
        yield


def find_delivery(idempotency_key: str) -> dict[str, object] | None:
    """Return the reservation for one idempotency key, or None."""
    row = (
        db.connection()
        .execute("SELECT record FROM delivery_reservations WHERE idempotency_key = ?", (idempotency_key,))
        .fetchone()
    )
    return None if row is None else cast(dict[str, object], json.loads(row[0]))


def reservation(
    idempotency_key: str,
    *,
    delivery_job_id: str,
    export_id: str,
    source_job_id: str,
    dry_run: bool,
    fingerprint: str,
) -> Callable[[sqlite3.Connection], None]:
    """The write of one delivery reservation, for the transaction that creates its job; refuses a duplicate key."""
    record = {
        "delivery_job_id": delivery_job_id,
        "export_id": export_id,
        "source_job_id": source_job_id,
        "dry_run": dry_run,
        "fingerprint": fingerprint,
    }

    def write(connection: sqlite3.Connection) -> None:
        try:
            connection.execute(
                "INSERT INTO delivery_reservations VALUES (?, ?, ?)",
                (idempotency_key, delivery_job_id, json.dumps(record)),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError("Delivery reservation already exists") from exc

    return write
