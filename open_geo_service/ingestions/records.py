"""Artifact records in the state database, one row each (docs/sqlite_for_operational_storage.md).

`load_records`, and `mutate_records`, which hands a mutation the whole list. Only the rows the
mutation changed are written, and each row's `seq` follows the list's order. The catalog rewrite
after a write stays with the caller (`ingestions/services.py`).

A record is stored with its paths relative to the data root, as `artifacts/records.json` stored it.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable
from typing import Any, TypeVar

from pydantic import ValidationError

from open_geo_service.ingestions.artifact_paths import decode_record_paths, encode_record_paths
from open_geo_service.ingestions.schemas import ArtifactRecord, PublicationStatus
from open_geo_service.publications.services import managed_dataset_id_for
from open_geo_service.state import db

_T = TypeVar("_T")

VERSION_KEY = "records_version"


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


def load_records() -> list[ArtifactRecord]:
    """The stored records, in the order they were stored."""
    rows = db.connection().execute("SELECT artifact_id, record FROM records ORDER BY seq").fetchall()
    return [_decode(artifact_id, text) for artifact_id, text in rows]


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
        if _write(connection, stored, records):
            db.bump_version(connection, VERSION_KEY)
    return result


def records_version() -> str:
    """A token that changes with every records write, by any process, for caches of what the records say."""
    return db.version(VERSION_KEY)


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


EMPTY_DIGEST = _digest([], {})
"""The digest of an instance with no records and no policies."""


def imported_records_digest() -> str | None:
    """The digest the JSON store's `artifacts/records.json` had when it was imported, or None without an import."""
    row = db.connection().execute("SELECT value FROM state_meta WHERE key = 'imported_records_digest'").fetchone()
    return None if row is None else str(row[0])


def _write(connection: sqlite3.Connection, stored: dict[str, tuple[int, str]], records: list[ArtifactRecord]) -> bool:
    """Write the rows *records* changed from *stored*; True when any was written.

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
    written = bool(removed)
    for record in records:
        text = json.dumps(encode_record(record))
        seq, old_text = stored.get(record.artifact_id, (None, None))
        if seq is None or seq < previous:
            seq, next_seq = next_seq, next_seq + 1
        elif text == old_text:
            previous = seq
            continue
        previous = seq
        written = True
        artifact_id, dataset_id, published, created_at = columns(record)
        connection.execute(
            "INSERT INTO records VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (artifact_id) DO UPDATE SET "
            "seq = excluded.seq, dataset_id = excluded.dataset_id, published = excluded.published, "
            "created_at = excluded.created_at, record = excluded.record",
            (artifact_id, seq, dataset_id, published, created_at, text),
        )
    return written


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
