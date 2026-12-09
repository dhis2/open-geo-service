"""The provenance a dataset written by an openEO job records, taken from that job."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit, urlunsplit

from open_geo_service.openeo.job_store import store_get_job

if TYPE_CHECKING:
    from open_geo_service.ingestions.schemas import ArtifactProvenance


def job_provenance(
    job_id: str, execution: dict[str, Any] | None = None, *, pipeline_id: str | None = None
) -> ArtifactProvenance:
    """How job *job_id* produced a dataset: its execution evidence and the process it ran.

    The process is copied from the job record, which can be deleted while the dataset stays;
    it is None when the job is already gone. It is copied as `recorded_process` shortens it.
    """
    from open_geo_service import __version__
    from open_geo_service.ingestions.schemas import ArtifactProvenance

    job = store_get_job(job_id)
    return ArtifactProvenance(
        producer_job_id=job_id,
        execution=execution,
        process=recorded_process(job.process) if job is not None and job.process else None,
        ogs_version=__version__,
        pipeline_id=pipeline_id,
    )


_GEOMETRY_TYPES = frozenset(
    {"Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon", "GeometryCollection"}
)
_URL = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")


def recorded_process(process: dict[str, Any]) -> dict[str, Any]:
    """*process* as a dataset records and publishes it: its steps, without bulk or credentials.

    Inline GeoJSON becomes a note of its type and size, as district boundaries can be megabytes; a
    feature collection referenced by id (`load_features`) is kept. A URL keeps its scheme, host
    and path, and loses its user, password, query and fragment, where presigned and token URLs
    carry their secret. The job's process digest still names the exact process that ran.
    """
    shortened = _shortened(process)
    return shortened if isinstance(shortened, dict) else process


def _shortened(value: Any) -> Any:
    if isinstance(value, str):
        return _without_credentials(value) if _URL.match(value) else value
    if isinstance(value, list):
        return [_shortened(item) for item in value]
    if not isinstance(value, dict):
        return value
    kind = value.get("type")
    if kind == "FeatureCollection" and isinstance(value.get("features"), list):
        count = len(value["features"])
        return f"<inline GeoJSON FeatureCollection of {count} feature{'' if count == 1 else 's'}, not recorded>"
    if (kind == "Feature" and "geometry" in value) or (
        kind in _GEOMETRY_TYPES and ("coordinates" in value or "geometries" in value)
    ):
        return f"<inline GeoJSON {kind}, not recorded>"
    return {key: _shortened(item) for key, item in value.items()}


def _without_credentials(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return "<URL not recorded>"
    return urlunsplit((parts.scheme, parts.netloc.rpartition("@")[2], parts.path, "", ""))
