"""One writer per instance: the writer lease, taken by the server and by every store write."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Generator
from contextlib import closing
from pathlib import Path

import obstore
import pytest
from fastapi.testclient import TestClient

from open_geo_service import config as api_config
from open_geo_service import storage
from open_geo_service.features.services import refresh_feature_collection
from open_geo_service.ingestions import records as record_store
from open_geo_service.ingestions import services as ingestion_services
from open_geo_service.ingestions.processes import execute_ingestion
from open_geo_service.ingestions.schemas import PublicationStatus
from open_geo_service.jobs import store as job_store
from open_geo_service.jobs.models import JobRecord, JobStatus
from open_geo_service.jobs.service import reset_job_service
from open_geo_service.main import service
from open_geo_service.openeo.jobs import reset_openeo_job_service
from open_geo_service.pipelines.store import delete_record as delete_pipeline_record
from open_geo_service.shared.time import utc_now
from open_geo_service.stac.catalog_files import write_catalog
from open_geo_service.state import db
from open_geo_service.storage import s3_lease, writer_lease
from open_geo_service.storage.writer_lease import WriterLeaseHeld
from open_geo_service.tables.store import write_rows

from .conftest import CONNECT_WRITER, store_records
from .test_state_database import _record  # pyright: ignore[reportPrivateUsage]

_HOLD = """
import sys
from open_geo_service.storage import writer_lease
with writer_lease.hold("server", state=sys.argv[1] == "state"):
    print("held", flush=True)
    sys.stdin.read()
"""


def start_other_writer(*, state: bool = True) -> subprocess.Popen[str]:
    """Another process holding the lease of the configured data folder, until it is killed.

    Without *state*, as a writer of a release from before the state database holds it.
    """
    writer_lease.release_all()  # this process took it if an earlier step wrote a store
    process = subprocess.Popen(
        [sys.executable, "-c", _HOLD, "state" if state else "no state"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert process.stdout is not None and process.stdout.readline() == "held\n"
    return process


_FORK_AFTER_TAKING_THE_LEASE = """
import os, sys
from open_geo_service.storage import writer_lease
writer_lease.ensure_held()
writer_lease.dataset_lock("districts").acquire()
child = os.fork()
if child == 0:  # inherits the locked file and the held dataset lock, but is not the writer
    try:
        writer_lease.ensure_held()
    except writer_lease.WriterLeaseHeld:
        os._exit(0 if not writer_lease._dataset_locks else 2)
    os._exit(1)
sys.exit(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]))
"""


@pytest.fixture
def other_writer() -> Generator[subprocess.Popen[str]]:
    process = start_other_writer()
    yield process
    process.kill()
    process.wait()


@pytest.fixture(autouse=True)
def _live_job_services() -> Generator[None]:
    yield
    # The lifespan shuts the job services down; later tests in this process need live ones.
    reset_job_service()
    reset_openeo_job_service()


# The server runs threads; the forked child only checks the lease.
@pytest.mark.filterwarnings("ignore:This process .* is multi-threaded, use of fork:DeprecationWarning")
def test_a_second_writer_is_refused_until_the_first_exits(other_writer: subprocess.Popen[str]) -> None:
    with pytest.raises(WriterLeaseHeld, match=rf"server \(pid {other_writer.pid} on .+\) is already writing"):
        with TestClient(service):
            pass

    other_writer.kill()  # a crash: the operating system releases the lock
    other_writer.wait()
    if hasattr(os, "fork"):
        # In a fresh process that forks before starting any thread: forking this one, which runs
        # Icechunk's and obstore's threads, can crash the child before it checks anything.
        forked = subprocess.run([sys.executable, "-c", _FORK_AFTER_TAKING_THE_LEASE], capture_output=True, text=True)
        # 1: the child was let write beside its parent; 2: it kept the parent's dataset locks.
        assert forked.returncode == 0, f"exit {forked.returncode}: {forked.stderr}"
    with TestClient(service) as client:
        assert client.get("/info").status_code == 200

    # Kept after shutdown, while job workers stopped without waiting may still write.
    takeover = subprocess.run(
        [sys.executable, "-c", "from open_geo_service.storage import writer_lease; writer_lease.ensure_held()"],
        capture_output=True,
        text=True,
    )
    assert takeover.returncode != 0 and "server (pid" in takeover.stderr


@pytest.fixture
def interrupted_job() -> JobRecord:
    """A job the writer was running, recorded before it starts."""
    return job_store.create_job_record(
        JobRecord(job_id="interrupted", process_id="ingestion", status=JobStatus.RUNNING, created_at=utc_now())
    )


def test_only_the_writer_writes_and_a_reader_runs_beside_it(
    interrupted_job: JobRecord, other_writer: subprocess.Popen[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # A script or notebook on the host, writing each kind of data and a record without taking the lease first.
    refused = rf"server \(pid {other_writer.pid} on .+\) is already writing"
    with pytest.raises(WriterLeaseHeld, match=refused):
        execute_ingestion(dataset_id="chirps3_precipitation_daily", start="2026-01-01", end="2026-01-02")
    with pytest.raises(WriterLeaseHeld, match=refused):
        refresh_feature_collection(
            template={"id": "districts", "name": "Districts"}, features={"type": "FeatureCollection", "features": []}
        )
    with pytest.raises(WriterLeaseHeld, match=refused):
        write_rows(dataset_id="precip_districts", collection_id="districts", rows=[], period_type="monthly")
    with pytest.raises(WriterLeaseHeld, match=refused):
        job_store.upsert_job_record(interrupted_job.model_copy(update={"status": JobStatus.FAILED}))
    with pytest.raises(WriterLeaseHeld, match=refused):
        delete_pipeline_record("monthly_export")

    monkeypatch.setattr(api_config, "is_reader", lambda: True)
    with TestClient(service) as client:
        assert client.get("/info").json()["role"] == "reader"
        assert job_store.get_job_record("interrupted") == interrupted_job, "the writer's job is left to the writer"
        with pytest.raises(WriterLeaseHeld, match="This server is a reader"):
            job_store.upsert_job_record(interrupted_job.model_copy(update={"status": JobStatus.FAILED}))

    # Started before the writer has created the state database: it starts, and is unavailable,
    # saying why, creating none.
    monkeypatch.setattr(api_config, "get_data_root", lambda: tmp_path / "data")
    with TestClient(service) as client:
        refused = client.get("/datasets")
        assert refused.status_code == 503 and "the writer creates it" in refused.json()["detail"]
        assert str(tmp_path) not in refused.text, "an anonymous caller is not told where the data folder is"
        # Alive, and not ready, which the container's health check reads.
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 503
        # The catalog is the writer's to write; until then there is none, as on a static host.
        assert client.get("/stac/catalog.json").status_code == 404
        assert list(tmp_path.iterdir()) == []

    # A script that only reads there is told the same, and takes no lease, which would keep the writer from starting.
    monkeypatch.setattr(api_config, "is_reader", lambda: False)
    monkeypatch.setattr(db, "_connect_writer", CONNECT_WRITER)
    with pytest.raises(db.StateDatabaseUnavailable, match="the writer creates it"):
        record_store.load_records()
    assert list(tmp_path.iterdir()) == []


def test_opening_a_store_drops_only_the_concurrent_commits_warning(tmp_path: Path) -> None:
    # A fresh process: Icechunk emits each of these warnings once per process. Every store open
    # goes through the storage package, whose import routes the logs.
    script = (
        "import open_geo_service.startup, open_geo_service.storage, icechunk, sys\n"
        "icechunk.Repository.create(icechunk.local_filesystem_storage(sys.argv[1]))\n"
        "icechunk.Repository.open(icechunk.local_filesystem_storage(sys.argv[1]))\n"
    )
    opened = subprocess.run([sys.executable, "-c", script, str(tmp_path)], capture_output=True, text=True, check=True)

    assert "conditional PUT is enabled" in opened.stderr, "Icechunk's other warnings still show"
    assert "concurrent commits" not in opened.stderr
    assert "WARNING" not in opened.stderr, "importing GeoService leaves the root logger to the application"


_FEATURE = {
    "type": "Feature",
    "id": "D1",
    "properties": {"id": "D1", "name": "D1"},
    "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]},
}

_WRITE_TO_THE_BUCKET = """
import json, sys, time
from pathlib import Path
from open_geo_service import config
from open_geo_service.storage import writer_lease
from open_geo_service.storage import s3_lease

config.get_data_root = lambda: Path(sys.argv[1])
config.get_storage = lambda: json.loads(sys.argv[2])
for name, seconds in json.loads(sys.argv[3]).items():
    setattr(s3_lease, name, seconds)
started = time.monotonic()
writer_lease.ensure_held("server")
print(f"held after {time.monotonic() - started:.1f} s", flush=True)
sys.stdin.read()
"""

_QUICK_LEASE = {"RENEW_SECONDS": 0.5, "STOP_SECONDS": 2.0}


@pytest.mark.parametrize("next_instance", ["same", "another"])
def test_a_write_whose_lease_is_released_while_it_runs_is_refused_and_blocks_no_one(
    next_instance: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A write never takes the lease inside itself, which would deadlock with a thread taking it (CLIM-2179).

    As between tests: a thread a test left running is mid-write when the lease is released, and
    the next test's first write takes the lease, of the same data folder or of another one. Either
    way the write checks the lease of the folder it opened, and is refused.
    """
    store_records([_record("rain-1", "rain", PublicationStatus.PUBLISHED)])
    before = record_store.load_records()
    inside, finish = threading.Event(), threading.Event()
    refused: list[BaseException] = []
    joined: list[BaseException] = []

    def paused_mutation(records: list[ingestion_services.ArtifactRecord]) -> None:
        inside.set()
        finish.wait(10)
        try:
            with db.store_write():  # a write joining this one
                pass
        except WriterLeaseHeld as exc:
            joined.append(exc)
        records.clear()

    def write_in_flight() -> None:
        try:
            record_store.mutate_records(paused_mutation)
        except BaseException as exc:  # noqa: BLE001 - whatever ends it is what the test checks
            refused.append(exc)

    taken: list[BaseException | None] = []

    def take_the_lease() -> None:
        try:
            writer_lease.ensure_held()
            taken.append(None)
        except BaseException as exc:  # noqa: BLE001
            taken.append(exc)

    writing = threading.Thread(target=write_in_flight)
    taking = threading.Thread(target=take_the_lease)
    with monkeypatch.context() as patched:
        try:
            writing.start()
            assert inside.wait(10), "the write reached its records"
            writer_lease.release_all()
            if next_instance == "another":
                patched.setattr(api_config, "get_data_root", lambda: tmp_path)
            taking.start()
            if next_instance == "another":
                taking.join(timeout=10)  # another folder's database, so nothing the write holds stops it
            deadline = time.monotonic() + 5
            while (
                taking.is_alive()
                and not writer_lease._held_mutex.locked()  # pyright: ignore[reportPrivateUsage]
                and time.monotonic() < deadline
            ):
                time.sleep(0.01)
            started = time.monotonic()
            finish.set()
            taking.join(timeout=db.BUSY_TIMEOUT_SECONDS + 5)
        finally:
            finish.set()
            for thread in (writing, taking):
                if thread.ident is not None:
                    thread.join(timeout=10)
    assert not writing.is_alive() and not taking.is_alive()
    assert taken == [None] and time.monotonic() - started < db.BUSY_TIMEOUT_SECONDS
    assert len(joined) == 1 and [type(exc) for exc in refused] == [WriterLeaseHeld]
    assert record_store.load_records() == before, "the refused write was rolled back"


def test_one_writer_holds_a_bucket_across_machines(
    s3_backend: dict[str, object], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Writers with a data folder each, as on several machines, sharing one bucket: only the lease there decides."""
    for name, seconds in _QUICK_LEASE.items():
        monkeypatch.setattr(s3_lease, name, seconds)
    here = tmp_path / "here"
    monkeypatch.setattr(api_config, "get_data_root", lambda: here)
    writer_lease.release_all()

    def other_machine(**env: str) -> subprocess.Popen[str]:
        """Another writer of the bucket, with an empty data folder, once it holds the lease."""
        process = subprocess.Popen(
            [sys.executable, "-c", _WRITE_TO_THE_BUCKET, str(tmp_path / "there"), json.dumps(s3_backend)]
            + [json.dumps(_QUICK_LEASE)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            env={**os.environ, **env},
        )
        assert process.stdout is not None
        assert process.stdout.readline().startswith("held after ")
        return process

    # A server elsewhere, run as a deployment runs it, and stopped as `docker stop` stops it.
    config = tmp_path / "there.yaml"
    config.write_text(
        json.dumps({"extent": {"bbox": [-13.5, 6.9, -10.1, 10.0]}, "data_dir": "there", "storage": s3_backend})
    )
    there = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "open_geo_service.main:service", "--port", "0"],
        stderr=subprocess.PIPE,
        text=True,
        env={**os.environ, "GEOSERVICE_CONFIG": str(config)},
    )
    try:
        assert there.stderr is not None
        while "Application startup complete" not in (line := there.stderr.readline()):
            assert line, "the server stopped before it started"
        with pytest.raises(WriterLeaseHeld, match=rf"server \(pid {there.pid} on .+\) holds the writer lease"):
            writer_lease.ensure_held()
    finally:
        # SIGTERM: uvicorn shuts down, then raises the signal again, so the process ends with no
        # `atexit`. Its lease is released with its records (none) when its services stop.
        there.terminate()
        there.wait()
    # So the next writer with the same records takes it at once.
    writer_lease.ensure_held()
    refresh_feature_collection(
        template={"id": "districts", "name": "Districts", "id_property": "id", "name_property": "name"},
        features={"type": "FeatureCollection", "features": [_FEATURE]},
    )
    write_catalog()  # after every records write in a writer; turned off in the tests

    # Writes in flight when the writer stops: a bucket write past its lease check, and a record
    # write. A release that cannot wait for the bucket write leaves the lease unreleased; the one
    # at exit releases it once the bucket write has landed, with the digest of the records as they
    # are then. The record write, its commit's lease check refused, leaves them as they were.
    settings = storage.backend_settings()
    assert settings is not None
    inside, finish = threading.Event(), threading.Event()
    put_inside, finish_put = threading.Event(), threading.Event()
    put = obstore.put

    def paused_put(store: object, key: str, *args: object, **kwargs: object) -> object:
        if key.endswith("paused.json"):
            put_inside.set()
            finish_put.wait()
        return put(store, key, *args, **kwargs)  # pyright: ignore[reportArgumentType, reportCallIssue, reportUnknownVariableType]

    refused: list[WriterLeaseHeld] = []

    def paused_mutation(records: list[ingestion_services.ArtifactRecord]) -> None:
        inside.set()
        finish.wait()
        records.clear()

    def write_in_flight() -> None:
        try:
            record_store.mutate_records(paused_mutation)
        except WriterLeaseHeld as exc:
            refused.append(exc)

    def lease_left() -> dict[str, object]:
        return json.loads(bytes(obstore.get(storage.s3.store(settings), s3_lease.KEY).bytes()))

    monkeypatch.setattr(storage.s3.obstore, "put", paused_put)
    writing = threading.Thread(target=write_in_flight)
    putting = threading.Thread(target=storage.objects().put, args=("catalog/paused.json", b"{}"))
    stopping = threading.Thread(target=writer_lease.release_buckets)
    releasing = threading.Thread(target=writer_lease.release_buckets)
    try:
        writing.start()
        putting.start()
        inside.wait()
        put_inside.wait()
        with monkeypatch.context() as hurried:
            hurried.setattr(s3_lease, "DRAIN_SECONDS", 0.2)
            stopping.start()
            stopping.join(timeout=5)  # one that went on to the digest would wait for the record write
        assert not stopping.is_alive(), "the release did not wait for the bucket write"
        assert lease_left()["released_records"] is None
        finish_put.set()
        putting.join()
        releasing.start()  # as at exit
    finally:
        finish_put.set()  # never leave a write waiting, or the session cannot end
        finish.set()
        for thread in (putting, writing, stopping, releasing):
            if thread.ident is not None:
                thread.join()
    assert storage.exists(here / "catalog" / "paused.json")
    assert refused and ingestion_services._load_records(), "the record write was rolled back"
    assert lease_left()["released_records"] == record_store.records_digest()
    with pytest.raises(WriterLeaseHeld, match="releasing the writer lease"), db.store_write():
        pass
    writer_lease.release_all()

    # An instance from before the database: its lease names the digest of its JSON records, which
    # no database's digest matches. The upgrade's one-time step: remove the lease, then start once
    # with the takeover setting, which a catalog without a lease needs (docs/instance_guide.md).
    with closing(sqlite3.connect(here / db.DATABASE_NAME)) as left:
        stored = [json.loads(row[0]) for row in left.execute("SELECT record FROM records ORDER BY seq")]
    upgraded = tmp_path / "upgraded"
    (upgraded / "artifacts").mkdir(parents=True)
    (upgraded / "artifacts" / "records.json").write_text(json.dumps(stored, indent=2))
    file_digest = hashlib.sha256((upgraded / "artifacts" / "records.json").read_bytes()).hexdigest()
    lease = json.dumps({**lease_left(), "released_records": file_digest}).encode()
    obstore.put(storage.s3.store(settings), s3_lease.KEY, lease)
    monkeypatch.setattr(api_config, "get_data_root", lambda: upgraded)
    with pytest.raises(WriterLeaseHeld, match="records are not those"):
        writer_lease.ensure_held()
    obstore.delete(storage.s3.store(settings), s3_lease.KEY)
    with pytest.raises(WriterLeaseHeld, match="catalog but no writer lease"):
        writer_lease.ensure_held()
    with monkeypatch.context() as asking:
        asking.setenv(writer_lease.TAKE_OVER_ENV, "1")
        writer_lease.ensure_held()
    writer_lease.release_all()
    assert lease_left()["released_records"] == record_store.records_digest()

    # A replacement with an empty data_dir is refused at startup, before it rewrites the catalog
    # from no records and so removes the dataset from it; asking for a takeover changes nothing,
    # as its records are known to differ.
    empty = tmp_path / "empty"
    monkeypatch.setattr(api_config, "get_data_root", lambda: empty)
    with pytest.raises(WriterLeaseHeld, match="records are not those"), TestClient(service):
        pass
    with monkeypatch.context() as asking:
        asking.setenv(writer_lease.TAKE_OVER_ENV, "1")
        with pytest.raises(WriterLeaseHeld, match="does not override"), TestClient(service):
            pass
    assert storage.exists(empty / "catalog" / "vectors" / "districts" / "collection.json")

    # A lease never released, as after a crash, is taken over only when asked. The crashed
    # writer started with the records the last one left, as a writer moved between machines does.
    with (
        closing(sqlite3.connect(here / db.DATABASE_NAME)) as left,
        closing(sqlite3.connect(tmp_path / "there" / db.DATABASE_NAME)) as started,
    ):
        left.backup(started)
    there = other_machine()
    there.kill()
    there.wait()
    with pytest.raises(WriterLeaseHeld, match="has not released it"):
        writer_lease.ensure_held()
    monkeypatch.setenv(writer_lease.TAKE_OVER_ENV, "1")
    writer_lease.ensure_held()

    # This writer sleeps, as a laptop does: no renewals, and a monotonic clock that stood still
    # while the wall clock went on. Its next write is refused at once on waking.
    writer_lease._held[empty].bucket._stop.set()  # pyright: ignore[reportOptionalMemberAccess, reportPrivateUsage]
    woke = time.time() + 120
    with monkeypatch.context() as asleep:
        asleep.setattr(s3_lease.time, "time", lambda: woke)
        with pytest.raises(WriterLeaseHeld, match="could not renew the writer lease"):
            writer_lease.ensure_held()
