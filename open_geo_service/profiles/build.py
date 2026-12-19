"""A profile's table dataset: every indicator's rows for every feature, bundled from the table datasets it reads.

A profile is a table dataset of the built-in `profile` schema, with the profile's id. It holds,
for one feature collection, the rows of each indicator's table under the indicator's id, each with the
period type and unit of that table. A build reads every indicator's table once and replaces the whole
table in one write. Its record's provenance names the tables and the collection it was built
from, which gives it their licences and providers, with a note on a table whose indicator was left
out, and a digest of what the build read: the definition, each table's file and the collection's
version (`is_current`). `consume` records the tables and collections that `dataset.updated`
events name, and one background thread rebuilds the profiles reading them once the updates stop
for a few seconds, so a burst of pipeline runs or ingests rebuilds a profile once, and no job
waits for it; `reconcile` has it check every profile at startup.

The profile computes no values: aggregation and weighting are done by the workflow that fills
each table. An indicator's table must have a feature column, one value column and one row per feature
and period. A restricted table is never read into a profile, which is published like any
dataset: its indicator is left out, and only logged, as the profile's provenance names no restricted
or unpublished table. Restricting a table later rebuilds the profiles reading it without it, and
does not otherwise change who may read them, as for any derived dataset
(docs/security/restricting-data-access.md).

See docs/analysis/profiles.md.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import logging
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from open_geo_service import config as api_config
from open_geo_service.profiles.definitions import Indicator, Profile, list_profiles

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
        pa.field("indicator", pa.string(), nullable=False),
        pa.field("feature_id", pa.string(), nullable=False),
        pa.field("period", pa.date32()),
        pa.field("value", pa.float64()),
        pa.field("indicator_unit", pa.string()),
        pa.field("indicator_period_type", pa.string()),
    ]
)
_build_lock = threading.Lock()


class IndicatorRows:
    """One indicator's rows for every feature, or why the indicator is left out."""

    def __init__(self, indicator: Indicator) -> None:
        self.indicator = indicator
        self.rows: pa.Table = _ROWS.empty_table()
        self.note: str | None = None
        self.failed = False

    def left_out(self, problem: str) -> IndicatorRows:
        self.note = f"indicator '{self.indicator.id}' is left out: it {problem}"
        return self


def build(profile: Profile) -> ArtifactRecord | None:
    """Replace the profile's table with its indicators' current rows; None when there is nothing to write.

    Nothing is written for a profile whose collection is not known or no longer registered, so
    its table keeps the rows it has, as any table does. A restricted collection empties it.
    """
    from open_geo_service import __version__
    from open_geo_service.ingestions import access
    from open_geo_service.ingestions.schemas import ArtifactProvenance
    from open_geo_service.tables import store

    with _build_lock:
        existing = store.latest_record(profile.id)
        collection_id = collection(profile)
        # Read once, before the indicators: the write refuses rows of a version replaced meanwhile.
        version = _collection_version(collection_id) if collection_id is not None else None
        if collection_id is None or version is None:
            logger.warning("Profile '%s' has no feature collection to be built for", profile.id)
            return None
        restricted = access.restricted_datasets()
        inputs = _inputs(profile)
        indicators = (
            []
            if collection_id in restricted
            else [_readable_indicator_rows(indicator, collection_id, version) for indicator in profile.indicators]
        )
        rows = pa.concat_tables([_ROWS.empty_table(), *(indicator.rows for indicator in indicators)])
        if not len(rows) and existing is None:
            logger.warning("Profile '%s' has no values for collection '%s'", profile.id, collection_id)
            return None
        notes = {indicator.indicator.table: indicator.note for indicator in indicators if indicator.note is not None}
        sources = [
            {
                "collection_id": dataset_id,
                "artifact_id": None,
                "source_dataset_id": None,
                "snapshot_id": None,
                "note": notes.get(dataset_id),
            }
            for dataset_id in sorted({*(table for table, file in inputs.items() if file is not None), collection_id})
            if dataset_id not in restricted
        ]
        # None while an indicator could not be read, so the profile is not current and is built again.
        digest = (
            None
            if any(indicator.failed for indicator in indicators)
            else _digest(profile, collection_id, version, inputs)
        )
        provenance = ArtifactProvenance(
            producer_kind="profile",
            ogs_version=__version__,
            execution={"sources": sources, "profile": {"digest": digest}},
        )
        record = store.write_rows(
            dataset_id=profile.id,
            collection_id=collection_id,
            collection_version=version,
            rows=rows,
            schema=SCHEMA_ID,
            dataset_name=profile.title,
            provenance=provenance,
            replaces="table",
        )
        logger.info("Built profile '%s' for collection '%s': %d rows", profile.id, collection_id, len(rows))
        return record


def is_current(profile: Profile) -> bool:
    """Whether the profile's table is built from its current definition, tables and collection."""
    from open_geo_service.tables import store

    record = store.latest_record(profile.id)
    execution = record.provenance.execution if record is not None and record.provenance is not None else None
    built = execution.get("profile") if isinstance(execution, dict) else None
    stored = built.get("digest") if isinstance(built, dict) else None
    collection_id = collection(profile)
    version = _collection_version(collection_id) if collection_id is not None else None
    return stored is not None and stored == _digest(profile, collection_id, version, _inputs(profile))


def rebuild_stale(tables: Iterable[str] | None = None) -> list[str]:
    """Rebuild every profile that is not current, or only those reading one of *tables*; the ids rebuilt.

    One that fails is logged and does not keep the others from being rebuilt.
    """
    changed = set(tables) if tables is not None else None
    rebuilt: list[str] = []
    for profile in list_profiles():
        try:
            built_for = collection(profile)
            reads = profile.tables() | ({built_for} if built_for is not None else set())
            if (changed is None or reads & changed) and not is_current(profile) and build(profile) is not None:
                rebuilt.append(profile.id)
        except Exception:
            logger.exception("Profile '%s' could not be built", profile.id)
    return rebuilt


def collection(profile: Profile) -> str | None:
    """The feature collection the profile is built for: the one it names, else the one its indicators' tables report on.

    Those are the collections in the tables' collection columns, of the tables that are published
    and not restricted. Raises ValueError when they report on more than one, which the
    definition must then choose from with `collection`.
    """
    from open_geo_service.ingestions import access
    from open_geo_service.ingestions import services as ingestion_services
    from open_geo_service.tables import store

    if profile.collection is not None:
        return profile.collection
    found: set[str] = set()
    for table in profile.tables() - set(access.restricted_datasets()):
        record = ingestion_services.published_table_artifact(table)
        if record is not None:
            found.update(store.summarize(record).collection_ids)
    if len(found) > 1:
        raise ValueError(
            f"the tables of profile '{profile.id}' report on {sorted(found)}; name one in its 'collection'"
        )
    return next(iter(found), None)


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


def _readable_indicator_rows(indicator: Indicator, collection_id: str, version: str) -> IndicatorRows:
    """The indicator's rows, or the indicator left out with the error that kept them from being read.

    An indicator that cannot be read is left out while the profile's other indicators are shown, and marked
    failed, so the profile is built again by the next check.
    """
    try:
        return _indicator_rows(indicator, collection_id, version)
    except Exception as exc:
        logger.exception(
            "Indicator '%s' of a profile for collection '%s' could not be read", indicator.id, collection_id
        )
        result = IndicatorRows(indicator).left_out(f"could not be read: {exc}")
        result.failed = True
        return result


def _indicator_rows(indicator: Indicator, collection_id: str, version: str) -> IndicatorRows:
    """The indicator's table's rows for *version* of the collection, as the profile's columns.

    Columns are found by what they represent, so any table schema with a feature and one value
    column can be shown. Rows computed for another version of the collection are left out, as
    they were for other boundaries. A row naming no unit is in the table's.
    """
    from open_geo_service.ingestions import access
    from open_geo_service.ingestions import services as ingestion_services
    from open_geo_service.tables import store

    result = IndicatorRows(indicator)
    if indicator.table in access.restricted_datasets():
        logger.info("Table dataset '%s' is restricted, so indicator '%s' is left out", indicator.table, indicator.id)
        return result
    record = ingestion_services.published_table_artifact(indicator.table)
    if record is None:
        logger.info("Table dataset '%s' is not published, so indicator '%s' is left out", indicator.table, indicator.id)
        return result
    declared = store.schema_of(record)
    feature = declared.represented_by("feature_id")
    if feature is None:
        return result.left_out("has no feature column")
    if len(declared.values) != 1:
        return result.left_out(f"has value columns {list(declared.values)}, not one")
    value = declared.values[0]
    period, unit = declared.represented_by("period_start"), declared.represented_by("unit")
    rows = store.read_rows(
        record,
        collection_id=collection_id if declared.represented_by("collection_id") is not None else None,
        current_version={collection_id: version},
    )
    count = len(rows)
    keys = rows.select([feature, period] if period else [feature]).group_by([feature, period] if period else [feature])
    if len(keys.aggregate([])) < count:
        return result.left_out("has more than one row per feature and period")
    table_unit = store.unit_of(record, value)
    stored_unit = rows.column(unit).cast(pa.string()) if unit else pa.nulls(count, pa.string())
    result.rows = pa.table(
        {
            "indicator": pa.array([indicator.id] * count, pa.string()),
            "feature_id": rows.column(feature).cast(pa.string()),
            "period": rows.column(period).cast(pa.date32()) if period else pa.nulls(count, pa.date32()),
            "value": rows.column(value).cast(pa.float64()),
            "indicator_unit": stored_unit if table_unit is None else pc.fill_null(stored_unit, table_unit),
            "indicator_period_type": pa.repeat(pa.scalar(record.period_type, pa.string()), count),
        },
        schema=_ROWS,
    )
    return result


def _digest(profile: Profile, collection_id: str | None, version: str | None, inputs: dict[str, str | None]) -> str:
    """A hex digest of what a build reads: the definition, the collection's version and each table's file.

    With whether the collection is restricted, which empties the profile, as *inputs* hold whether
    each table is.
    """
    from open_geo_service.ingestions import access

    restricted = collection_id in access.restricted_datasets()
    state = {"definition": profile.data_digest(), "collection": [collection_id, version, restricted], "inputs": inputs}
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


def _collection_version(collection_id: str) -> str | None:
    """The collection's current version, as a UTC instant in ISO form; None when it is not registered."""
    from open_geo_service.features.bindings import version_instant
    from open_geo_service.features.services import registered_collections

    record = registered_collections().get(collection_id)
    return version_instant(record.created_at).isoformat() if record is not None else None
