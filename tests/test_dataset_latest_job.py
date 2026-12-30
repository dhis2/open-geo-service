"""The latest job writing a dataset, of either kind: `GET /datasets/{id}/latest-job`, `pending` on `GET /datasets`."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import icechunk
import pytest
from fastapi.testclient import TestClient

from open_geo_service.derivations.service import trigger_id
from open_geo_service.jobs import store as jobs_store
from open_geo_service.jobs.models import JobError, JobProgress, JobRecord, JobStatus
from open_geo_service.openeo.job_store import store_create_job
from open_geo_service.openeo.schemas import OpenEOJobRecord, OpenEOJobStatus
from open_geo_service.storage import layout
from tests.conftest import store_records
from tests.test_authentication import (
    CLIENT_SECRET,
    OPERATOR_SECRET,
    _bearer,  # pyright: ignore[reportPrivateUsage]
    _turn_on,  # pyright: ignore[reportPrivateUsage]
)
from tests.test_datasets import _artifact  # pyright: ignore[reportPrivateUsage]


def _native(job_id: str, minute: int, status: JobStatus, request: dict[str, Any], **fields: Any) -> None:
    jobs_store.create_job_record(
        JobRecord(
            job_id=job_id,
            process_id="ingestion",
            status=status,
            created_at=datetime(2026, 12, 1, 10, minute, tzinfo=UTC),
            request=request,
            **fields,
        )
    )


def _derivation(job_id: str, minute: int, status: OpenEOJobStatus, output: str, **fields: Any) -> None:
    store_create_job(
        OpenEOJobRecord(
            id=job_id,
            status=status,
            created=datetime(2026, 12, 1, 10, minute, tzinfo=UTC),
            trigger_id=trigger_id(output),
            **fields,
        )
    )


def test_the_job_at_work_comes_first_then_how_the_last_one_ended(client: TestClient) -> None:
    """For a dataset that does not exist yet, as its first ingestion is followed."""

    def latest(dataset_id: str = "rain") -> Any:
        response = client.get(f"/datasets/{dataset_id}/latest-job")
        assert response.status_code == 200, response.text
        return response.json()

    rain = {"dataset_id": "rain"}
    assert latest() is None
    _native("other", 0, JobStatus.SUCCESSFUL, {"dataset_id": "rainfall"})
    assert latest() is None

    refused = JobError(type="HTTPStatusError", message="The provider answered 401")
    _native("first", 1, JobStatus.FAILED, rain, error=refused)
    _native("second", 2, JobStatus.CANCELLED, rain)
    failed = latest()
    assert (failed["job_id"], failed["status"], failed["error"]) == ("first", "failed", refused.message)
    assert failed["href"] == "/ingestions/jobs/first"

    asked = {**rain, "start": "2026-01", "end": None}
    _native("third", 3, JobStatus.RUNNING, asked, progress=JobProgress(percent=40, message="Fetching"))
    _native("fourth", 4, JobStatus.ACCEPTED, rain)
    running = latest()
    assert (running["job_id"], running["process"], running["error"]) == ("third", "ingestion", None)
    assert running["progress"]["percent"] == 40 and running["progress"]["message"] == "Fetching"
    assert (running["start"], running["end"]) == ("2026-01", None)

    # A feature collection's refresh names its collection.
    _native("refresh", 5, JobStatus.SUCCESSFUL, {"collection_id": "districts"})
    refresh = latest("districts")
    assert (refresh["job_id"], refresh["changes"]) == ("refresh", None)

    # Whether a dataset without dates was written again, or which of a table's periods were, is not recorded.
    temporal = {"start": "2026-01", "end": "2026-03"}
    elevation = {"item_type": "coverage", "extent": {"temporal": {"start": None, "end": None}}}
    _native("static", 6, JobStatus.SUCCESSFUL, {"dataset_id": "elevation"}, result={"dataset": elevation})
    assert latest("elevation")["changes"] is None
    cases = {"item_type": "table", "extent": {"temporal": temporal}}
    _native("table", 7, JobStatus.SUCCESSFUL, {"dataset_id": "cases"}, result={"dataset": cases})
    assert latest("cases")["changes"] is None


def test_a_job_is_followed_by_every_reader_and_its_failure_explained_to_operators(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _turn_on(monkeypatch)
    _derivation("run-1", 1, OpenEOJobStatus.ERROR, "anomaly", error_message="rain has no 2026-02")
    _derivation("elsewhere", 2, OpenEOJobStatus.RUNNING, "anomaly_2")

    def latest(secret: str, dataset_id: str = "anomaly") -> Any:
        return client.get(f"/datasets/{dataset_id}/latest-job", headers=_bearer(secret)).json()

    seen = latest(OPERATOR_SECRET)
    assert (seen["job_id"], seen["href"], seen["process"]) == ("run-1", "/jobs/run-1", "derivation")
    assert (seen["status"], seen["error"]) == ("failed", "rain has no 2026-02")
    assert latest(CLIENT_SECRET) == {**seen, "error": None}

    # The message can name a provider's address or a path on the server.
    refused = JobError(type="HTTPStatusError", message="https://provider.example/key answered 401")
    _native("ingestion", 1, JobStatus.FAILED, {"dataset_id": "rain"}, error=refused)
    seen = latest(OPERATOR_SECRET, "rain")
    assert seen["error"] == refused.message
    assert latest(CLIENT_SECRET, "rain") == {**seen, "error": None}

    _derivation("run-2", 3, OpenEOJobStatus.QUEUED, "anomaly")
    assert latest(CLIENT_SECRET)["status"] == "accepted"


def test_the_listing_names_what_is_being_added_or_failed_to_be(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    _turn_on(monkeypatch)
    # After authentication, whose configuration the fixture keeps.
    anomaly = request.getfixturevalue("derived_templates")["anomaly"]
    operator = _bearer(OPERATOR_SECRET)

    def pending(secret: str = OPERATOR_SECRET) -> dict[str, str]:
        listed = client.get("/datasets", headers=_bearer(secret)).json()["pending"]
        return {item["id"]: item["status"] for item in listed}

    monthly, daily, divisions = "chirps3_precipitation_monthly", "chirps3_precipitation_daily", "overture_divisions"
    assert pending() == {}
    _native("retried", 1, JobStatus.FAILED, {"dataset_id": monthly})
    _native("again", 2, JobStatus.RUNNING, {"dataset_id": monthly})
    _native("refresh", 3, JobStatus.FAILED, {"collection_id": divisions})
    _native("stopped", 4, JobStatus.CANCELLED, {"collection_id": divisions})
    _derivation("run", 5, OpenEOJobStatus.ERROR, anomaly)
    # Not a data source here: a table saved from an export, or a template since removed.
    _native("table", 6, JobStatus.FAILED, {"dataset_id": "saved_table"})
    # Added after a failure, then deleted.
    _native("deleted-1", 7, JobStatus.FAILED, {"dataset_id": "worldpop_population_global2_100m"})
    _native("deleted-2", 8, JobStatus.SUCCESSFUL, {"dataset_id": "worldpop_population_global2_100m"})
    # Held, though its last sync failed.
    store = layout.raster_store(daily)
    store.parent.mkdir(parents=True)
    icechunk.Repository.create(icechunk.local_filesystem_storage(str(store)))
    held = _artifact(artifact_id="held").model_copy(update={"path": str(store), "asset_paths": [str(store)]})
    store_records([held])
    _native("sync", 9, JobStatus.FAILED, {"dataset_id": daily})

    assert pending() == {monthly: "adding", divisions: "failed", anomaly: "failed"}
    listing = client.get("/datasets", headers=operator).json()
    assert [item["dataset_id"] for item in listing["items"]] == [daily]
    assert listing["pending"][-1] == {
        "id": anomaly,
        "name": "Rainfall monthly anomaly",
        "itemType": "coverage",
        "status": "failed",
    }
    # A failure is for those who can act on it, and a restricted dataset for its readers.
    assert pending(CLIENT_SECRET) == {monthly: "adding"}
    access = {"mode": "restricted", "readers": []}
    assert client.put(f"/datasets/{monthly}/access", json=access, headers=operator).status_code == 200
    assert pending(CLIENT_SECRET) == {}
    assert monthly in pending()
