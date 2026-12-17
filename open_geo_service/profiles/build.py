"""A profile's file: every card's rows for every feature of one collection, built from table datasets.

The file is in a folder named by the digest of the profile's data keys (`Profile.data_digest`),
so the routes, the catalog's collection of the profile and a public bucket's grant, which name
the current digest's folder, only ever meet files built from the current definition. In that
folder, the file is rebuilt when it no longer matches the file of each table it reads or the
collection's version. `consume` records the tables and collections that `dataset.updated` events
name, and one background thread checks the profiles reading them once the updates stop for a few
seconds, so a burst of pipeline runs or ingests rebuilds a profile once, not once per update,
period or feature, and no job waits for it; `reconcile` has it check every profile at startup,
which also builds a changed definition's files. A rebuild rewrites the catalog. `remove_outdated` removes the files
no current definition names, as housekeeping. A rebuild reads each table once, so it costs one
read per card, whatever the number of features.

Rows are in long format (card, feature, period, part, value, comparison, unit), sorted by feature, in
row groups of a few features each, so a reader of one feature reads a small part of the file. The
file is written one row group at a time from each card's sorted rows, so a build holds about one
copy of the rows.
The profile computes no values: aggregation and weighting are done by the workflow that fills
each table. A card split by a column (`by`) has one row per part, each value of that column,
such as a class. A comparison row is matched on the feature, on the period when the comparison
table has one, and on the part when it has the card's `by` column; one in another unit than the
value is left out.

See docs/analysis/profiles.md.
"""

from __future__ import annotations

import importlib
import json
import logging
import threading
import time
from collections.abc import Iterable, Iterator
from datetime import date
from pathlib import Path
from typing import Any
from uuid import uuid4

import pyarrow as pa

from open_geo_service import config as api_config
from open_geo_service import storage
from open_geo_service.profiles.definitions import Card, Profile, list_profiles
from open_geo_service.storage import layout

logger = logging.getLogger(__name__)
pc: Any = importlib.import_module("pyarrow.compute")
"""pyarrow's compute functions, which it creates at import, so a type checker knows none of them."""

METADATA_KEY = b"geoservice:profile"
FEATURES_PER_ROW_GROUP = 8
QUIET_SECONDS = 5.0
"""How long the builder waits with no new update before it rebuilds, so a burst of updates rebuilds once."""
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
COLUMN_DESCRIPTIONS = {
    "card": "Id of the card the row belongs to, as the profile's definition names it.",
    "feature_id": (
        "Identifier of the feature, as the feature collection's identifier property holds it: "
        "joins each row to its feature."
    ),
    "period_start": "First day of the period the value is for; empty for a value without a period.",
    "part": "The part of the card the value is for, such as one land cover class, when the card is split; else empty.",
    "value": "The card's value for the feature, period and part.",
    "comparison": (
        "The value it is compared with, such as the long-term mean for the same period; empty when "
        "the card compares with nothing."
    ),
    "unit": "Unit of `value` and `comparison`.",
}
"""What each column of a profile file holds, for its STAC collection's `table:columns`."""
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
        cards = [_readable_card_rows(card, collection_id) for card in profile.cards]
        metadata = {
            "profile": profile.id,
            "collection": collection_id,
            "inputs": inputs,
            "collection_version": _collection_version(collection_id),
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
        schema = SCHEMA.with_metadata({METADATA_KEY: json.dumps(metadata).encode()})
        path = file_path(profile, collection_id)
        staging = layout.staging_dir() / f"{path.name}.{uuid4().hex}.writing"
        rows = 0
        try:
            with pq.ParquetWriter(staging, schema, compression="zstd") as writer:
                for group in _row_groups(sorted(cards, key=lambda card: card.card.id)):
                    writer.write_table(group, row_group_size=len(group))
                    rows += len(group)
            storage.write_file(path, staging)
        finally:
            staging.unlink(missing_ok=True)
        logger.info("Built profile '%s' for collection '%s': %d rows", profile.id, collection_id, rows)
        return path


def _row_groups(cards: list[CardRows]) -> Iterator[pa.Table]:
    """The cards' rows in the file's order, one table per row group of `FEATURES_PER_ROW_GROUP` features.

    Each card's rows are sorted by feature, period and part, and *cards* by id, so a feature's
    rows of each card are one slice of it, taken in turn: no copy of every card's rows together.
    """
    ranges: list[dict[str, tuple[int, int]]] = []
    for card in cards:
        runs = pc.run_end_encode(card.rows.column("feature_id").combine_chunks())
        ends: list[int] = runs.run_ends.to_pylist()
        ranges.append(dict(zip(runs.values.to_pylist(), zip([0, *ends][:-1], ends, strict=True), strict=True)))
    features = sorted(set[str]().union(*ranges))
    for first in range(0, len(features), FEATURES_PER_ROW_GROUP):
        slices: list[pa.Table] = []
        for feature in features[first : first + FEATURES_PER_ROW_GROUP]:
            for card, found in zip(cards, ranges, strict=True):
                if feature in found:
                    start, end = found[feature]
                    slices.append(card.rows.slice(start, end - start))
        yield pa.concat_tables(slices)


def file_path(profile: Profile, collection_id: str) -> Path:
    """Where the profile's file for *collection_id* is, as its current definition builds it."""
    return layout.profile_file(profile.id, collection_id, profile.data_digest())


def is_current(profile: Profile, collection_id: str) -> bool:
    """Whether the profile's file for *collection_id* is built from its current cards and tables."""
    metadata = built_metadata(profile, collection_id)
    return (
        metadata is not None
        and metadata.get("inputs") == _inputs(profile)
        and metadata.get("collection_version") == _collection_version(collection_id)
    )


def built_metadata(profile: Profile, collection_id: str) -> dict[str, Any] | None:
    """What the file for *collection_id* was built from, or None until its current definition built one."""
    import pyarrow.parquet as pq

    path = file_path(profile, collection_id)
    if not storage.exists(path):
        return None
    metadata = pq.ParquetFile(storage.key(path), filesystem=storage.parquet_filesystem()).schema_arrow.metadata or {}
    return json.loads(metadata[METADATA_KEY]) if METADATA_KEY in metadata else None


def remove_outdated() -> list[str]:
    """Remove every file under the profiles' folder that no current definition names, and return their keys.

    Files of a profile or collection no longer defined, and of earlier definitions. Housekeeping
    only: nothing reads or opens them, so a failure leaves them for the next start.
    """
    current = {
        storage.key(file_path(profile, collection_id))
        for profile in list_profiles()
        for collection_id in profile.features
    }
    objects, prefix = storage.locate(layout.profiles_dir())
    # The data files only: the catalog writer keeps the profiles' documents beside them.
    removed = [
        listed.key for listed in objects.scan(prefix) if listed.key.endswith(".parquet") and listed.key not in current
    ]
    for key in removed:
        objects.delete(key)
    if removed:
        logger.info("Removed profile files no current definition names: %s", removed)
    return removed


def rebuild_stale(tables: Iterable[str] | None = None) -> list[tuple[str, str]]:
    """Rebuild every profile file that is not current, or only those of profiles reading *tables*.

    Returns the (profile, collection) pairs rebuilt. One that fails is logged and does not keep
    the others from being rebuilt. The catalog is rewritten after any rebuild, so it describes
    the new files.
    """
    changed = set(tables) if tables is not None else None
    rebuilt: list[tuple[str, str]] = []
    for profile in list_profiles():
        if changed is not None and not (profile.tables() | set(profile.features)) & changed:
            continue
        for collection_id in profile.features:
            try:
                if not is_current(profile, collection_id):
                    build(profile, collection_id)
                    rebuilt.append((profile.id, collection_id))
            except Exception:
                logger.exception("Profile '%s' for collection '%s' could not be built", profile.id, collection_id)
    if rebuilt:
        from open_geo_service.ingestions.services import rewrite_catalog

        rewrite_catalog()
    return rebuilt


def consume(events: list[Any]) -> None:
    """Have the builder rebuild the profiles reading a table or collection these `dataset.updated` events changed."""
    from open_geo_service.jobs.models import DATASET_UPDATED_EVENT_TYPE

    datasets_changed({event.data["dataset_id"] for event in events if event.type == DATASET_UPDATED_EVENT_TYPE})


def datasets_changed(dataset_ids: set[str]) -> None:
    """Have the builder rebuild the profiles reading any of these tables or collections, updated or deleted."""
    if dataset_ids and not api_config.is_reader() and list_profiles():
        _builder.add(dataset_ids)


def reconcile() -> None:
    """At startup, have the builder rebuild every profile file a changed definition or a missed update left behind."""
    if not api_config.is_reader() and list_profiles():
        _builder.add(None)


def run_pending() -> None:
    """Rebuild what the builder holds now, without waiting for the quiet period, and return once it is idle."""
    _builder.run_pending()


def stop_builder() -> None:
    """Stop the builder, after the rebuild it is running; what it holds is left for the next start's `reconcile`."""
    _builder.stop()


class _Builder:
    """One background thread that rebuilds the profiles once per burst of updates.

    Updates are recorded as they come; the thread waits until none has come for `QUIET_SECONDS`,
    then rebuilds for all of them at once, off the thread of the job that announced them.
    Updates that come during a rebuild are kept for the next one.
    """

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._tables: set[str] = set()
        self._everything = False
        self._last_added = 0.0
        self._now = False
        self._busy = False
        self._stopping = False
        self._thread: threading.Thread | None = None

    def add(self, tables: set[str] | None) -> None:
        """Record changed *tables*, or None to check every profile, and wake the thread."""
        with self._condition:
            if tables is None:
                self._everything = True
            else:
                self._tables |= tables
            self._last_added = time.monotonic()
            if self._thread is None:
                self._stopping = False
                self._thread = threading.Thread(target=self._run, name="profile-builder", daemon=True)
                self._thread.start()
            self._condition.notify_all()

    def run_pending(self) -> None:
        with self._condition:
            self._now = True
            self._condition.notify_all()
            self._condition.wait_for(lambda: self._thread is None or not (self._pending() or self._busy))
            self._now = False

    def stop(self) -> None:
        with self._condition:
            thread, self._stopping = self._thread, True
            self._condition.notify_all()
        if thread is not None:
            thread.join()
        with self._condition:
            self._thread, self._tables, self._everything = None, set(), False
            self._condition.notify_all()

    def _pending(self) -> bool:
        return self._everything or bool(self._tables)

    def _run(self) -> None:
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._stopping or self._pending())
                while not (self._stopping or self._now):
                    quiet = self._last_added + QUIET_SECONDS - time.monotonic()
                    if quiet <= 0:
                        break
                    self._condition.wait(quiet)
                if self._stopping:
                    return
                tables = None if self._everything else self._tables
                self._tables, self._everything, self._busy = set(), False, True
            try:
                rebuild_stale(tables)
            except Exception:
                logger.exception("Profiles could not be rebuilt for %s", sorted(tables) if tables else "every table")
            finally:
                with self._condition:
                    self._busy = False
                    self._condition.notify_all()


_builder = _Builder()


def read_feature(profile: Profile, collection_id: str, feature_id: str) -> pa.Table:
    """One feature's rows of the profile's file, read through the row groups that hold it."""
    import pyarrow.parquet as pq

    return pq.read_table(
        storage.key(file_path(profile, collection_id)),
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


def _readable_card_rows(card: Card, collection_id: str) -> CardRows:
    """The card's rows, or the card left out with the error that kept them from being read.

    A card that cannot be read is left out while the profile's other cards are shown.
    """
    try:
        return _card_rows(card, collection_id)
    except Exception as exc:
        logger.exception("Card '%s' of a profile for collection '%s' could not be read", card.id, collection_id)
        result = CardRows(card)
        result.left_out = f"table dataset '{card.table}' could not be read: {exc}"
        return result


def _card_rows(card: Card, collection_id: str) -> CardRows:
    from open_geo_service.ingestions import services as ingestion_services

    result = CardRows(card)
    record = ingestion_services.published_table_artifact(card.table)
    if record is None:
        result.left_out = f"table dataset '{card.table}' is not published"
        return result
    result.period_type, result.table_name = record.period_type, record.dataset_name
    rows, problem = _values(record, collection_id, card.where, card.value, card.by)
    if rows is None:
        result.left_out = f"table dataset '{card.table}' {problem}"
        return result
    units = pc.drop_null(rows.column("unit"))
    result.unit = units[-1].as_py() if len(units) else None
    starts = [start for start in rows.column("period_start").to_pylist() if start is not None]
    if card.history_years is not None and starts:
        latest = max(starts)
        rows = rows.filter(pc.field("period_start") >= _years_before(latest, card.history_years))
    comparison = _comparison(card, collection_id, result)
    if comparison is None:
        joined = rows.append_column("comparison", pa.nulls(len(rows), pa.float64()))
    else:
        values, keys = comparison[0].select([*comparison[1], "comparison", "comparison_unit"]), comparison[1]
        joined = _same_unit(rows.join(values, keys=keys, join_type="left outer"), result)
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
    ).sort_by([("feature_id", "ascending"), ("period_start", "ascending"), ("part", "ascending")])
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
    return rows.rename_columns(["feature_id", "period_start", "part", "comparison", "comparison_unit"]), keys


def _same_unit(joined: pa.Table, result: CardRows) -> pa.Table:
    """The *joined* rows without the comparisons in another unit than their value, noted in *result*.

    A difference is only meaningful in one unit; a unit missing on either side is taken as the same.
    """
    differs = pc.fill_null(pc.not_equal(joined.column("unit"), joined.column("comparison_unit")), False)
    if pc.any(differs).as_py():
        other = joined.filter(differs)
        theirs, ours = (
            ", ".join(sorted(pc.unique(other.column(name)).to_pylist())) for name in ["comparison_unit", "unit"]
        )
        result.notes.append(
            f"comparison table dataset '{result.card.compare_to}' is in {theirs}, not {ours}; it is not compared"
        )
        kept = pc.if_else(differs, pa.scalar(None, pa.float64()), joined.column("comparison"))
        joined = joined.set_column(joined.schema.get_field_index("comparison"), "comparison", kept)
    return joined


def _values(
    record: Any, collection_id: str, where: dict[str, str], value: str | None, by: str | None
) -> tuple[pa.Table | None, str]:
    """A table's rows for the collection as (feature_id, period_start, part, value, unit), or None and why not.

    Columns are found by what they represent, so any table schema with a feature and a value
    column can be shown; *value* names the value column of a table with several. *by* names the
    column whose values are the parts of a card. Only the rows of the collection's current
    version are read: others were computed for other boundaries. Each feature, period and part
    must have one row left after *where*.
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
        rows = store.read_rows(record, collection_id=collection, equals=where, current_version=True)
    except ValueError as exc:
        return None, f"cannot be selected with 'where': {exc}"
    count = len(rows)
    values = pa.table(
        {
            "feature_id": rows.column(feature).cast(pa.string()),
            "period_start": rows.column(period).cast(pa.date32()) if period else pa.nulls(count, pa.date32()),
            "part": rows.column(by).cast(pa.string()) if by else pa.nulls(count, pa.string()),
            "value": rows.column(value).cast(pa.float64()),
            "unit": rows.column(unit).cast(pa.string())
            if unit
            else pa.array([store.unit_of(record, value)] * count, pa.string()),
        }
    )
    keys = values.select(["feature_id", "period_start", "part"]).group_by(["feature_id", "period_start", "part"])
    if len(keys.aggregate([])) < count:
        return (
            None,
            "has more than one row per feature and period; select one with 'where', or split by a column with 'by'",
        )
    return values, ""


def _collection_version(collection_id: str) -> str | None:
    """The collection's current version, as a UTC instant in ISO form; None when it is not registered."""
    from open_geo_service.features.bindings import version_instant
    from open_geo_service.features.services import registered_collections

    record = registered_collections().get(collection_id)
    return version_instant(record.created_at).isoformat() if record is not None else None


def _years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:  # 29 February
        return day.replace(year=day.year - years, day=28)
