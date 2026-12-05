"""Operator routes for schedules (CLIM-1242).

``GET /schedules`` lists everything on the instance's clock. Sync schedules, the only kind so far,
live under ``/schedules/sync/{dataset_id}``, keyed by the dataset they sync because there is one
per dataset. The web interface sets them up and edits them on the dataset's page, and pauses,
resumes or deletes them there or on the Schedules page.

Every schedule is stored in one shared JSON file. A change is followed by a scheduler
reload, so a saved schedule takes effect without a restart.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from open_geo_service import config as api_config
from open_geo_service.scheduler import store
from open_geo_service.scheduler.presets import schedule_description
from open_geo_service.scheduler.schemas import (
    ScheduleChange,
    ScheduleCreate,
    ScheduleLinks,
    ScheduleListView,
    ScheduleStatus,
    ScheduleTiming,
    ScheduleView,
)
from open_geo_service.scheduler.service import (
    get_scheduler_service,
    resolve_schedule_template,
    validate_schedule_target,
)
from open_geo_service.scheduler.store import ScheduleStoreUnreadable, StoredSchedule
from open_geo_service.shared.api_errors import body_error, error_responses
from open_geo_service.shared.urls import mount_prefix

router = APIRouter()

_EDITABLE = {"cron", "publish", "max_attempts", "enabled"}
T = TypeVar("T")


def _require_writable() -> None:
    if api_config.is_read_only():
        raise HTTPException(status_code=403, detail="This instance is read-only; schedules cannot be changed")


def _reading(action: Callable[[], T]) -> T:
    """Run a store read or write; an unreadable store is a 503 with its reason, not a 500."""
    try:
        return action()
    except ScheduleStoreUnreadable as exc:
        raise HTTPException(status_code=503, detail=f"Stored schedules cannot be read: {exc}") from exc


def _status_or_404(dataset_id: str) -> ScheduleStatus:
    status = get_scheduler_service().schedule_for(dataset_id)
    if status is None:
        raise HTTPException(status_code=404, detail=f"No sync schedule for dataset '{dataset_id}'")
    return status


def _stored_or_404(dataset_id: str) -> StoredSchedule:
    """Return the dataset's stored schedule, or report that it does not exist."""
    stored = _reading(lambda: store.get_schedule(dataset_id))
    if stored is None:
        raise HTTPException(status_code=404, detail=f"No stored sync schedule for dataset '{dataset_id}'")
    return stored


async def _body(request: Request, model: type[ScheduleCreate | ScheduleChange]) -> dict[str, Any]:
    """The JSON body held to ``model``, with ``timing`` turned into ``cron``."""
    try:
        parsed = model.model_validate(await request.json())
    except ValidationError as exc:
        raise body_error(exc) from exc
    except ValueError as exc:  # not JSON
        raise HTTPException(status_code=400, detail=f"The body is not JSON: {exc}") from exc
    return parsed.model_dump(exclude_unset=True, exclude={"timing"})


def _parse(body: dict[str, Any]) -> StoredSchedule:
    try:
        return StoredSchedule.model_validate(body)
    except ValidationError as exc:
        message = "; ".join(f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors())
        raise HTTPException(status_code=422, detail=message) from exc


def _check_target(schedule: StoredSchedule) -> None:
    """Refuse a dataset the clock could not sync."""
    try:
        validate_schedule_target(resolve_schedule_template(schedule.dataset_id), schedule.dataset_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _after_change(request: Request, dataset_id: str, *, status_code: int = 200) -> Response:
    """Report a persisted change separately from whether the clock accepted it."""
    service = get_scheduler_service()
    service.reload()
    if reload_error := service.status().reload_error:
        message = (
            "The schedule was saved, but the scheduler could not apply it; the previous schedule remains in force. "
            f"Reason: {reload_error}"
        )
        return JSONResponse(
            status_code=409,
            content={"detail": message, "stored": True, "applied": False, "dataset_id": dataset_id},
        )
    status = service.schedule_for(dataset_id)
    payload = _linked(request, status).model_dump(mode="json") if status is not None else {"dataset_id": dataset_id}
    headers = {"Location": _href(request, dataset_id)} if status_code == 201 else None
    return JSONResponse(status_code=status_code, content=payload, headers=headers)


def _href(request: Request, dataset_id: str) -> str:
    return f"{mount_prefix(request)}/schedules/sync/{dataset_id}"


def _linked(request: Request, status: ScheduleStatus) -> ScheduleView:
    """The status with links into this deployment, the last sync job's among them."""
    mount = mount_prefix(request)
    links = ScheduleLinks(
        self=_href(request, status.dataset_id),
        dataset=f"{mount}/datasets/{status.dataset_id}",
        last_job=f"{mount}/ingestions/jobs/{status.last_job_id}" if status.last_job_id else None,
    )
    return ScheduleView(
        **status.model_dump(),
        links=links,
        timing=ScheduleTiming.of(status.cron),
        description=schedule_description(status.cron, status.timezone),
    )


def _body_schema(model: type[ScheduleCreate | ScheduleChange]) -> dict[str, Any]:
    """OpenAPI for a body the route reads itself, to answer a refused body in this API's own words.

    A nested model points into the document's components, where `ScheduleView` puts `ScheduleTiming`.
    """
    schema = model.model_json_schema(ref_template="#/components/schemas/{model}")
    schema.pop("$defs", None)
    return {"requestBody": {"required": True, "content": {"application/json": {"schema": schema}}}}


_SCHEDULE: dict[int | str, dict[str, Any]] = {200: {"model": ScheduleView, "description": "The schedule as it is now."}}


# --- routes ------------------------------------------------------------------------------------


@router.get("", response_model=ScheduleListView)
def list_schedules(request: Request) -> ScheduleListView:
    """Everything on the clock with its runtime status."""
    status = get_scheduler_service().status()
    return ScheduleListView(
        **status.model_dump(exclude={"schedules"}),
        schedules=[_linked(request, item) for item in status.schedules],
    )


@router.post(
    "/sync",
    status_code=201,
    response_class=Response,
    openapi_extra=_body_schema(ScheduleCreate),
    responses={
        201: {
            "model": ScheduleView,
            "description": "Created and running; the schedule is at the Location header.",
            "headers": {"Location": {"description": "The schedule", "schema": {"type": "string"}}},
        },
        **error_responses(400, 403, 409, 422, 503),
    },
)
async def create_sync_schedule(request: Request) -> Response:
    """Save a new sync schedule for a dataset and start running it.

    A ``409`` either refuses a second schedule for the dataset, or reports that the schedule was
    saved but the clock could not apply it (``stored: true, applied: false``).
    """
    _require_writable()
    parsed = _parse(await _body(request, ScheduleCreate))
    _check_target(parsed)
    try:
        _reading(lambda: store.save_schedule(parsed, create=True))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _after_change(request, parsed.dataset_id, status_code=201)


@router.get("/sync/{dataset_id}", response_model=ScheduleView, responses=error_responses(404))
def get_sync_schedule(request: Request, dataset_id: str) -> ScheduleView:
    """One dataset's sync schedule and runtime status; ``links.last_job`` leads to the sync it last submitted."""
    return _linked(request, _status_or_404(dataset_id))


@router.get("/sync/{dataset_id}/suggestion", response_model=ScheduleTiming, responses=error_responses(404))
def suggest_sync_schedule(dataset_id: str) -> ScheduleTiming:
    """A starting point for a new schedule of the dataset, from its period type.

    A check interval, not the source's publication schedule: yearly data is checked monthly,
    monthly and dekadal data weekly, anything else daily.
    """
    from open_geo_service.ingestions import services as ingestion_services

    record = ingestion_services.get_dataset_or_404(dataset_id)
    suggestion = ScheduleTiming.of(None, record.period_type)
    assert suggestion is not None  # without a cron, form_values suggests one of the simple choices
    return suggestion


async def _update(request: Request, dataset_id: str) -> Response:
    _require_writable()
    existing = _stored_or_404(dataset_id)
    # Settings the caller left out are kept.
    body = {**existing.model_dump(include=_EDITABLE), **await _body(request, ScheduleChange), "dataset_id": dataset_id}
    parsed = _parse(body)
    _check_target(parsed)
    try:
        _reading(lambda: store.save_schedule(parsed, create=False))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _after_change(request, dataset_id)


@router.put(
    "/sync/{dataset_id}",
    response_class=Response,
    openapi_extra=_body_schema(ScheduleChange),
    responses={**_SCHEDULE, **error_responses(400, 403, 404, 409, 422, 503)},
)
async def update_sync_schedule(request: Request, dataset_id: str) -> Response:
    """Change a stored sync schedule; settings left out of the body are kept."""
    return await _update(request, dataset_id)


@router.post(
    "/sync/{dataset_id}/pause", response_class=Response, responses={**_SCHEDULE, **error_responses(403, 404, 409, 503)}
)
async def pause_sync_schedule(request: Request, dataset_id: str) -> Response:
    """Stop a stored sync schedule from firing without removing it."""
    _require_writable()
    try:
        _reading(lambda: store.set_enabled(dataset_id, False))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _after_change(request, dataset_id)


@router.post(
    "/sync/{dataset_id}/resume", response_class=Response, responses={**_SCHEDULE, **error_responses(403, 404, 409, 503)}
)
async def resume_sync_schedule(request: Request, dataset_id: str) -> Response:
    """Let a paused stored sync schedule fire again."""
    _require_writable()
    try:
        _reading(lambda: store.set_enabled(dataset_id, True))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _after_change(request, dataset_id)


@router.delete("/sync/{dataset_id}", status_code=204, responses=error_responses(403, 404, 409, 503))
def delete_sync_schedule(dataset_id: str) -> Response:
    """Remove a stored sync schedule."""
    _require_writable()
    if not _reading(lambda: store.delete_schedule(dataset_id)):
        raise HTTPException(status_code=404, detail=f"No stored sync schedule for dataset '{dataset_id}'")
    service = get_scheduler_service()
    service.reload()
    if reason := service.status().reload_error:
        message = "The schedule was deleted from storage, but the scheduler could not apply the change: " + reason
        return JSONResponse(
            status_code=409,
            content={
                "detail": message,
                "stored": False,
                "applied": False,
                "dataset_id": dataset_id,
            },
        )
    return Response(status_code=204)
