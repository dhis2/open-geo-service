"""The latest job that wrote a dataset, of either job kind, for its page to follow (`GET /datasets/{id}/latest-job`)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from open_geo_service.auth.tokens import Principal
from open_geo_service.derivations.service import trigger_id
from open_geo_service.ingestions.job_submission import INGESTION_JOB_HREF_BASE
from open_geo_service.jobs.models import JobProgress, JobRecord, JobStatus
from open_geo_service.jobs.store import list_dataset_job_records
from open_geo_service.openeo.job_store import store_list_triggered_jobs
from open_geo_service.openeo.schemas import OpenEOJobRecord, OpenEOJobStatus
from open_geo_service.state import db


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
    error: str | None = Field(
        default=None,
        description="Why a failed job failed; null for a caller the job itself does not show it to.",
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


def latest_job(dataset_id: str, caller: Principal) -> DatasetJob | None:
    """The job running or waiting to write *dataset_id*, or else the last to end; None when there is none.

    The dataset need not exist yet: a first ingestion is followed, and a failed one explained,
    before there is anything else to show. The caller must already be allowed to read the dataset.
    """
    jobs = [_native(record) for record in list_dataset_job_records(dataset_id)]
    jobs += [_derivation(record, caller) for record in store_list_triggered_jobs(trigger_id(dataset_id))]
    return max(jobs, key=lambda job: (_RANK.get(job.status, 1), db.utc_text(job.created_at)), default=None)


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
        error=record.error.message if record.error is not None else None,
    )


def _derivation(record: OpenEOJobRecord, caller: Principal) -> DatasetJob:
    failed = record.status is OpenEOJobStatus.ERROR
    return DatasetJob(
        job_id=record.id,
        href=f"/jobs/{record.id}",
        process="derivation",
        status=_STATUS[record.status],
        created_at=record.created,
        progress=JobProgress(),
        # `/jobs/{id}` and its logs answer only the job's owner and operators, so its error does too.
        error=record.error_message if failed and caller.may_access(record.owner) else None,
    )
