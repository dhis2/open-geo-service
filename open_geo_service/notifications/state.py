"""The webhook notifications' durable state (`notifications/webhook.py`): health, queue and decisions.

Kept in the state database, one row.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from open_geo_service.state import db


class Health(BaseModel):
    """The last transition queued for one automation."""

    failed: bool
    """Whether the last notification queued for the automation says it is failing."""
    event_id: str
    time: datetime


class Queued(BaseModel):
    """One notification waiting to be posted, with its retries and the sender that claimed it."""

    event_id: str
    source: str
    payload: dict[str, Any]
    attempts: int = 0
    next_attempt_at: datetime
    claimed_until: datetime | None = None
    claim_id: str | None = None


class State(BaseModel):
    """Every automation's health, the queue of notifications, and the transitions already decided."""

    since: datetime
    health: dict[str, Health] = Field(default_factory=dict)
    queue: list[Queued] = Field(default_factory=list)
    decided: set[str] = Field(default_factory=set)
    abandoned: dict[str, str] = Field(default_factory=dict)
    """Per automation, the failure given up on, whose ending must not be posted either."""


def exists() -> bool:
    """Whether any state is stored: none before the first event is decided."""
    return db.connection().execute("SELECT 1 FROM notification_state").fetchone() is not None


@contextmanager
def editing(since: datetime) -> Generator[State]:
    """The stored state to change in place, written back in one transaction when it changed.

    A new state counting events from *since* when there is none yet, which is written even
    unchanged. The block must not wait on the network: post a claimed notification after it.
    """
    with db.store_write() as connection:
        row = connection.execute("SELECT state FROM notification_state").fetchone()
        state = State(since=since) if row is None else State.model_validate_json(row[0])
        before = None if row is None else state.model_dump_json()
        yield state
        if (after := state.model_dump_json()) != before:
            connection.execute(
                "INSERT INTO notification_state VALUES (1, ?) ON CONFLICT (id) DO UPDATE SET state = excluded.state",
                (after,),
            )
