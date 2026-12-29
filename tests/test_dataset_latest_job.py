"""`GET /datasets/{id}/latest-job`: the job a dataset's page follows, of either job kind."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from open_geo_service.derivations.service import trigger_id
from open_geo_service.jobs import store as jobs_store
from open_geo_service.jobs.models import JobError, JobProgress, JobRecord, JobStatus
from open_geo_service.openeo.job_store import store_create_job
from open_geo_service.openeo.schemas import OpenEOJobRecord, OpenEOJobStatus
from tests.test_authentication import (
    CLIENT_SECRET,
    OPERATOR_SECRET,
    _bearer,  # pyright: ignore[reportPrivateUsage]
    _turn_on,  # pyright: ignore[reportPrivateUsage]
)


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
    assert latest("districts")["job_id"] == "refresh"


def test_a_recipes_run_is_followed_by_every_reader_and_explained_to_operators(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _turn_on(monkeypatch)
    _derivation("run-1", 1, OpenEOJobStatus.ERROR, "anomaly", error_message="rain has no 2026-02")
    _derivation("elsewhere", 2, OpenEOJobStatus.RUNNING, "anomaly_2")

    def latest(secret: str) -> Any:
        return client.get("/datasets/anomaly/latest-job", headers=_bearer(secret)).json()

    seen = latest(OPERATOR_SECRET)
    assert (seen["job_id"], seen["href"], seen["process"]) == ("run-1", "/jobs/run-1", "derivation")
    assert (seen["status"], seen["error"]) == ("failed", "rain has no 2026-02")
    # /jobs/run-1 is refused to anyone else, so why it failed is too.
    assert client.get("/jobs/run-1", headers=_bearer(CLIENT_SECRET)).status_code == 404
    assert latest(CLIENT_SECRET) == {**seen, "error": None}

    _derivation("run-2", 3, OpenEOJobStatus.QUEUED, "anomaly")
    assert latest(CLIENT_SECRET)["status"] == "accepted"
