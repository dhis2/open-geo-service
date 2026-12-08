"""Operator-managed sync schedules in the state database, one row per dataset (docs/sqlite_for_operational_storage.md).

Keyed by dataset id, by the one-schedule-per-dataset rule. A schedule's last result is deleted
with it (`scheduler/results.py`).
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime
from hashlib import blake2b

from pydantic import ConfigDict, Field, ValidationError

from open_geo_service.scheduler.config import DatasetSyncSchedule
from open_geo_service.shared.time import utc_now
from open_geo_service.state import db

logger = logging.getLogger(__name__)


class StoredSchedule(DatasetSyncSchedule):
    """A sync schedule an operator saved, with its pause switch and its history."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class ScheduleStoreUnreadable(Exception):
    """A stored schedule cannot be parsed; nothing stored is trusted until fixed."""


def store_stamp() -> str | None:
    """A content token for the stored schedules, or None when there are none."""
    rows = db.connection().execute("SELECT dataset_id, record FROM schedules ORDER BY dataset_id").fetchall()
    if not rows:
        return None
    return blake2b(json.dumps(rows).encode(), digest_size=16).hexdigest()


def list_schedules() -> list[StoredSchedule]:
    """Every stored schedule, by dataset id. Raises :class:`ScheduleStoreUnreadable` for one that cannot be read."""
    rows = db.connection().execute("SELECT dataset_id, record FROM schedules ORDER BY dataset_id")
    return [_decode(dataset_id, record) for dataset_id, record in rows]


def get_schedule(dataset_id: str) -> StoredSchedule | None:
    """One stored schedule, or None."""
    row = db.connection().execute("SELECT record FROM schedules WHERE dataset_id = ?", (dataset_id,)).fetchone()
    return None if row is None else _decode(dataset_id, row[0])


def save_schedule(schedule: StoredSchedule, *, create: bool) -> StoredSchedule:
    """Create or replace one stored schedule.

    ``create`` refuses an existing dataset id, so two operators adding the same dataset at
    once cannot both believe they created it; an update refuses a missing one.
    """
    with db.store_write() as connection:
        row = connection.execute("SELECT record FROM schedules WHERE dataset_id = ?", (schedule.dataset_id,)).fetchone()
        existing = None if row is None else _decode(schedule.dataset_id, row[0])
        if create and existing is not None:
            raise ValueError(f"A schedule for dataset '{schedule.dataset_id}' already exists")
        if not create and existing is None:
            raise ValueError(f"No stored schedule for dataset '{schedule.dataset_id}'")
        stamped = schedule.model_copy(
            update={
                "created_at": existing.created_at if existing is not None else schedule.created_at,
                "updated_at": utc_now(),
            }
        )
        _put(connection, stamped)
    return stamped


def set_enabled(dataset_id: str, enabled: bool) -> StoredSchedule:
    """Pause or resume one stored schedule."""
    with db.store_write() as connection:
        row = connection.execute("SELECT record FROM schedules WHERE dataset_id = ?", (dataset_id,)).fetchone()
        if row is None:
            raise ValueError(f"No stored schedule for dataset '{dataset_id}'")
        existing = _decode(dataset_id, row[0])
        if existing.enabled == enabled:
            return existing
        updated = existing.model_copy(update={"enabled": enabled, "updated_at": utc_now()})
        _put(connection, updated)
    return updated


def delete_schedule(dataset_id: str) -> bool:
    """Remove one stored schedule and its last result; True when something was removed."""
    with db.store_write() as connection:
        return connection.execute("DELETE FROM schedules WHERE dataset_id = ?", (dataset_id,)).rowcount > 0


def _put(connection: sqlite3.Connection, schedule: StoredSchedule) -> None:
    connection.execute(
        "INSERT INTO schedules VALUES (?, ?) ON CONFLICT (dataset_id) DO UPDATE SET record = excluded.record",
        (schedule.dataset_id, json.dumps(schedule.model_dump(mode="json"))),
    )


def _decode(dataset_id: str, text: str) -> StoredSchedule:
    try:
        return StoredSchedule.model_validate_json(text)
    except ValidationError as exc:
        raise ScheduleStoreUnreadable(f"the stored schedule for {dataset_id!r} is invalid: {exc}") from exc
