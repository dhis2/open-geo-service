"""The state database: how it is opened, written and laid out.

The writer opens it read-write and runs the schema steps; a reader on the same machine
opens it read-only and creates nothing but SQLite's own `-wal` and `-shm` files. A connection
belongs to one thread, and a write is one short `BEGIN IMMEDIATE` transaction with no network or
compute work inside it.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from open_geo_service import config as api_config
from open_geo_service.storage import writer_lease

DATABASE_NAME = "state.sqlite3"
BUSY_TIMEOUT_SECONDS = 5.0
"""How long a connection waits for another's write before it gives up."""


class StateDatabaseUnavailable(RuntimeError):
    """A reader cannot read the database: not set up, of another schema, or without its WAL files.

    The message names the database's path, for the log; *reason* says the same without it, for a response.
    """

    def __init__(self, path: Path, reason: str) -> None:
        super().__init__(f"{path} {reason}")
        self.reason = f"The state database {reason}"


class StateDatabaseTooNew(RuntimeError):
    """The database was written by a newer release, whose schema this release would misread."""


# The raster repositories renamed to data.icechunk (storage/store_rename.py), in every record naming one.
RENAME_STORE_PATHS = tuple(
    f"UPDATE {table} SET record = renamed_store_paths(record) WHERE record LIKE '%.icechunk%'"
    for table in ("records", "jobs", "openeo_jobs")
)

# Each step is the statements that take the schema from the version before it to its own,
# applied by `upgrade` in the transaction that sets `PRAGMA user_version`. A table keeps the
# record as its model stores it today (`record`), and copies out the columns queries need.
# `seq` keeps the order the files listed their entries in, which some listings show.
SCHEMA_STEPS: tuple[tuple[str, ...], ...] = (
    (
        "CREATE TABLE records (artifact_id TEXT PRIMARY KEY, seq INTEGER NOT NULL UNIQUE, "
        "dataset_id TEXT NOT NULL, published INTEGER NOT NULL, created_at TEXT NOT NULL, record TEXT NOT NULL) STRICT",
        "CREATE INDEX records_by_dataset ON records (dataset_id, seq)",
        "CREATE INDEX records_by_created ON records (created_at)",
        "CREATE TABLE dataset_access (dataset_id TEXT PRIMARY KEY, policy TEXT NOT NULL) STRICT",
        "CREATE TABLE jobs (job_id TEXT PRIMARY KEY, seq INTEGER NOT NULL UNIQUE, status TEXT NOT NULL, "
        "created_at TEXT NOT NULL, record TEXT NOT NULL) STRICT",
        "CREATE INDEX jobs_by_status ON jobs (status, created_at)",
        "CREATE INDEX jobs_by_created ON jobs (created_at)",
        "CREATE TABLE openeo_jobs (job_id TEXT PRIMARY KEY, seq INTEGER NOT NULL UNIQUE, owner TEXT, "
        "status TEXT NOT NULL, created_at TEXT NOT NULL, record TEXT NOT NULL) STRICT",
        "CREATE INDEX openeo_jobs_by_owner ON openeo_jobs (owner, created_at)",
        "CREATE INDEX openeo_jobs_by_status ON openeo_jobs (status, created_at)",
        "CREATE TABLE pipelines (pipeline_id TEXT PRIMARY KEY, record TEXT NOT NULL) STRICT",
        "CREATE TABLE process_graphs (process_graph_id TEXT PRIMARY KEY, seq INTEGER NOT NULL UNIQUE, owner TEXT, "
        "record TEXT NOT NULL) STRICT",
        "CREATE INDEX process_graphs_by_owner ON process_graphs (owner)",
        "CREATE TABLE schedules (dataset_id TEXT PRIMARY KEY, record TEXT NOT NULL) STRICT",
        # A schedule's last result goes with it.
        "CREATE TABLE schedule_results (dataset_id TEXT PRIMARY KEY "
        "REFERENCES schedules (dataset_id) ON DELETE CASCADE, record TEXT NOT NULL) STRICT",
        "CREATE TABLE schedule_clock (id INTEGER PRIMARY KEY CHECK (id = 1), beat TEXT NOT NULL) STRICT",
        "CREATE TABLE notification_state (id INTEGER PRIMARY KEY CHECK (id = 1), state TEXT NOT NULL) STRICT",
        # One job per reservation, written in one transaction.
        "CREATE TABLE delivery_reservations (idempotency_key TEXT PRIMARY KEY, delivery_job_id TEXT NOT NULL UNIQUE "
        "REFERENCES jobs (job_id), record TEXT NOT NULL) STRICT",
        "CREATE TABLE gc_pending (dataset_id TEXT PRIMARY KEY, marked_at TEXT NOT NULL) STRICT",
        "CREATE TABLE state_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) STRICT",
    ),
    RENAME_STORE_PATHS,
    # A dataset being deleted (`ingestions/deletion.py`): its files may still be there, its records are not.
    ("CREATE TABLE dataset_deletions (dataset_id TEXT PRIMARY KEY, requested_at TEXT NOT NULL) STRICT",),
)
SCHEMA_VERSION = len(SCHEMA_STEPS)


def database_path(data_root: Path) -> Path:
    """Where the state database of the instance at *data_root* lives."""
    return data_root / DATABASE_NAME


def connect(path: Path) -> sqlite3.Connection:
    """A read-write connection for this thread, creating the database file if it is missing.

    Transactions are explicit (`write_transaction`); every statement outside one commits on its own.
    """
    connection = sqlite3.connect(path, timeout=BUSY_TIMEOUT_SECONDS, isolation_level=None)
    connection.execute("PRAGMA journal_mode=WAL")
    # FULL, not NORMAL: in WAL, NORMAL can lose the last commits on a power cut after they returned,
    # and some have effects outside the database, such as a delivery posted to DHIS2.
    connection.execute("PRAGMA synchronous=FULL")
    connection.execute("PRAGMA foreign_keys=ON")  # off by default, per connection
    return connection


_local = threading.local()


def connection() -> sqlite3.Connection:
    """This thread's connection to the configured instance's database, opened on first use.

    Read-write in the writer, read-only on a reader (`role: reader`). The database is set up by
    whoever takes the writer lease (`migrate.prepare`): the writer when it starts, or a script on
    its first write (`store_write`). A read never takes the lease, so a script that only reads does
    not keep the writer from starting; before the database is set up, it raises
    :class:`StateDatabaseUnavailable`.
    """
    key = (api_config.get_data_root(), api_config.is_reader())
    opened: tuple[tuple[Path, bool], sqlite3.Connection] | None = getattr(_local, "opened", None)
    if opened is not None and opened[0] == key:
        return opened[1]
    if opened is not None:
        opened[1].close()  # the configured instance changed, as between tests
        _local.opened = None
    path = database_path(key[0])
    connection = connect_read_only(path) if key[1] else _connect_writer(path)
    _local.opened = (key, connection)
    return connection


def _connect_writer(path: Path) -> sqlite3.Connection:
    """A read-write connection to a database at this release's version."""
    if not path.exists():
        raise StateDatabaseUnavailable(
            path,
            "does not exist yet: the writer creates it when it starts, and a script on its first write. "
            "If the writer has started, the database went missing: restart it, which says how to recover",
        )
    connection = connect(path)
    if (version := schema_version(connection)) != SCHEMA_VERSION:
        connection.close()
        raise StateDatabaseUnavailable(path, f"is at schema version {version}, not {SCHEMA_VERSION}")
    return connection


def _forget_after_fork() -> None:
    """Start a forked child with no connections: a SQLite connection must not cross a fork."""
    global _local
    _local = threading.local()


if hasattr(os, "register_at_fork"):  # not on Windows, which has no fork
    os.register_at_fork(after_in_child=_forget_after_fork)


def connect_read_only(path: Path) -> sqlite3.Connection:
    """A read-only connection for this thread, for a server that does not write.

    Raises :class:`StateDatabaseUnavailable` when the writer has not set the database up yet, when
    its schema is not the one this release reads (the writer upgrades it on its start), or when
    SQLite cannot make the `-wal` and `-shm` files it needs, as on a read-only mount while the writer
    is stopped.
    """
    if not path.exists():
        raise StateDatabaseUnavailable(path, "does not exist yet: the writer creates it on its first start")
    try:
        connection = sqlite3.connect(
            f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=BUSY_TIMEOUT_SECONDS, isolation_level=None
        )
        version = schema_version(connection)
    except sqlite3.OperationalError as exc:
        raise StateDatabaseUnavailable(
            path,
            f"cannot be read: {exc}. A reader needs the writer running, or write access to the "
            "database's folder for SQLite's -wal and -shm files",
        ) from exc
    if version != SCHEMA_VERSION:
        connection.close()
        state = "not set up yet" if version == 0 else f"at schema version {version}"
        raise StateDatabaseUnavailable(
            path, f"is {state}, and this release reads version {SCHEMA_VERSION}: start the writer of this release"
        )
    return connection


@contextmanager
def write_transaction(connection: sqlite3.Connection) -> Generator[sqlite3.Connection]:
    """One write: `BEGIN IMMEDIATE`, then a commit, or a rollback when the block raises."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    connection.execute("COMMIT")


@contextmanager
def store_write() -> Generator[sqlite3.Connection]:
    """One store write on this thread's connection, committed only while this process holds the writer lease.

    The lease is taken if need be before waiting for SQLite's write lock, and checked again just
    before the commit, as the JSON stores check it before and after their lock, so a writer that
    has stopped holding it commits nothing. Inside another store write on this thread, it joins
    that one: its changes commit with the outer write's, or not at all, and one that raises undoes
    its own even when the outer write catches the error and goes on. Within a write the lease is
    only checked, never taken, and against the instance the write opened (`writer_lease.require_held`).
    """
    outer = _open_write()
    if outer is not None:
        data_root, opened = outer
        writer_lease.require_held(data_root)
        opened.execute("SAVEPOINT store_write")
        try:
            yield opened
        except BaseException:
            opened.execute("ROLLBACK TO store_write")
            raise
        finally:
            opened.execute("RELEASE store_write")
        return
    # The instance this write opens, which the configuration may no longer name by its commit.
    data_root = api_config.get_data_root()
    writer_lease.ensure_held()  # before opening: taking the lease sets the database up
    with write_transaction(connection()) as opened:
        yield opened
        writer_lease.require_held(data_root)


def _open_write() -> tuple[Path, sqlite3.Connection] | None:
    """The data folder and connection of this thread's open write, without opening one."""
    opened: tuple[tuple[Path, bool], sqlite3.Connection] | None = getattr(_local, "opened", None)
    if opened is None or not opened[1].in_transaction:
        return None
    return opened[0][0], opened[1]


def bump_version(connection: sqlite3.Connection, key: str) -> None:
    """Change the version named *key* in `state_meta`, in the write transaction that changed what it versions."""
    connection.execute(
        "INSERT INTO state_meta VALUES (?, '1') ON CONFLICT (key) DO UPDATE SET value = CAST(value AS INTEGER) + 1",
        (key,),
    )


def version(key: str) -> str:
    """The version named *key*: a token that changes with every write of what it versions, by any process.

    For a cache, which a file store keyed on the file's modification time; "0" before the first write.
    """
    row = connection().execute("SELECT value FROM state_meta WHERE key = ?", (key,)).fetchone()
    return "0" if row is None else str(row[0])


def schema_version(connection: sqlite3.Connection) -> int:
    """The schema version, `PRAGMA user_version`: 0 for a database the writer has not set up."""
    return int(connection.execute("PRAGMA user_version").fetchone()[0])


def upgrade(connection: sqlite3.Connection) -> None:
    """Apply the schema steps past the database's version. Call inside `write_transaction`.

    Raises :class:`StateDatabaseTooNew`, changing nothing, for a database a newer release wrote.
    """
    current = schema_version(connection)
    if current > SCHEMA_VERSION:
        raise StateDatabaseTooNew(
            f"The state database is at schema version {current}, written by a newer release, and this "
            f"release knows up to version {SCHEMA_VERSION}: run the newer release, or restore a backup taken before it"
        )
    _register_functions(connection)
    for version in range(current, SCHEMA_VERSION):
        for statement in SCHEMA_STEPS[version]:
            connection.execute(statement)
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def rename_store_paths(connection: sqlite3.Connection) -> None:
    """Apply step 2 again, to records imported from the files the database replaces. Call inside `write_transaction`."""
    _register_functions(connection)
    for statement in RENAME_STORE_PATHS:
        connection.execute(statement)


def _register_functions(connection: sqlite3.Connection) -> None:
    """The Python functions the schema steps call."""
    from open_geo_service.storage.store_rename import renamed_paths

    connection.create_function("renamed_store_paths", 1, renamed_paths, deterministic=True)


def utc_text(value: datetime) -> str:
    """*value* as UTC text of fixed precision, so timestamps in an indexed column sort as text.

    A naive value is taken as UTC, as the stores write them.
    """
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return aware.replace(tzinfo=None).isoformat(timespec="microseconds") + "Z"
