"""A profile's table dataset: every card's rows for every feature, built from the table datasets it reads.

A profile is a table dataset of the built-in `profile` schema, with the profile's id. Its
record's provenance names the tables and feature collections it was built from, which gives it
their licences and providers, with a note on a table when a card reading it was left out or not
compared with it. It also keeps, per collection, what its build read: the definition's digest
(`Profile.data_digest`), each table's file and the collection's version. A collection's rows
are rebuilt when one of those no longer matches, or when a card could not be read. Each row
carries its card's period type and unit, which are those of the table the card reads. `consume`
records the tables and collections that `dataset.updated` events name, and one background
thread checks the profiles reading them once the updates stop for a few seconds, so a burst of
pipeline runs or ingests rebuilds a profile once, not once per update, period or feature, and
no job waits for it; `reconcile` has it check every profile at startup, which also builds a
changed definition's rows. A rebuild reads each table once, so it costs one read per card,
whatever the number of features.

The profile computes no values: aggregation and weighting are done by the workflow that fills
each table. A card split by a column (`by`) has one row per part, each value of that column,
such as a class. A comparison row is matched on the feature, on the period when the comparison
table has one, and on the part when it has the card's `by` column; one in another unit or
period type than the value is left out. A restricted table is never read into a profile, which
is published like any dataset: its cards are left out, and it is not compared with. A card left
out because its table is restricted or not published is only logged: the profile's provenance
names neither. Until a rebuild has removed the values of a table or collection restricted
since, the profile is held to its readers (`held_to`).

See docs/analysis/profiles.md.
"""

from __future__ import annotations

import importlib
import logging
import threading
import time
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from open_geo_service import config as api_config
from open_geo_service.profiles.definitions import Card, Profile, list_profiles

if TYPE_CHECKING:
    from open_geo_service.ingestions.schemas import ArtifactRecord

logger = logging.getLogger(__name__)
pc: Any = importlib.import_module("pyarrow.compute")
"""pyarrow's compute functions, which it creates at import, so a type checker knows none of them."""

SCHEMA_ID = "profile"
"""The built-in table schema a profile's table dataset has."""
QUIET_SECONDS = 5.0
"""How long the builder waits with no new update before it rebuilds, so a burst of updates rebuilds once."""
_ROWS = pa.schema(
    [
        pa.field("card", pa.string(), nullable=False),
        pa.field("feature_id", pa.string(), nullable=False),
        pa.field("period", pa.date32()),
        pa.field("part", pa.string()),
        pa.field("value", pa.float64()),
        pa.field("comparison", pa.float64()),
        pa.field("card_unit", pa.string()),
        pa.field("card_period_type", pa.string()),
    ]
)
_build_lock = threading.Lock()


class CardRows:
    """One card's rows for every feature, and notes on the tables it reads, by table."""

    def __init__(self, card: Card) -> None:
        self.card = card
        self.rows: pa.Table = _ROWS.empty_table()
        self.notes: list[tuple[str, str]] = []
        self.failed = False

    def held(self) -> set[str]:
        """The tables whose values the rows hold: the card's, and its comparison's when any row has one."""
        held = {self.card.table} if len(self.rows) else set()
        if self.card.compare_to is not None and self.rows.column("comparison").null_count < len(self.rows):
            held.add(self.card.compare_to)
        return held

    def left_out(self, problem: str) -> CardRows:
        self.notes.append((self.card.table, f"card '{self.card.id}' is left out: it {problem}"))
        return self

    def not_compared(self, problem: str) -> None:
        self.notes.append((str(self.card.compare_to), f"card '{self.card.id}' is not compared with it: it {problem}"))


def build(profile: Profile, collection_id: str) -> ArtifactRecord | None:
    """Write the profile's rows for *collection_id* from the tables' current rows; None when there is nothing to write.

    The rows replace every stored row of the collection, so a card left out, or a collection the
    profile no longer covers (`collections`), such as one restricted since, has its rows removed.
    A write that removes the values of a table or collection also removes the files it replaces
    at once, rather than after the grace period, so none still holds them once the profile
    is no longer held to their readers (`held_to`).
    """
    from open_geo_service import __version__
    from open_geo_service.ingestions.schemas import ArtifactProvenance
    from open_geo_service.tables import store

    with _build_lock:
        covered = collections(profile)
        existing = store.latest_record(profile.id)
        inputs = _inputs(profile)
        cards = [_readable_card_rows(card, collection_id) for card in profile.cards] if collection_id in covered else []
        rows = pa.concat_tables([_ROWS.empty_table(), *(card.rows for card in cards)])
        if not len(rows):
            logger.warning("Profile '%s' has no values for collection '%s'", profile.id, collection_id)
            if existing is None:
                return None
        builds = {built_id: built for built_id, built in _builds(existing).items() if built_id != collection_id}
        if collection_id in covered:
            builds[collection_id] = {
                "digest": profile.data_digest(),
                # None while a card could not be read, so the collection is not current and is built again.
                "inputs": None if any(card.failed for card in cards) else inputs,
                "collection_version": _collection_version(collection_id),
                "held": sorted(set[str]().union(*(card.held() for card in cards))),
            }
        read = [table for table, file in inputs.items() if file is not None]
        notes: dict[str, list[str]] = {}
        for table, note in (note for card in cards for note in card.notes):
            notes.setdefault(table, []).append(note)
        sources = [
            {
                "collection_id": dataset_id,
                "artifact_id": None,
                "source_dataset_id": None,
                "snapshot_id": None,
                "note": "; ".join(notes[dataset_id]) if dataset_id in notes else None,
            }
            for dataset_id in sorted({*read, *covered})
        ]
        provenance = ArtifactProvenance(
            producer_kind="profile",
            ogs_version=__version__,
            execution={"sources": sources, "profile": {"collections": builds}},
        )
        record = store.write_rows(
            dataset_id=profile.id,
            collection_id=collection_id,
            rows=rows,
            schema=SCHEMA_ID,
            dataset_name=profile.title,
            provenance=provenance,
            replace_collection=True,
            drop_replaced=bool(_held(_builds(existing)) - _held(builds)),
        )
        logger.info("Built profile '%s' for collection '%s': %d rows", profile.id, collection_id, len(rows))
        return record


def _builds(record: ArtifactRecord | None) -> dict[str, dict[str, Any]]:
    """What the build of each collection whose rows *record*'s file holds read, by collection."""
    execution = record.provenance.execution if record is not None and record.provenance is not None else None
    found = execution.get("profile") if isinstance(execution, dict) else None
    collections = found.get("collections") if isinstance(found, dict) else None
    return collections if isinstance(collections, dict) else {}


def _held(builds: dict[str, dict[str, Any]]) -> set[str]:
    """The collections and tables whose values the rows of these *builds* hold."""
    return {held for collection_id, built in builds.items() for held in [collection_id, *built.get("held", [])]}


def held_to(dataset_id: str) -> set[str]:
    """The collections and tables whose readers may read the profile *dataset_id*; none for another dataset.

    Those whose values its stored rows hold, as a result is held to what it was computed from
    (`access.may_read`): a table or collection restricted since closes the profile to all but its
    readers until a rebuild has removed its values, files kept for the grace period included.
    """
    from open_geo_service.ingestions import records as record_store
    from open_geo_service.profiles.definitions import get_profile

    try:
        if get_profile(dataset_id) is None:
            return set()
    except ValueError:
        pass  # a definition that is wrong: the record says whether the dataset is a profile
    # Not through the read check, which asks this.
    latest = max(record_store.dataset_records(dataset_id), key=lambda record: record.created_at, default=None)
    if latest is None or latest.provenance is None or latest.provenance.producer_kind != "profile":
        return set()
    return _held(_builds(latest))


def is_current(profile: Profile, collection_id: str) -> bool:
    """Whether the profile's rows of *collection_id* are built from its current cards, tables and collection."""
    from open_geo_service.tables import store

    built = _builds(store.latest_record(profile.id)).get(collection_id)
    return (
        built is not None
        and built.get("digest") == profile.data_digest()
        and built.get("inputs") == _inputs(profile)
        and built.get("collection_version") == _collection_version(collection_id)
    )


def rebuild_stale(tables: Iterable[str] | None = None) -> list[tuple[str, str]]:
    """Rebuild every profile file that is not current, or only those of profiles reading *tables*.

    A collection the profile has rows of but no longer covers, such as one restricted since, has
    them removed; one no longer registered keeps them, as in any table (`store.read_rows`).
    Returns the (profile, collection) pairs rebuilt. One that fails is logged and does not keep
    the others from being rebuilt.
    """
    from open_geo_service.features.services import registered_collections
    from open_geo_service.tables import store

    changed = set(tables) if tables is not None else None
    rebuilt: list[tuple[str, str]] = []
    for profile in list_profiles():
        try:
            covered = collections(profile)
            record = store.latest_record(profile.id)
            stored = set(store.summarize(record).collection_ids) if record is not None else set()
            uncovered = (stored - set(covered)) & set(registered_collections())
        except Exception:
            logger.exception("Profile '%s' could not be checked", profile.id)
            continue
        if changed is not None and not (profile.tables() | set(covered) | uncovered) & changed:
            continue
        for collection_id in [*covered, *sorted(uncovered)]:
            try:
                if (collection_id in uncovered or not is_current(profile, collection_id)) and build(
                    profile, collection_id
                ) is not None:
                    rebuilt.append((profile.id, collection_id))
            except Exception:
                logger.exception("Profile '%s' for collection '%s' could not be built", profile.id, collection_id)
    return rebuilt


def collections(profile: Profile) -> list[str]:
    """The feature collections the profile is built for: those it names, else those its cards' tables report on.

    A table reports on the collections in its collection column, so one without that column,
    such as a table of one value per feature, names none: a profile of only such tables names
    its collections in `features`. A collection that is restricted or no longer registered is left out.
    """
    from open_geo_service.features.services import registered_collections
    from open_geo_service.ingestions import access
    from open_geo_service.ingestions import services as ingestion_services
    from open_geo_service.tables import store

    restricted = access.restricted_datasets()
    available = set(registered_collections()) - set(restricted)
    if profile.features:
        return [collection_id for collection_id in profile.features if collection_id in available]
    found: set[str] = set()
    for table in {card.table for card in profile.cards} - set(restricted):
        record = ingestion_services.published_table_artifact(table)
        if record is not None:
            found.update(store.summarize(record).collection_ids)
    return sorted(found & available)


def consume(events: list[Any]) -> None:
    """Have the builder rebuild the profiles reading a table or collection these `dataset.updated` events changed."""
    from open_geo_service.jobs.models import DATASET_UPDATED_EVENT_TYPE

    datasets_changed({event.data["dataset_id"] for event in events if event.type == DATASET_UPDATED_EVENT_TYPE})


def datasets_changed(dataset_ids: set[str]) -> None:
    """Have the builder rebuild the profiles reading any of these tables or collections, changed in any way."""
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


def _inputs(profile: Profile) -> dict[str, str | None]:
    """The file each table the profile reads is at, or None for one not published or restricted.

    The file, not the record's id: a table's record keeps its id across writes, and each write
    that changes its rows writes a new file. One restricted since is left out of the next build.
    """
    from open_geo_service.ingestions import access
    from open_geo_service.ingestions import services as ingestion_services

    restricted = access.restricted_datasets()
    published = {table: ingestion_services.published_table_artifact(table) for table in sorted(profile.tables())}
    return {
        table: Path(record.asset_paths[0]).name if record and record.asset_paths and table not in restricted else None
        for table, record in published.items()
    }


def _readable_card_rows(card: Card, collection_id: str) -> CardRows:
    """The card's rows, or the card left out with the error that kept them from being read.

    A card that cannot be read is left out while the profile's other cards are shown, and marked
    failed, so the collection is built again by the next check.
    """
    try:
        return _card_rows(card, collection_id)
    except Exception as exc:
        logger.exception("Card '%s' of a profile for collection '%s' could not be read", card.id, collection_id)
        result = CardRows(card).left_out(f"could not be read: {exc}")
        result.failed = True
        return result


def _card_rows(card: Card, collection_id: str) -> CardRows:
    result = CardRows(card)
    record = _readable_table(card.table, f"card '{card.id}' is left out")
    if record is None:
        return result
    rows, problem = _values(record, collection_id, card.where, card.value, card.by)
    if rows is None:
        return result.left_out(problem)
    starts = [start for start in rows.column("period_start").to_pylist() if start is not None]
    if card.history_years is not None and starts:
        latest = max(starts)
        rows = rows.filter(pc.field("period_start") >= _years_before(latest, card.history_years))
    comparison = _comparison(card, collection_id, record.period_type, result)
    if comparison is None:
        joined = rows.append_column("comparison", pa.nulls(len(rows), pa.float64()))
    else:
        keys = ["part_key" if key == "part" else key for key in comparison[1]]
        values = _with_part_key(comparison[0]).select([*keys, "comparison", "comparison_unit"])
        joined = _same_unit(_with_part_key(rows).join(values, keys=keys, join_type="left outer"), result)
    result.rows = pa.table(
        {
            "card": pa.array([card.id] * len(joined), pa.string()),
            "feature_id": joined.column("feature_id"),
            "period": joined.column("period_start"),
            "part": joined.column("part"),
            "value": joined.column("value"),
            "comparison": joined.column("comparison"),
            "card_unit": joined.column("unit"),
            "card_period_type": pa.repeat(pa.scalar(record.period_type, pa.string()), len(joined)),
        },
        schema=_ROWS,
    ).sort_by([("feature_id", "ascending"), ("period", "ascending"), ("part", "ascending")])
    return result


def _with_part_key(table: pa.Table) -> pa.Table:
    """*table* with its part as a join key, a null part matching a null: Arrow's joins never match a null key."""
    return table.append_column("part_key", pc.fill_null(table.column("part"), "\x00"))


def _comparison(
    card: Card, collection_id: str, period_type: str | None, result: CardRows
) -> tuple[pa.Table, list[str]] | None:
    """The comparison's values, renamed `comparison`, and the columns to match them on.

    Always the feature; the period when the comparison table has one, which must then be of the
    card's *period_type*; the part when it has the card's `by` column.
    """
    from open_geo_service.tables import store

    if card.compare_to is None:
        return None
    record = _readable_table(card.compare_to, f"card '{card.id}' is not compared with it")
    if record is None:
        return None
    declared = store.schema_of(record)
    dated = declared.represented_by("period_start") is not None
    if dated and record.period_type != period_type:
        result.not_compared(f"has {record.period_type} periods, not {period_type or 'none'}")
        return None
    where = {name: value for name, value in card.where.items() if declared.column(name) is not None}
    by = card.by if card.by is not None and declared.column(card.by) is not None else None
    rows, problem = _values(record, collection_id, where, None, by)
    if rows is None:
        result.not_compared(problem)
        return None
    keys = ["feature_id"]
    keys += ["period_start"] if dated else []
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
        result.not_compared(f"is in {theirs}, not {ours}")
        kept = pc.if_else(differs, pa.scalar(None, pa.float64()), joined.column("comparison"))
        joined = joined.set_column(joined.schema.get_field_index("comparison"), "comparison", kept)
    return joined


def _readable_table(table: str, consequence: str) -> ArtifactRecord | None:
    """The table's published record, or None, logged, when it is restricted or not published.

    Logged rather than noted in the provenance: that names neither a restricted table nor one
    that does not exist.
    """
    from open_geo_service.ingestions import access
    from open_geo_service.ingestions import services as ingestion_services

    if table in access.restricted_datasets():
        logger.info("Table dataset '%s' is restricted, so %s", table, consequence)
        return None
    record = ingestion_services.published_table_artifact(table)
    if record is None:
        logger.info("Table dataset '%s' is not published, so %s", table, consequence)
    return record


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
