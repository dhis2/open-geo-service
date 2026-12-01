"""Refresh a feature collection from its provider, as a job or inline, and announce a new version.

A refresh whose content changed registers a new version of the collection, and records a
`dataset.updated` event for it, so the pipelines that read the collection run again
(docs/workflow_automation.md). A refresh that returned the same content keeps the current
version and announces nothing.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from open_geo_service.features import services
from open_geo_service.features.schemas import FeatureCollectionRecord
from open_geo_service.jobs.models import JobEventDraft, JobExecutionResult

REFRESH_EVENT_ACTION = "refresh"
"""`action` of the update event a feature collection refresh emits: its boundaries changed."""


_VERSION_MARKER = "feature_version_planned"
"""Cursor key recording that an attempt of this job was about to write a new version.

Written under the collection lock before the version is. A recovered job whose earlier attempt
wrote the version and died before completing finds the same boundaries, so without this marker it
would complete without the event it owes, as `ingestions.processes` guards for ingestion.
"""


def refresh_collection(
    *,
    collection_id: str,
    publish: bool = True,
    on_progress: Callable[[int | None, int | None, str | None], None] | None = None,
    save_cursor: Callable[[dict[str, Any]], None] | None = None,
    load_cursor: Callable[[], dict[str, Any] | None] | None = None,
) -> tuple[FeatureCollectionRecord, list[JobEventDraft]]:
    """Fetch one collection from its provider, and describe the new version when it made one."""
    from open_geo_service.ingestions.processes import dataset_update_event

    template = services.refreshable_feature_template_or_error(collection_id)
    if on_progress is not None:
        on_progress(None, None, f"Fetching {template.get('name') or collection_id}")
    cursor = load_cursor() if load_cursor is not None else None
    planned = isinstance(cursor, dict) and bool(cursor.get(_VERSION_MARKER))

    def new_version() -> None:
        nonlocal planned
        planned = True
        if save_cursor is not None:
            save_cursor({**(cursor or {}), _VERSION_MARKER: True})

    record = services.refresh_feature_collection_from_provider(
        collection_id, publish=publish, on_new_version=new_version
    )
    events: list[JobEventDraft] = []
    if planned:
        events.append(
            dataset_update_event(
                dataset_id=collection_id,
                artifact_id=record.artifact_id,
                action=REFRESH_EVENT_ACTION,
                changes=[],
                coverage_start=None,
                coverage_end=None,
            )
        )
    return services.get_feature_collection_or_404(collection_id), events


def refresh_inline(
    *,
    collection_id: str,
    publish: bool = True,
    on_progress: Callable[[int | None, int | None, str | None], None] | None = None,
) -> FeatureCollectionRecord:
    """Refresh without a job, recording any update as a completed job for automation to see."""
    from open_geo_service.ingestions.processes import record_inline_update

    result, events = refresh_collection(collection_id=collection_id, publish=publish, on_progress=on_progress)
    record_inline_update(
        label="feature refresh",
        request={"collection_id": collection_id, "publish": publish},
        result=result.model_dump(mode="json"),
        events=events,
    )
    return result


def execute_feature_refresh(
    *,
    collection_id: str,
    publish: bool = True,
    on_progress: Callable[[int | None, int | None, str | None], None] | None = None,
    save_cursor: Callable[[dict[str, Any]], None] | None = None,
    load_cursor: Callable[[], dict[str, Any] | None] | None = None,
) -> JobExecutionResult:
    """The body of a refresh job. A module-level function, so a background job can store its path."""
    result, events = refresh_collection(
        collection_id=collection_id,
        publish=publish,
        on_progress=on_progress,
        save_cursor=save_cursor,
        load_cursor=load_cursor,
    )
    return JobExecutionResult(result=result, events=events)
