"""A profile's file: every card's rows for every feature of one collection, built from table datasets.

The file is rebuilt when it no longer matches what it was built from: the data keys of the
profile's cards (`Profile.data_digest`) and the record of each table it reads. `consume` checks
the profiles that read a table after each `dataset.updated` event of it, so a pipeline run or an
ingest rebuilds a profile once, not once per period or per feature; `reconcile` checks every
profile at startup, which also picks up a changed definition. A rebuild reads each table once,
so it costs one read per card, whatever the number of features.

Rows are in long format (card, feature, period, part, value, comparison, unit), sorted by feature, in
row groups of a few features each, so a reader of one feature reads a small part of the file.
The profile computes no values: aggregation and weighting are done by the workflow that fills
each table. A card split by a column (`by`) has one row per part, each value of that column,
such as a class. A comparison row is matched on the feature, on the period when the comparison
table has one, and on the part when it has the card's `by` column.

See docs/analysis/profiles.md.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import Any
from uuid import uuid4

import pyarrow as pa
import pyarrow.compute as pc

from open_geo_service import config as api_config
from open_geo_service import storage
from open_geo_service.profiles.definitions import Card, Profile, list_profiles
from open_geo_service.storage import layout

logger = logging.getLogger(__name__)

METADATA_KEY = b"geoservice:profile"
FEATURES_PER_ROW_GROUP = 8
SCHEMA = pa.schema(
    [
        pa.field("card", pa.string(), nullable=False),
        pa.field("feature_id", pa.string(), nullable=False),
        pa.field("period_start", pa.date32()),
        pa.field("part", pa.string()),
        pa.field("value", pa.float64()),
        pa.field("comparison", pa.float64()),
        pa.field("unit", pa.string()),
    ]
)
_build_lock = threading.Lock()


class CardRows:
    """One card's rows for every feature, or why the card is left out."""

    def __init__(self, card: Card) -> None:
        self.card = card
        self.rows: pa.Table = SCHEMA.empty_table()
        self.left_out: str | None = None
        self.notes: list[str] = []
        self.period_type: str | None = None
        self.table_name: str | None = None
        self.unit: str | None = None


def build(profile: Profile, collection_id: str) -> Path:
    """Write the profile's file for *collection_id* from the tables' current rows, and return it."""
    import pyarrow.parquet as pq

    with _build_lock:
        inputs = _inputs(profile)
        cards = [_card_rows(card, collection_id) for card in profile.cards]
        table = pa.concat_tables([card.rows for card in cards]).sort_by(
            [("feature_id", "ascending"), ("card", "ascending"), ("period_start", "ascending"), ("part", "ascending")]
        )
        metadata = {
            "profile": profile.id,
            "collection": collection_id,
            "data_digest": profile.data_digest(),
            "inputs": inputs,
            "cards": {
                card.card.id: {
                    "table_name": card.table_name,
                    "period_type": card.period_type,
                    "unit": card.unit,
                    "left_out": card.left_out,
                    "notes": card.notes,
                }
                for card in cards
            },
        }
        table = table.replace_schema_metadata({METADATA_KEY: json.dumps(metadata).encode()})
        path = layout.profile_file(profile.id, collection_id)
        staging = layout.staging_dir() / f"{path.name}.{uuid4().hex}.writing"
        try:
            pq.write_table(table, staging, compression="zstd", row_group_size=_row_group_size(table))
            storage.write_file(path, staging)
        finally:
            staging.unlink(missing_ok=True)
        logger.info("Built profile '%s' for collection '%s': %d rows", profile.id, collection_id, table.num_rows)
        return path


def is_current(profile: Profile, collection_id: str) -> bool:
    """Whether the profile's file for *collection_id* was built from its current cards and tables."""
    metadata = file_metadata(profile.id, collection_id)
    return (
        metadata is not None
        and metadata.get("data_digest") == profile.data_digest()
        and metadata.get("inputs") == _inputs(profile)
    )


def rebuild_stale(tables: Iterable[str] | None = None) -> list[tuple[str, str]]:
    """Rebuild every profile file that is not current, or only those of profiles reading *tables*.

    Returns the (profile, collection) pairs rebuilt. One that fails is logged and does not keep
    the others from being rebuilt.
    """
    changed = set(tables) if tables is not None else None
    rebuilt: list[tuple[str, str]] = []
    for profile in list_profiles():
        if changed is not None and not profile.tables() & changed:
            continue
        for collection_id in profile.features:
            try:
                if not is_current(profile, collection_id):
                    build(profile, collection_id)
                    rebuilt.append((profile.id, collection_id))
            except Exception:
                logger.exception("Profile '%s' for collection '%s' could not be built", profile.id, collection_id)
    return rebuilt


def consume(events: list[Any]) -> None:
    """Rebuild the profiles reading a table these `dataset.updated` events changed."""
    from open_geo_service.jobs.models import DATASET_UPDATED_EVENT_TYPE

    tables = {event.data["dataset_id"] for event in events if event.type == DATASET_UPDATED_EVENT_TYPE}
    if tables and not api_config.is_reader():
        rebuild_stale(tables)


def reconcile() -> None:
    """At startup, rebuild every profile file a changed definition or a missed update left behind."""
    if not api_config.is_reader():
        rebuild_stale()


def file_metadata(profile_id: str, collection_id: str) -> dict[str, Any] | None:
    """What the profile's file for *collection_id* was built from, or None when it is not built."""
    import pyarrow.parquet as pq

    path = layout.profile_file(profile_id, collection_id)
    if not storage.exists(path):
        return None
    metadata = pq.ParquetFile(storage.key(path), filesystem=storage.parquet_filesystem()).schema_arrow.metadata or {}
    return json.loads(metadata[METADATA_KEY]) if METADATA_KEY in metadata else None


def read_feature(profile_id: str, collection_id: str, feature_id: str) -> pa.Table:
    """One feature's rows of the profile's file, read through the row groups that hold it."""
    import pyarrow.parquet as pq

    return pq.read_table(
        storage.key(layout.profile_file(profile_id, collection_id)),
        filesystem=storage.parquet_filesystem(),
        filters=[("feature_id", "=", feature_id)],
        schema=SCHEMA,
    )


def _inputs(profile: Profile) -> dict[str, str | None]:
    """The file each table the profile reads is at, or None for one not published.

    The file, not the record's id: a table's record keeps its id across writes, and each write
    that changes its rows writes a new file.
    """
    from open_geo_service.ingestions import services as ingestion_services

    published = {table: ingestion_services.published_table_artifact(table) for table in sorted(profile.tables())}
    return {
        table: Path(record.asset_paths[0]).name if record and record.asset_paths else None
        for table, record in published.items()
    }


def _card_rows(card: Card, collection_id: str) -> CardRows:
    from open_geo_service.ingestions import services as ingestion_services

    result = CardRows(card)
    record = ingestion_services.published_table_artifact(card.table)
    if record is None:
        result.left_out = f"table dataset '{card.table}' is not published"
        return result
    result.period_type, result.table_name, result.unit = record.period_type, record.dataset_name, record.units
    rows, problem = _values(record, collection_id, card.where, card.value, card.by)
    if rows is None:
        result.left_out = f"table dataset '{card.table}' {problem}"
        return result
    starts = [start for start in rows.column("period_start").to_pylist() if start is not None]
    if card.history_years is not None and starts:
        latest = max(starts)
        rows = rows.filter(pc.field("period_start") >= _years_before(latest, card.history_years))
    comparison = _comparison(card, collection_id, result)
    joined = (
        rows.join(comparison[0].select([*comparison[1], "comparison"]), keys=comparison[1], join_type="left outer")
        if comparison is not None
        else rows.append_column("comparison", pa.nulls(len(rows), pa.float64()))
    )
    result.rows = pa.table(
        {
            "card": pa.array([card.id] * len(joined), pa.string()),
            "feature_id": joined.column("feature_id"),
            "period_start": joined.column("period_start"),
            "part": joined.column("part"),
            "value": joined.column("value"),
            "comparison": joined.column("comparison"),
            "unit": joined.column("unit"),
        },
        schema=SCHEMA,
    )
    return result


def _comparison(card: Card, collection_id: str, result: CardRows) -> tuple[pa.Table, list[str]] | None:
    """The comparison's values, renamed `comparison`, and the columns to match them on.

    Always the feature; the period when the comparison table has one; the part when it has the
    card's `by` column.
    """
    from open_geo_service.ingestions import services as ingestion_services
    from open_geo_service.tables import store

    if card.compare_to is None:
        return None
    record = ingestion_services.published_table_artifact(card.compare_to)
    if record is None:
        result.notes.append(f"comparison table dataset '{card.compare_to}' is not published")
        return None
    declared = store.schema_of(record)
    where = {name: value for name, value in card.where.items() if declared.column(name) is not None}
    by = card.by if card.by is not None and declared.column(card.by) is not None else None
    rows, problem = _values(record, collection_id, where, None, by)
    if rows is None:
        result.notes.append(f"comparison table dataset '{card.compare_to}' {problem}")
        return None
    keys = ["feature_id"]
    keys += ["period_start"] if declared.represented_by("period_start") is not None else []
    keys += ["part"] if by is not None else []
    return rows.rename_columns(["feature_id", "period_start", "part", "comparison", "unit"]), keys


def _values(
    record: Any, collection_id: str, where: dict[str, str], value: str | None, by: str | None
) -> tuple[pa.Table | None, str]:
    """A table's rows for the collection as (feature_id, period_start, part, value, unit), or None and why not.

    Columns are found by what they represent, so any table schema with a feature and a value
    column can be shown; *value* names the value column of a table with several. *by* names the
    column whose values are the parts of a card. Each feature, period and part must have one
    row left after *where*.
    """
    from open_geo_service.tables import store

    declared = store.schema_of(record)
    feature = declared.represented_by("feature_id")
    if feature is None:
        return None, "has no feature column"
    if value is None:
        if len(declared.values) != 1:
            return None, f"has value columns {list(declared.values)}; name one with 'value'"
        value = declared.values[0]
    elif value not in declared.values:
        return None, f"has no value column '{value}'; its value columns are {list(declared.values)}"
    if by is not None and declared.column(by) is None:
        return None, f"has no column '{by}' to split the card by"
    period, unit = declared.represented_by("period_start"), declared.represented_by("unit")
    collection = collection_id if declared.represented_by("collection_id") is not None else None
    try:
        rows = store.read_rows(record, collection_id=collection, equals=where)
    except ValueError as exc:
        return None, f"cannot be selected with 'where': {exc}"
    count = len(rows)
    values = pa.table(
        {
            "feature_id": rows.column(feature).cast(pa.string()),
            "period_start": rows.column(period).cast(pa.date32()) if period else pa.nulls(count, pa.date32()),
            "part": rows.column(by).cast(pa.string()) if by else pa.nulls(count, pa.string()),
            "value": rows.column(value).cast(pa.float64()),
            "unit": rows.column(unit).cast(pa.string()) if unit else pa.array([record.units] * count, pa.string()),
        }
    )
    keys = values.select(["feature_id", "period_start", "part"]).group_by(["feature_id", "period_start", "part"])
    if len(keys.aggregate([])) < count:
        return (
            None,
            "has more than one row per feature and period; select one with 'where', or split by a column with 'by'",
        )
    return values, ""


def _years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:  # 29 February
        return day.replace(year=day.year - years, day=28)


def _row_group_size(table: pa.Table) -> int:
    """Rows per row group: those of a few features, so one feature is a small range read."""
    if len(table) == 0:
        return 1
    counts = table.group_by("feature_id").aggregate([("feature_id", "count")]).column("feature_id_count")
    largest: int = max(counts.to_pylist())
    return max(1, largest * FEATURES_PER_ROW_GROUP)
