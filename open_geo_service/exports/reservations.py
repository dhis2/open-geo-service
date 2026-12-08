"""Delivery reservations in the state database, one row per idempotency key, written with the delivery's job."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Generator
from contextlib import contextmanager
from typing import cast

from open_geo_service.jobs import store
from open_geo_service.jobs.models import JobRecord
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


def create_delivery_job(
    record: JobRecord, idempotency_key: str, *, export_id: str, source_job_id: str, dry_run: bool
) -> None:
    """Store a delivery's job and its reservation in one transaction: both, or neither.

    Raises ValueError when the key is already reserved or the job id is taken.
    """
    reserved = {
        "delivery_job_id": record.job_id,
        "export_id": export_id,
        "source_job_id": source_job_id,
        "dry_run": dry_run,
    }
    with db.store_write() as connection:
        store.insert_job_record(connection, record)
        try:
            connection.execute(
                "INSERT INTO delivery_reservations VALUES (?, ?, ?)",
                (idempotency_key, record.job_id, json.dumps(reserved)),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError("Delivery reservation already exists") from exc
