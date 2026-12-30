"""The latest job that wrote a dataset, of either job kind, for its page to follow (`GET /datasets/{id}/latest-job`)."""

from __future__ import annotations

from collections.abc import Set
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from open_geo_service.auth.tokens import Principal, Tier
from open_geo_service.derivations.service import TRIGGER_PREFIX, trigger_id
from open_geo_service.ingestions.job_submission import INGESTION_JOB_HREF_BASE
from open_geo_service.ingestions.processes import update_intervals
from open_geo_service.ingestions.schemas import DatasetItemType
from open_geo_service.jobs.models import DATASET_UPDATED_EVENT_TYPE, JobProgress, JobRecord, JobStatus
from open_geo_service.jobs.store import list_dataset_ids_with_status, list_dataset_job_records
from open_geo_service.openeo.job_store import store_list_trigger_ids_with_status, store_list_triggered_jobs
from open_geo_service.openeo.schemas import OpenEOJobRecord, OpenEOJobStatus
from open_geo_service.state import db


class PeriodRange(BaseModel):
    """Consecutive periods, both ends included."""

    start: str
    end: str


class DatasetJob(BaseModel):
    """The latest job writing a dataset: an ingestion, sync, refresh or table save, or a run of its recipe."""

    job_id: str = Field(description="The job's id.")
    href: str = Field(description="Where the job itself is; a recipe's run is an openEO job, for operators only.")
    process: str = Field(description="What the job does, such as 'ingestion', 'sync' or 'derivation'.")
    status: JobStatus = Field(description="The job's status, in the terms of `/ingestions/jobs` for either kind.")
    created_at: datetime = Field(description="When the job was created.")
    start: str | None = Field(
        default=None, description="The first period asked for; null for none, and for a sync or a recipe's run."
    )
    end: str | None = Field(
        default=None, description="The last period asked for; null for the latest, and for a recipe's run."
    )
    progress: JobProgress = Field(description="How far the job is; empty for a recipe's run, which reports none.")
    changes: list[PeriodRange] | None = Field(
        default=None,
        description=(
            "The periods a successful ingestion or sync wrote, empty when it had no new data to write; null for "
            "any other job, and where the periods are not known: a dataset without dates, or a table ingested by range."
        ),
    )
    error: str | None = Field(
        default=None,
        description="Why a failed job failed; null for a caller who is not an operator.",
    )


_STATUS = {
    OpenEOJobStatus.CREATED: JobStatus.ACCEPTED,
    OpenEOJobStatus.QUEUED: JobStatus.ACCEPTED,
    OpenEOJobStatus.RUNNING: JobStatus.RUNNING,
    OpenEOJobStatus.FINISHED: JobStatus.SUCCESSFUL,
    OpenEOJobStatus.ERROR: JobStatus.FAILED,
    OpenEOJobStatus.CANCELED: JobStatus.CANCELLED,
}

# What a reader wants to know first: the job at work, then one waiting to start, then how the last
# one ended. A cancelled job settles nothing, so it does not hide the failure before it.
_RANK = {JobStatus.RUNNING: 3, JobStatus.RETRYING: 3, JobStatus.ACCEPTED: 2, JobStatus.CANCELLED: 0}


_WRITES_PERIODS = frozenset({"ingestion", "sync", "scheduled-sync"})
_ACTIVE = frozenset({JobStatus.ACCEPTED, JobStatus.RUNNING, JobStatus.RETRYING})


def latest_job(dataset_id: str, caller: Principal) -> DatasetJob | None:
    """The job running or waiting to write *dataset_id*, or else the last to end; None when there is none.

    The dataset need not exist yet: a first ingestion is followed before there is anything else to
    show. The caller must already be allowed to read the dataset. Only an operator is told why a job
    failed, since the message can name a provider's address or a path on the server.
    """
    job = _latest_jobs({dataset_id}).get(dataset_id)
    if job is None or caller.tier is Tier.OPERATOR:
        return job
    return job.model_copy(update={"error": None})


def _latest_jobs(dataset_ids: Set[str]) -> dict[str, DatasetJob]:
    """The latest job of each of *dataset_ids* that has one, read together."""
    jobs: list[tuple[str, DatasetJob]] = []
    for record in list_dataset_job_records(dataset_ids):
        named = {record.request.get("dataset_id"), record.request.get("collection_id")}
        jobs += [(dataset_id, _native(record)) for dataset_id in dataset_ids & named]
    outputs = {trigger_id(dataset_id): dataset_id for dataset_id in dataset_ids}
    for run in store_list_triggered_jobs(outputs):
        jobs.append((outputs[run.trigger_id or ""], _derivation(run)))
    # In the order of the rule, so the last of each dataset is its latest.
    return dict(sorted(jobs, key=lambda item: (_RANK.get(item[1].status, 1), db.utc_text(item[1].created_at))))


def datasets_with_active_jobs() -> set[str]:
    """The ids that a job is running or waiting to write."""
    return _datasets_with_status(_ACTIVE)


def datasets_whose_latest_job_failed(*, besides: Set[str]) -> set[str]:
    """The ids whose latest job failed, without *besides*, whose jobs are not read."""
    failed = _datasets_with_status({JobStatus.FAILED}) - besides
    if not failed:
        return set()
    return {id_ for id_, job in _latest_jobs(failed).items() if job.status is JobStatus.FAILED}


def _datasets_with_status(statuses: Set[JobStatus]) -> set[str]:
    triggers = store_list_trigger_ids_with_status([own for own, status in _STATUS.items() if status in statuses])
    outputs = {trigger.removeprefix(TRIGGER_PREFIX) for trigger in triggers if trigger.startswith(TRIGGER_PREFIX)}
    return list_dataset_ids_with_status(statuses) | outputs


def _native(record: JobRecord) -> DatasetJob:
    return DatasetJob(
        job_id=record.job_id,
        href=f"{INGESTION_JOB_HREF_BASE}/{record.job_id}",
        process=record.process_id,
        status=record.status,
        created_at=record.created_at,
        start=record.request.get("start"),
        end=record.request.get("end"),
        progress=record.progress,
        changes=_changes(record),
        error=record.error.message if record.error is not None else None,
    )


def _changes(record: JobRecord) -> list[PeriodRange] | None:
    """The periods *record* wrote, by the update it announced; it announces none when it wrote nothing."""
    if record.status is not JobStatus.SUCCESSFUL or record.process_id not in _WRITES_PERIODS:
        return None
    result: Any = record.result
    dataset: Any = result.get("dataset") if isinstance(result, dict) else None
    # Without dates, a job that wrote the dataset again announces nothing either.
    if not isinstance(dataset, dict) or not (dataset["extent"]["temporal"] or {}).get("end"):
        return None
    # A table's ingestion announces its whole coverage, whichever of its periods it replaced.
    if record.process_id == "ingestion" and dataset["item_type"] == DatasetItemType.TABLE:
        return None
    updates = [event.data for event in record.events if event.type == DATASET_UPDATED_EVENT_TYPE]
    return [PeriodRange(start=start, end=end) for data in updates for start, end in update_intervals(data)]


def _derivation(record: OpenEOJobRecord) -> DatasetJob:
    return DatasetJob(
        job_id=record.id,
        href=f"/jobs/{record.id}",
        process="derivation",
        status=_STATUS[record.status],
        created_at=record.created,
        progress=JobProgress(),
        error=record.error_message if record.status is OpenEOJobStatus.ERROR else None,
    )
