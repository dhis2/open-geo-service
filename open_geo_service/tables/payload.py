"""A rendered table payload: rows as a Parquet file, read back and written to the table store.

The pipeline table destination (`exports.table`) renders a workflow's result to this payload and
delivers it; a workflow run saved once (`tables.saves`) renders the same payload and writes it
here, with no pipeline. Both write through `tables.store.write_rows` and owe the same
`dataset.updated` event for the periods a write changed.
"""

from __future__ import annotations

import io
from collections.abc import Callable, Collection
from datetime import date, datetime
from typing import Any, Literal

from open_geo_service.ingestions.schemas import ArtifactProvenance, ArtifactRecord
from open_geo_service.jobs.models import JobEventDraft

NAME_KEY = b"dataset_name"
"""The payload's footer key for the dataset name, present when the write names the dataset."""
PERIODS_KEY = b"complete_periods"
"""The payload's footer key for the result's periods, which it holds in full: a stored row of one
it lacks is removed (`tables.store.write_rows`'s *complete_periods*)."""
PERIOD_TYPE_KEY = b"period_type"
"""The payload's footer key for the period type its rows were checked with, absent for a table with no period."""
SCHEMA_KEY = b"table_schema"
"""The payload's footer key for the declaration of the table schema its rows follow, as JSON."""


def payload_metadata(
    schema: dict[str, Any], period_type: str | None, name: str | None, periods: list[str]
) -> dict[bytes, bytes]:
    """The footer of a rendered payload, which `read_payload` reads back: the payload describes itself."""
    import json

    return {
        SCHEMA_KEY: json.dumps(schema).encode(),
        **({PERIOD_TYPE_KEY: period_type.encode()} if period_type else {}),
        **({NAME_KEY: name.encode()} if name else {}),
        PERIODS_KEY: json.dumps(periods).encode(),
    }


def read_payload(payload: bytes) -> tuple[Any, str | None, str | None, str | None, list[str]]:
    """The rows of a rendered payload, with the dataset name, period type, schema id and periods from its footer."""
    import json

    import pyarrow.parquet as pq

    table = pq.read_table(io.BytesIO(payload))
    metadata = table.schema.metadata or {}
    name, period_type, schema = metadata.get(NAME_KEY), metadata.get(PERIOD_TYPE_KEY), metadata.get(SCHEMA_KEY)
    periods = metadata.get(PERIODS_KEY)
    return (
        table.replace_schema_metadata(None),
        name.decode() if name else None,
        period_type.decode() if period_type else None,
        str(json.loads(schema)["id"]) if schema else None,
        json.loads(periods) if periods else [],
    )


def write_arguments(
    table: Any,
    name: str | None,
    period_type: str | None,
    schema: str | None,
    periods: list[str],
    *,
    execution: dict[str, Any] | None,
) -> dict[str, Any]:
    """What the table store's writer takes for a rendered payload's rows, with the version the run read.

    The store fills in the current collection version, refusing rows computed for another: the
    one the run read, else the one current when the payload was rendered.
    """
    collection_id = table.column("collection_id")[0].as_py()
    rendered_for = table.column("collection_version")[0].as_py()
    return {
        "dataset_id": table.column("dataset_id")[0].as_py(),
        "collection_id": collection_id,
        "rows": table.drop_columns(["written_at", "computed_at", "collection_version"]).to_pylist(),
        "schema": schema,
        "written_at": table.column("written_at")[0].as_py(),
        "dataset_name": name,
        "period_type": period_type,
        "complete_periods": periods,
        "collection_version": _version_read(execution, collection_id) or rendered_for,
        "computed_at": _computed_at(execution),
    }


def write_saved(
    payload: bytes,
    *,
    execution: dict[str, Any],
    provenance: ArtifactProvenance,
    replaces: Literal["table"] | tuple[datetime, datetime],
    note: Callable[[list[str]], None] | None = None,
) -> tuple[ArtifactRecord, list[JobEventDraft]]:
    """Write a rendered payload as a workflow run saved once (`tables.saves`), with no pipeline.

    *execution* is the run's execution evidence, which says what it read. *replaces* says which
    stored rows the payload replaces in full (`tables.store.write_rows`); when a later computation
    last computed any of them, it raises `tables.store.StaleWrite` and writes nothing. Returns
    the table's record and the `dataset.updated` event the write owes, as a delivery's, for the
    periods it changed: none for a table with no period.

    *note* is called with the changed periods (first days, ISO; none when no value changed) in
    the transaction that stores the rows, so a save job run again knows they committed and what
    it owes (`saved_events`). A write that stores nothing does not call it.
    """
    from open_geo_service.tables import store

    changed: list[str] = []

    def stored(periods: list[date] | None) -> None:
        changed.extend(day.isoformat() for day in periods or [])
        if note is not None:
            note(sorted(changed))

    record = store.write_rows(
        **write_arguments(*read_payload(payload), execution=execution),
        provenance=provenance,
        once=True,
        replaces=replaces,
        on_stale="refuse",
        on_stored=stored,
    )
    return record, _saved_events(record, changed)


def saved_events(dataset_id: str, changed: Collection[str]) -> list[JobEventDraft]:
    """The `dataset.updated` event a save owes for its committed *changed* periods (first days, ISO)."""
    from open_geo_service.tables import store

    record = store.latest_record(dataset_id)
    return _saved_events(record, changed) if record is not None else []


def update_event(record: ArtifactRecord, changes: list[tuple[str, str]], producer_job_id: str | None) -> JobEventDraft:
    """The `dataset.updated` event for a write that changed the rows of *changes*.

    See docs/automation/dataset-updates.md.

    *producer_job_id* is the job whose result the write stored. The record's own producer is the
    latest write's, which, for a recovered delivery, may be a later one's.
    """
    from open_geo_service.ingestions.processes import MERGE_EVENT_ACTION, dataset_update_event

    temporal = record.coverage.temporal
    return dataset_update_event(
        dataset_id=record.dataset_id,
        artifact_id=record.artifact_id,
        action=MERGE_EVENT_ACTION,
        changes=changes,
        coverage_start=temporal.start,
        coverage_end=temporal.end,
        producer_job_id=producer_job_id or (record.provenance.producer_job_id if record.provenance else None),
    )


def _saved_events(record: ArtifactRecord, changed: Collection[str]) -> list[JobEventDraft]:
    from open_geo_service.tables.periods import period_ranges

    if not changed:
        return []
    starts = sorted(date.fromisoformat(day) for day in changed)
    return [update_event(record, period_ranges(starts, record.period_type), None)]


def _computed_at(execution: dict[str, Any] | None) -> datetime | None:
    """When the run's attempt started, from its execution evidence; None when unknown."""
    started = (execution or {}).get("started_at")
    return datetime.fromisoformat(started) if isinstance(started, str) else None


def _version_read(execution: dict[str, Any] | None, collection_id: str) -> str | None:
    """The version of *collection_id* the run read, from its execution evidence; None when unknown."""
    sources = (execution or {}).get("sources", [])
    read = {
        source.get("created_at")
        for source in sources
        if isinstance(source, dict) and source.get("collection_id") == collection_id
    }
    read.discard(None)
    if len(read) > 1:
        raise ValueError(f"the job read {len(read)} versions of feature collection '{collection_id}'")
    return next(iter(read), None)
