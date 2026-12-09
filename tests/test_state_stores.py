"""The state database's stores (CLIM-927): what each keeps, and what a failed write leaves."""

import contextlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from open_geo_service import config
from open_geo_service.exports import reservations
from open_geo_service.ingestions import access, records
from open_geo_service.ingestions.access_policy import DatasetAccess
from open_geo_service.ingestions.schemas import (
    ArtifactCoverage,
    ArtifactFormat,
    ArtifactPublication,
    ArtifactRecord,
    ArtifactRequestScope,
    CoverageSpatial,
    CoverageTemporal,
    PublicationStatus,
)
from open_geo_service.jobs import store as job_store
from open_geo_service.jobs.models import JobRecord, JobStatus
from open_geo_service.notifications import state as notifications
from open_geo_service.openeo import workflows
from open_geo_service.pipelines import store as pipelines
from open_geo_service.pipelines.schemas import PipelineSpec
from open_geo_service.scheduler import results
from open_geo_service.scheduler import store as schedules
from open_geo_service.scheduler.dispatcher import CheckOutcome, CheckResult
from open_geo_service.scheduler.store import StoredSchedule
from open_geo_service.shared.time import utc_now
from open_geo_service.state import db
from open_geo_service.storage import collection_markers as markers
from open_geo_service.storage import writer_lease


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An instance with no database yet: the first store call sets it up, through the writer lease."""
    monkeypatch.setattr(config, "get_data_root", lambda: tmp_path)
    return tmp_path


def _spec(pipeline_id: str) -> PipelineSpec:
    return PipelineSpec.model_validate(
        {
            "id": pipeline_id,
            "name": pipeline_id,
            "workflow": {"id": "aggregate_by_features", "arguments": {}},
            "destination": {"plugin": "table", "settings": {"dataset_id": f"{pipeline_id}_rows"}},
        }
    )


def test_pipelines_refuse_a_taken_or_unknown_id(database: Path):
    """Create refuses a taken id, update applies a mutation and stamps it, and both refuse an unknown id."""
    assert not db.database_path(database).exists()
    for pipeline_id in ("rain", "heat"):
        pipelines.create_record(_spec(pipeline_id))
    assert db.database_path(database).exists(), "set up by the first write"
    with pytest.raises(ValueError, match="already exists"):
        pipelines.create_record(_spec("rain"))

    def rename(record: Any) -> str:
        record.spec = record.spec.model_copy(update={"name": "Rainfall"})
        return "renamed"

    before = pipelines.get_record("rain")
    assert before is not None
    record, result = pipelines.update_record("rain", rename)
    assert result == "renamed" and (record.updated_at or "") > (before.updated_at or "")
    assert (renamed := pipelines.get_record("rain")) is not None and renamed.spec.name == "Rainfall"
    with pytest.raises(LookupError):
        pipelines.update_record("missing", rename)
    assert [record.spec.id for record in pipelines.list_records()] == ["heat", "rain"]
    pipelines.save_record(record.model_copy(update={"revision": 7}))
    assert (saved := pipelines.get_record("rain")) is not None and saved.revision == 7
    assert pipelines.delete_record("rain") and not pipelines.delete_record("rain")
    assert pipelines.get_record("rain") is None


def test_schedules_and_their_shared_results(database: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Create refuses a taken dataset, an update or pause a missing one; results and the beat are kept."""
    shared = results.SharedResultsStore()
    assert schedules.store_stamp() is None
    created = schedules.save_schedule(StoredSchedule(dataset_id="chirps", cron="0 6 * * *"), create=True)
    with pytest.raises(ValueError, match="already exists"):
        schedules.save_schedule(StoredSchedule(dataset_id="chirps", cron="0 7 * * *"), create=True)
    with pytest.raises(ValueError, match="No stored schedule"):
        schedules.save_schedule(StoredSchedule(dataset_id="era5", cron="0 7 * * *"), create=False)
    stamp = schedules.store_stamp()
    updated = schedules.save_schedule(StoredSchedule(dataset_id="chirps", cron="0 7 * * *"), create=False)
    assert updated.created_at == created.created_at and schedules.store_stamp() != stamp
    assert not schedules.set_enabled("chirps", False).enabled
    with pytest.raises(ValueError, match="No stored schedule"):
        schedules.set_enabled("era5", True)
    assert [schedule.cron for schedule in schedules.list_schedules()] == ["0 7 * * *"]

    for dataset_id in ("chirps", "era5"):
        shared.record(
            CheckResult(
                schedule_id=f"dataset-sync:{dataset_id}",
                dataset_id=dataset_id,
                outcome=CheckOutcome.SUBMITTED,
                message="",
            )
        )
    shared.beat("Africa/Freetown")
    kept = shared.read()
    assert kept.clock is not None and kept.clock.timezone == "Africa/Freetown"
    assert sorted(kept.results) == ["dataset-sync:chirps"], "a result of a schedule that is gone is dropped"
    shared.stop_beating()
    assert shared.read().clock is None

    stamp = schedules.store_stamp()
    assert schedules.delete_schedule("chirps") and not schedules.delete_schedule("chirps")
    assert schedules.get_schedule("chirps") is None and schedules.store_stamp() != stamp
    assert shared.read().results == {}, "deleted with its schedule"

    # The results are advisory: a store that cannot be opened, as one not set up, reports none.
    monkeypatch.setattr(config, "get_data_root", lambda: tmp_path / "elsewhere")
    monkeypatch.setattr(config, "is_reader", lambda: True)
    assert shared.read() == results.SharedResults()


def test_a_delivery_is_reserved_once(database: Path):
    arguments: dict[str, Any] = dict(export_id="rain", source_job_id="source", dry_run=False)

    def job(job_id: str) -> JobRecord:
        return JobRecord(job_id=job_id, process_id="export:rain", status=JobStatus.ACCEPTED, created_at=utc_now())

    reservations.create_delivery_job(job("job-1"), "first", **arguments)
    with pytest.raises(ValueError, match="already exists"):
        reservations.create_delivery_job(job("job-2"), "first", **arguments)
    assert reservations.find_delivery("first") == {"delivery_job_id": "job-1", **arguments}
    assert [record.job_id for record in job_store.list_job_records()] == ["job-1"], "neither row, or both"
    assert reservations.find_delivery("second") is None


def test_process_graphs_keep_their_order_and_owner(database: Path):
    def store(records: list[dict[str, object]]) -> None:
        records.extend([{"id": "b", "owner": "ana"}, {"id": "a", "owner": None}])

    workflows._mutate_records(store)
    workflows._mutate_records(lambda records: records.__setitem__(0, {**records[0], "summary": "edited"}))
    assert workflows._load_records() == [
        {"id": "b", "owner": "ana", "summary": "edited"},
        {"id": "a", "owner": None},
    ]

    def fail(records: list[dict[str, object]]) -> None:
        records.clear()
        raise RuntimeError("refused")

    with pytest.raises(RuntimeError):
        workflows._mutate_records(fail)
    assert [record["id"] for record in workflows._load_records()] == ["b", "a"]


def test_notification_state_is_written_only_when_it_changes(database: Path):
    since = datetime(2026, 1, 1, tzinfo=UTC)
    assert not notifications.exists()
    with notifications.editing(since):
        pass  # a new state is written even unchanged
    assert notifications.exists()
    with pytest.raises(RuntimeError), notifications.editing(since) as state:
        state.decided.add("lost")
        raise RuntimeError("refused")
    with notifications.editing(since + timedelta(days=1)) as state:
        state.decided.add("kept")
    with notifications.editing(since + timedelta(days=2)) as state:
        assert state.decided == {"kept"} and state.since == since


def test_collection_markers_keep_the_latest_time(database: Path):
    earlier, later = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC)
    markers.mark("rain", earlier)
    markers.mark("heat")
    markers.mark("rain", later)
    assert markers.marked_at("rain") == later and markers.pending() == ["heat", "rain"]
    markers.clear("rain")
    assert markers.marked_at("rain") is None and markers.pending() == ["heat"]


def _record(
    artifact_id: str, data_root: Path, status: PublicationStatus = PublicationStatus.UNPUBLISHED
) -> ArtifactRecord:
    return ArtifactRecord(
        artifact_id=artifact_id,
        dataset_id=f"{artifact_id}_data",
        dataset_name=artifact_id,
        variable="precip",
        variables=["precip"],
        format=ArtifactFormat.ICECHUNK,
        path=str(data_root / f"catalog/rasters/{artifact_id}/{artifact_id}.icechunk"),
        request_scope=ArtifactRequestScope(start="2026-01-01", end="2026-01-10", bbox=(1.0, 2.0, 3.0, 4.0)),
        coverage=ArtifactCoverage(
            temporal=CoverageTemporal(start="2026-01-01", end="2026-01-10"),
            spatial=CoverageSpatial(xmin=1.0, ymin=2.0, xmax=3.0, ymax=4.0),
        ),
        created_at=datetime(2026, 1, 11, tzinfo=UTC),
        publication=ArtifactPublication(status=PublicationStatus.UNPUBLISHED),
    )


def test_a_write_inside_another_commits_with_it_and_undoes_itself_when_it_fails(database: Path):
    """A store write inside another joins it; one that raises leaves nothing, though the outer write goes on."""
    with db.store_write() as outer:
        outer.execute("INSERT INTO state_meta VALUES ('outer', '1')")
        with db.store_write() as inner:
            inner.execute("INSERT INTO state_meta VALUES ('kept', '1')")
        with contextlib.suppress(OSError), db.store_write() as inner:
            inner.execute("INSERT INTO state_meta VALUES ('failed', '1')")
            raise OSError("the inner write failed")
    stored = {key for (key,) in db.connection().execute("SELECT key FROM state_meta")}
    assert {"outer", "kept"} <= stored and "failed" not in stored


def test_records_keep_the_list_a_mutation_leaves(database: Path):
    """Each mutation's list is what the next one reads, in its order: changed, added, moved and removed."""
    a, b, c = (_record(artifact_id, database) for artifact_id in ("a", "b", "c"))
    records.mutate_records(lambda records: records.extend([a, b, c]))
    published = b.model_copy(update={"publication": ArtifactPublication(status=PublicationStatus.PUBLISHED)})

    def publish(records: list[ArtifactRecord]) -> None:
        records[1] = published

    def move_to_end(records: list[ArtifactRecord]) -> None:
        records[:] = [record for record in records if record.artifact_id != "a"]
        records.append(a)  # as the upsert replaces a store's records

    expected = [a, b, c]
    for mutation, after in ((publish, [a, published, c]), (move_to_end, [published, c, a])):
        records.mutate_records(mutation)
        mutation(expected)
        assert expected == after and records.load_records() == after
    # One dataset's records, or one record, are read without the rest.
    assert records.dataset_records("b_data") == [published] and records.dataset_records("other") == []
    assert list(records.published_newest_first("b_data")) == [published]
    assert list(records.published_newest_first("a_data")) == [], "unpublished"
    assert records.load_record("a") == a and records.load_record("other") is None
    # Paths are stored relative to the data root, and the queried columns follow the record.
    assert (
        db.connection().execute("SELECT record FROM records WHERE artifact_id = 'a'").fetchone()[0].count(str(database))
        == 0
    )
    assert db.connection().execute("SELECT artifact_id, published FROM records ORDER BY seq").fetchall() == [
        ("b", 1),
        ("c", 0),
        ("a", 0),
    ]

    # Writing nothing changes nothing, a failed mutation leaves the records as they were, and an id is stored once.
    changes = db.connection().total_changes
    assert records.mutate_records(lambda records: len(records)) == 3
    assert db.connection().total_changes == changes

    def fail(records: list[ArtifactRecord]) -> None:
        records.clear()
        raise RuntimeError("refused")

    for mutation, error in ((fail, RuntimeError), (lambda records: records.append(a), ValueError)):
        with pytest.raises(error):
            records.mutate_records(mutation)
    assert records.load_records() == [published, c, a]


def test_access_policies_and_the_records_digest(database: Path, monkeypatch: pytest.MonkeyPatch):
    """A policy written by any process is read, and the digest follows both the records and the policies,
    including a write that passed its last lease check when the digest was asked for."""
    monkeypatch.setattr(access, "readers_can_sign_in", lambda: True)
    restricted = DatasetAccess(mode="restricted", readers=["token:caps"])
    digest = records.records_digest()
    assert access.restricted_datasets() == {}
    access.set_policy("rain", restricted)
    assert access.restricted_datasets() == {"rain": restricted}
    assert records.records_digest() != digest

    # Another process's write: its own connection, and none of this process's state.
    other = db.connect(db.database_path(database))
    with db.write_transaction(other):
        other.execute("INSERT INTO dataset_access VALUES ('heat', ?)", (restricted.model_dump_json(),))
        db.bump_version(other, access.VERSION_KEY)
    other.close()
    assert sorted(access.restricted_datasets()) == ["heat", "rain"]

    for dataset_id in ("heat", "rain"):
        access.set_policy(dataset_id, DatasetAccess(mode="unrestricted"))
    assert access.restricted_datasets() == {} and records.records_digest() == digest

    checked, commit, checks = threading.Event(), threading.Event(), []

    def pause_after_the_last_check() -> None:
        if threading.current_thread() is writer and len(checks) == 1:
            checked.set()
            commit.wait(10)
        checks.append(threading.current_thread())

    monkeypatch.setattr(writer_lease, "ensure_held", pause_after_the_last_check)
    writer = threading.Thread(
        target=records.mutate_records, args=(lambda records: records.append(_record("a", database)),)
    )
    writer.start()
    assert checked.wait(10)
    with ThreadPoolExecutor(1) as pool:
        taken = pool.submit(records.records_digest)
        time.sleep(0.2)
        assert not taken.done()  # waits for the write
        commit.set()
        writer.join(10)
        assert taken.result(10) != digest and taken.result() == records.records_digest()
