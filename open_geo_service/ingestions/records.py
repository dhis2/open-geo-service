"""Artifact records in the state database, one row each (docs/reference/operational-state.md).

`load_records`, the indexed lookups `dataset_records` and `load_record`, and `mutate_records`,
which hands a mutation the whole list. Only the rows the mutation changed are written, and each
row's `seq` follows the list's order. The catalog rewrite after a write stays with the caller
(`ingestions/services.py`).

A record is stored with its paths relative to the data root.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable, Iterator
from typing import Any, TypeVar

from pydantic import ValidationError

from open_geo_service.ingestions.artifact_paths import decode_record_paths, encode_record_paths
from open_geo_service.ingestions.schemas import ArtifactRecord, PublicationStatus
from open_geo_service.publications.services import managed_dataset_id_for
from open_geo_service.state import db
from open_geo_service.storage import layout

_T = TypeVar("_T")


def decode_record(item: dict[str, object]) -> ArtifactRecord:
    """Rebuild a record from its stored form, applying schema and path migrations."""
    return ArtifactRecord.model_validate(decode_record_paths(_upgrade_legacy_record(item)))


def encode_record(record: ArtifactRecord) -> dict[str, Any]:
    """The record as stored, with store paths in their data-root-relative form."""
    return encode_record_paths(record.model_dump(mode="json"))


def columns(record: ArtifactRecord) -> tuple[str, str, int, str]:
    """The columns copied out of a record for queries: its id, dataset, whether published, and when created."""
    return (
        record.artifact_id,
        managed_dataset_id_for(record),
        int(record.publication.status == PublicationStatus.PUBLISHED),
        db.utc_text(record.created_at),
    )


class DatasetBeingDeleted(ValueError):
    """A record refused for a dataset whose delete has not finished (`ingestions/deletion.py`)."""


class DatasetIdTaken(ValueError):
    """A dataset id refused: a dataset of another kind holds it, and one id is one dataset."""


_KIND_NAMES = {
    layout.Kind.RASTER: "raster dataset",
    layout.Kind.VECTOR: "feature collection",
    layout.Kind.TABLE: "table dataset",
}


def require_free_id(dataset_id: str, kind: layout.Kind) -> None:
    """Refuse *dataset_id* for a dataset of *kind* while a dataset of another kind holds it.

    The record write enforces the rule. Each write path also asks before it writes any file, so a
    refused write leaves nothing behind in the data folder or the dataset templates.
    """
    _require_free_id(db.connection(), dataset_id, kind)


def _require_free_id(connection: sqlite3.Connection, dataset_id: str, kind: layout.Kind) -> None:
    query = "SELECT DISTINCT json_extract(record, '$.format') FROM records WHERE dataset_id = ?"
    held = {layout.kind_of(str(stored_as)) for (stored_as,) in connection.execute(query, (dataset_id,))} - {kind}
    if held:
        raise DatasetIdTaken(f"dataset id '{dataset_id}' is held by a {_KIND_NAMES[held.pop()]}; choose another id")


def load_records() -> list[ArtifactRecord]:
    """The stored records, in the order they were stored."""
    rows = db.connection().execute("SELECT artifact_id, record FROM records ORDER BY seq").fetchall()
    return [_decode(artifact_id, text) for artifact_id, text in rows]


def dataset_records(dataset_id: str) -> list[ArtifactRecord]:
    """The stored records of one dataset, in the order they were stored, by an indexed query."""
    rows = (
        db.connection()
        .execute("SELECT artifact_id, record FROM records WHERE dataset_id = ? ORDER BY seq", (dataset_id,))
        .fetchall()
    )
    return [_decode(artifact_id, text) for artifact_id, text in rows]


_NEWEST_FIRST = "ORDER BY created_at DESC, seq"


def published_newest_first(dataset_id: str) -> Iterator[ArtifactRecord]:
    """One dataset's published records, newest first, the first stored first of those created at once.

    The one ordering every lookup of a dataset's newest published record follows. The newest is
    read on its own: a caller that stops there, as a store route does on every request, reads and
    decodes no other.
    """
    published = "SELECT artifact_id, record FROM records WHERE dataset_id = ? AND published = 1"
    newest = db.connection().execute(f"{published} {_NEWEST_FIRST} LIMIT 1", (dataset_id,)).fetchone()
    if newest is None:
        return
    yield _decode(*newest)
    # The rest by excluding the newest, not by position, so a write between the two reads skips no other.
    rest = db.connection().execute(f"{published} AND artifact_id != ? {_NEWEST_FIRST}", (dataset_id, newest[0]))
    for artifact_id, text in rest.fetchall():
        yield _decode(artifact_id, text)


def published_dataset_ids() -> list[str]:
    """The datasets with a published record, sorted."""
    query = "SELECT DISTINCT dataset_id FROM records WHERE published = 1 ORDER BY dataset_id"
    return [dataset_id for (dataset_id,) in db.connection().execute(query)]


def load_record(artifact_id: str) -> ArtifactRecord | None:
    """The stored record with *artifact_id*, or None."""
    row = db.connection().execute("SELECT record FROM records WHERE artifact_id = ?", (artifact_id,)).fetchone()
    return _decode(artifact_id, row[0]) if row else None


def mutate_records(mutation: Callable[[list[ArtifactRecord]], _T]) -> _T:
    """Apply *mutation* to the stored list and store the result, in one write transaction.

    *mutation* may change, add, remove and move records. It runs inside the transaction, so it
    must not wait on the network or compute.
    """
    with db.store_write() as connection:
        rows = connection.execute("SELECT artifact_id, seq, record FROM records ORDER BY seq").fetchall()
        stored = {artifact_id: (seq, text) for artifact_id, seq, text in rows}
        records = [_decode(artifact_id, text) for artifact_id, _, text in rows]
        result = mutation(records)
        _write(connection, stored, records)
    return result


def records_digest() -> str:
    """A digest of the records and access policies, handed to the next writer by the lease in a bucket.

    Read under the write lock, so a write that passed its last lease check commits first; the lease
    refuses writes before it takes the digest, so none commits after. The policies are in it, as a
    writer with other policies would publish the catalog without their restriction marks.
    """
    with db.write_transaction(db.connection()) as connection:
        records = [json.loads(row[0]) for row in connection.execute("SELECT record FROM records ORDER BY seq")]
        policies = {
            dataset_id: json.loads(policy)
            for dataset_id, policy in connection.execute("SELECT dataset_id, policy FROM dataset_access")
        }
    return _digest(records, policies)


def _digest(records: list[object], policies: dict[str, object]) -> str:
    canonical = json.dumps([records, policies], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _write(connection: sqlite3.Connection, stored: dict[str, tuple[int, str]], records: list[ArtifactRecord]) -> None:
    """Write the rows *records* changed from *stored*.

    A record keeps its `seq` while it stays after the one before it; one added or moved takes the
    next number past every row, so `seq` order is the list's order.
    """
    kept = {record.artifact_id for record in records}
    if len(kept) != len(records):
        raise ValueError("two records with the same artifact id")
    removed = [(artifact_id,) for artifact_id in stored if artifact_id not in kept]
    connection.executemany("DELETE FROM records WHERE artifact_id = ?", removed)
    next_seq = max((seq for seq, _ in stored.values()), default=-1) + 1
    previous = -1
    for record in records:
        text = json.dumps(encode_record(record))
        seq, old_text = stored.get(record.artifact_id, (None, None))
        if seq is None or seq < previous:
            seq, next_seq = next_seq, next_seq + 1
        elif text == old_text:
            previous = seq
            continue
        previous = seq
        artifact_id, dataset_id, published, created_at = columns(record)
        if record.artifact_id not in stored:
            if _being_deleted(connection, dataset_id):
                raise DatasetBeingDeleted(
                    f"Dataset '{dataset_id}' is being deleted; try again once the delete finishes"
                )
            _require_free_id(connection, dataset_id, layout.kind_of(record.format))
        connection.execute(
            "INSERT INTO records VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (artifact_id) DO UPDATE SET "
            "seq = excluded.seq, dataset_id = excluded.dataset_id, published = excluded.published, "
            "created_at = excluded.created_at, record = excluded.record",
            (artifact_id, seq, dataset_id, published, created_at, text),
        )


def _being_deleted(connection: sqlite3.Connection, dataset_id: str) -> bool:
    found = connection.execute("SELECT 1 FROM dataset_deletions WHERE dataset_id = ?", (dataset_id,)).fetchone()
    return found is not None


def _decode(artifact_id: str, text: str) -> ArtifactRecord:
    try:
        return decode_record(json.loads(text))
    except ValidationError as exc:
        # One unreadable record fails every listing, so say which one.
        raise ValueError(f"cannot read record {artifact_id!r} in the state database: {exc}") from exc


def _upgrade_legacy_record(item: dict[str, object]) -> dict[str, object]:
    """Backfill newer schema fields for records created before migrations existed."""
    if "request_scope" not in item:
        coverage = item.get("coverage")
        if isinstance(coverage, dict):
            spatial = coverage.get("spatial")
            temporal = coverage.get("temporal")
            bbox: tuple[float, float, float, float] | None = None
            if isinstance(spatial, dict):
                xmin = spatial.get("xmin")
                ymin = spatial.get("ymin")
                xmax = spatial.get("xmax")
                ymax = spatial.get("ymax")
                if (
                    isinstance(xmin, int | float)
                    and isinstance(ymin, int | float)
                    and isinstance(xmax, int | float)
                    and isinstance(ymax, int | float)
                ):
                    bbox = (float(xmin), float(ymin), float(xmax), float(ymax))

            start = ""
            end: str | None = None
            if isinstance(temporal, dict):
                raw_start = temporal.get("start")
                raw_end = temporal.get("end")
                if isinstance(raw_start, str):
                    start = raw_start
                if isinstance(raw_end, str):
                    end = raw_end

            item["request_scope"] = {
                "start": start,
                "end": end,
                "bbox": bbox,
            }
    return item
