"""Sync check results and the clock's heartbeat, shared through the state database.

Only the process that runs the clock checks schedules, but every process sharing the data
directory reports their status: a public reader beside a private worker, or the
clock's own process after a restart. Results kept in that process's memory left the others
showing no runs at all (CLIM-1490), so the clock records each result here and every process
reads it back. The clock also records a heartbeat, which tells the others that a clock is
running somewhere, and so that the next check computed from a schedule's cron will happen.

The results are advisory: ones that cannot be read report none rather than failing the status,
and a result that cannot be written is logged and dropped rather than failing the check.
"""

from __future__ import annotations

import logging
import os
import socket
import sqlite3
from datetime import datetime, timedelta

from pydantic import BaseModel, Field, ValidationError

from open_geo_service.scheduler.dispatcher import CheckResult
from open_geo_service.shared.time import utc_now
from open_geo_service.state import db

logger = logging.getLogger(__name__)


class ClockBeat(BaseModel):
    """Which process runs the clock, the timezone its crons fire in, and when it last said so."""

    pid: int
    host: str
    # The clock's own ``scheduler.timezone``: another process may be configured with a different
    # one, and a cron read in the wrong zone gives a shifted next check. None in a beat written
    # before it was recorded.
    timezone: str | None = None
    beat_at: datetime = Field(default_factory=utc_now)

    def is_live(self, within: timedelta) -> bool:
        """Whether the beat is recent enough to trust that the clock still runs."""
        return utc_now() - self.beat_at <= within

    def is_this_process(self) -> bool:
        return self.pid == os.getpid() and self.host == socket.gethostname()


class SharedResults(BaseModel):
    """The last check of each schedule, by schedule id, and the clock's heartbeat."""

    results: dict[str, CheckResult] = Field(default_factory=dict)
    clock: ClockBeat | None = None


class SharedResultsStore:
    """The last check of each stored schedule and the clock's heartbeat, in the state database.

    A result is kept only while its schedule is stored, and is deleted with it.
    """

    def read(self) -> SharedResults:
        """The stored results and heartbeat; none when they cannot be read."""
        try:
            connection = db.connection()
            rows = connection.execute("SELECT record FROM schedule_results").fetchall()
            results = [CheckResult.model_validate_json(row[0]) for row in rows]
            beat = connection.execute("SELECT beat FROM schedule_clock").fetchone()
            clock = None if beat is None else ClockBeat.model_validate_json(beat[0])
        except (db.StateDatabaseUnavailable, sqlite3.Error, ValidationError) as exc:
            logger.warning("Schedule results could not be read; reporting none: %s", exc)
            return SharedResults()
        return SharedResults(results={result.schedule_id: result for result in results}, clock=clock)

    def record(self, result: CheckResult) -> None:
        """Keep one check's result as its schedule's last, while the schedule is stored."""
        with db.store_write() as connection:
            connection.execute(
                "INSERT INTO schedule_results SELECT dataset_id, ? FROM schedules WHERE dataset_id = ? "
                "ON CONFLICT (dataset_id) DO UPDATE SET record = excluded.record",
                (result.model_dump_json(), result.dataset_id),
            )

    def beat(self, timezone: str) -> None:
        """Record that this process runs the clock, in ``timezone``, now."""
        beat = ClockBeat(pid=os.getpid(), host=socket.gethostname(), timezone=timezone)
        with db.store_write() as connection:
            connection.execute(
                "INSERT INTO schedule_clock VALUES (1, ?) ON CONFLICT (id) DO UPDATE SET beat = excluded.beat",
                (beat.model_dump_json(),),
            )

    def stop_beating(self) -> None:
        """Clear the heartbeat if it is this process's, so others stop reporting a clock at once."""
        with db.store_write() as connection:
            row = connection.execute("SELECT beat FROM schedule_clock").fetchone()
            if row is not None and ClockBeat.model_validate_json(row[0]).is_this_process():
                connection.execute("DELETE FROM schedule_clock")
