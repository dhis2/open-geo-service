"""The provenance a dataset written by an openEO job records, taken from that job."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from open_geo_service.openeo.job_store import store_get_job

if TYPE_CHECKING:
    from open_geo_service.ingestions.schemas import ArtifactProvenance


def job_provenance(
    job_id: str, execution: dict[str, Any] | None = None, *, pipeline_id: str | None = None
) -> ArtifactProvenance:
    """How job *job_id* produced a dataset: its execution evidence and the process it ran.

    The process is copied from the job record, which can be deleted while the dataset stays;
    it is None when the job is already gone.
    """
    from open_geo_service import __version__
    from open_geo_service.ingestions.schemas import ArtifactProvenance

    job = store_get_job(job_id)
    return ArtifactProvenance(
        producer_job_id=job_id,
        execution=execution,
        process=(job.process or None) if job is not None else None,
        ogs_version=__version__,
        pipeline_id=pipeline_id,
    )
