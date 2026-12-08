"""Pipelines in the state database, one row each (docs/sqlite_for_operational_storage.md).

Every change is a read-modify-write in one write transaction, so a run hand-off on a job thread
and an edit in a request never write over each other. Callers pass a mutation, not a record they
read earlier.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import TypeVar

from open_geo_service.pipelines.schemas import EventCheckpoint, PipelineRecord, PipelineSpec, ValidationResult
from open_geo_service.shared.time import utc_now
from open_geo_service.state import db

_T = TypeVar("_T")


class StaleRevision(ValueError):
    """An edit was based on a revision that has since changed."""


def list_records() -> list[PipelineRecord]:
    """Every stored pipeline, by id."""
    rows = db.connection().execute("SELECT record FROM pipelines ORDER BY pipeline_id")
    return [PipelineRecord.model_validate_json(row[0]) for row in rows]


def get_record(pipeline_id: str) -> PipelineRecord | None:
    """One stored pipeline, or None."""
    return _read(db.connection(), pipeline_id)


def update_record(pipeline_id: str, mutation: Callable[[PipelineRecord], _T]) -> tuple[PipelineRecord, _T]:
    """Apply ``mutation`` to the current record and store the result, in one write transaction.

    The mutation edits the record in place and may raise to abort without writing; it must not
    wait on the network. Raises LookupError when the pipeline does not exist.
    """
    with db.store_write() as connection:
        record = _read(connection, pipeline_id)
        if record is None:
            raise LookupError(f"Unknown pipeline '{pipeline_id}'")
        result = mutation(record)
        record.updated_at = utc_now().isoformat()
        connection.execute(
            "UPDATE pipelines SET record = ? WHERE pipeline_id = ?", (record.model_dump_json(), pipeline_id)
        )
    return record, result


def create_record(spec: PipelineSpec, validation: ValidationResult | None = None) -> PipelineRecord:
    """Store a new pipeline with the validation it was saved on; an existing id is refused."""
    record = new_record(spec, validation)
    try:
        with db.store_write() as connection:
            connection.execute("INSERT INTO pipelines VALUES (?, ?)", (spec.id, record.model_dump_json()))
    except sqlite3.IntegrityError as exc:
        raise ValueError(f"A pipeline with id '{spec.id}' already exists") from exc
    return record


def new_record(spec: PipelineSpec, validation: ValidationResult | None = None) -> PipelineRecord:
    """The record a new pipeline is stored as: revision 1, automating from now when its spec says so."""
    now = utc_now().isoformat()
    if validation is not None:
        validation = validation.model_copy(update={"revision": 1})
    record = PipelineRecord(spec=spec, created_at=now, updated_at=now, validation=validation)
    if automates(spec):
        _start_automation(record, now)
    return record


def save_record(record: PipelineRecord) -> PipelineRecord:
    """Overwrite a record as a whole. Only for tests and migrations; requests use `update_record`."""
    with db.store_write() as connection:
        connection.execute(
            "INSERT INTO pipelines VALUES (?, ?) ON CONFLICT (pipeline_id) DO UPDATE SET record = excluded.record",
            (record.spec.id, record.model_dump_json()),
        )
    return record


def delete_record(pipeline_id: str) -> bool:
    """Remove a stored pipeline; True when something was removed."""
    with db.store_write() as connection:
        return connection.execute("DELETE FROM pipelines WHERE pipeline_id = ?", (pipeline_id,)).rowcount > 0


def install_validation(record: PipelineRecord, validation: ValidationResult, *, judged_revision: int) -> None:
    """Store a validation on the record, refusing one computed for a revision that has since changed.

    Validation runs outside the lock (it may contact the destination), so the record can move
    on meanwhile; installing the old verdict would publish an export for a spec it never saw.
    """
    if record.revision != judged_revision:
        raise StaleRevision(
            f"pipeline '{record.spec.id}' changed while it was being checked (revision {judged_revision} became "
            f"{record.revision}); check it again"
        )
    record.validation = validation.model_copy(update={"revision": record.revision})


def automates(spec: PipelineSpec) -> bool:
    """Whether dataset updates start runs of this pipeline by themselves."""
    return spec.delivery.policy == "on_update" and spec.delivery.mode != "paused"


def replace_spec(record: PipelineRecord, spec: PipelineSpec, *, expected_revision: int | None) -> None:
    """Swap the spec in place, refusing a stale edit and stamping when automation starts or stops."""
    if expected_revision is not None and expected_revision != record.revision:
        raise StaleRevision(
            f"pipeline '{record.spec.id}' changed since revision {expected_revision} was read (now "
            f"{record.revision}); reload it and apply the change again"
        )
    was, now = automates(record.spec), automates(spec)
    mode_changed = spec.delivery.mode != record.spec.delivery.mode
    bindings_changed = spec.workflow != record.spec.workflow or spec.destination != record.spec.destination
    if spec != record.spec:
        record.revision += 1
    record.spec = spec
    # A new boundary whenever automation starts, changes mode or changes what it computes:
    # updates from before going live are never delivered live, and updates that arrived for
    # other bindings are never run with the new ones.
    if now and (not was or mode_changed or bindings_changed):
        _start_automation(record, utc_now().isoformat())
    elif not now:
        record.automation_since = None
        record.events = EventCheckpoint(
            skipped=record.events.skipped,
            skipped_discarded=record.events.skipped_discarded,
            skipped_discarded_through=record.events.skipped_discarded_through,
        )


def _start_automation(record: PipelineRecord, since: str) -> None:
    """Start reacting to dataset updates from ``since``: nothing earlier is ever run by itself."""
    record.automation_since = since
    record.events = EventCheckpoint(
        through=since,
        skipped=record.events.skipped,
        skipped_discarded=record.events.skipped_discarded,
        skipped_discarded_through=record.events.skipped_discarded_through,
    )


def _read(connection: sqlite3.Connection, pipeline_id: str) -> PipelineRecord | None:
    row = connection.execute("SELECT record FROM pipelines WHERE pipeline_id = ?", (pipeline_id,)).fetchone()
    return None if row is None else PipelineRecord.model_validate_json(row[0])
