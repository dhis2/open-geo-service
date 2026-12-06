"""Pipelines: JSON for creating, editing, validating, dry-running, running and deleting one."""

from __future__ import annotations

import inspect
import json
from dataclasses import asdict
from functools import partial
from typing import Any, Literal, TypeVar

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ValidationError
from starlette.concurrency import run_in_threadpool

from open_geo_service import config as api_config
from open_geo_service.auth.middleware import principal_of
from open_geo_service.pipelines import runner, service, store, views
from open_geo_service.pipelines.form_options import (
    LookupChoice,
    LookupChoices,
    LookupRequest,
    PipelineDestinations,
    PipelineWorkflows,
    pipeline_destinations,
    pipeline_workflows,
)
from open_geo_service.pipelines.schemas import (
    DryRunResult,
    PipelineChange,
    PipelineList,
    PipelineRecord,
    PipelineRun,
    PipelineRunList,
    PipelineRunView,
    PipelineSpec,
    PipelineView,
    RunInterval,
    RunRequest,
    ValidationResult,
)
from open_geo_service.shared.api_errors import ErrorDetail, body_error, error_responses
from open_geo_service.shared.time import utc_now
from open_geo_service.shared.urls import mount_prefix

router = APIRouter()


_RUN_STARTED: dict[int | str, dict[str, Any]] = {
    202: {
        "model": PipelineRunView,
        "description": "The run was accepted; poll the run in the Location header until its status is final.",
        "headers": {"Location": {"description": "The run", "schema": {"type": "string"}}},
    }
}
_RUN_CHANGED: dict[int | str, dict[str, Any]] = {
    200: {"model": PipelineRunView, "description": "The run as it is now."}
}


def _require_writable() -> None:
    if api_config.is_read_only():
        raise HTTPException(status_code=403, detail="This instance is read-only; pipelines cannot be changed or run")


def _record_or_404(pipeline_id: str) -> PipelineRecord:
    record = store.get_record(pipeline_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Unknown pipeline '{pipeline_id}'")
    return record


def _public(request: Request, record: PipelineRecord) -> dict[str, Any]:
    """The pipeline for a client: resolved, with only its latest run, since runs are a resource of their own."""
    return views.pipeline_view(record, mount_prefix(request), views.Names()).model_dump(mode="json")


def _run_or_404(record: PipelineRecord, run_id: str) -> PipelineRun:
    run = next((item for item in record.runs if item.run_id == run_id), None)
    if run is None:
        raise HTTPException(status_code=404, detail=f"pipeline '{record.spec.id}' has no run '{run_id}'")
    return run


def _started(request: Request, pipeline_id: str, run: PipelineRun) -> Response:
    """A run accepted for asynchronous execution: 202, with the run to poll as its Location."""
    view = runner.run_view(pipeline_id, run, mount_prefix(request))
    return JSONResponse(status_code=202, content=view.model_dump(mode="json"), headers={"Location": view.links.self})


def _changed(request: Request, pipeline_id: str, run: PipelineRun) -> Response:
    """A run an operator action changed, as it is now."""
    return JSONResponse(runner.run_view(pipeline_id, run, mount_prefix(request)).model_dump(mode="json"))


def _failures(validation: ValidationResult) -> str:
    return "; ".join(f"{check.id}: {check.message}" for check in validation.checks if check.status == "fail")


def _body_schema(model: type[BaseModel]) -> dict[str, Any]:
    """OpenAPI for a body the route reads itself."""
    return {"requestBody": {"required": True, "content": {"application/json": {"schema": model.model_json_schema()}}}}


_Body = TypeVar("_Body", LookupRequest, RunInterval, RunRequest)


async def _json_body(request: Request, model: type[_Body]) -> _Body:
    """The JSON body held to ``model``; invalid fields are reported as FastAPI reports a typed body."""
    try:
        return model.model_validate(await request.json())
    except ValidationError as exc:
        raise body_error(exc) from exc
    except ValueError as exc:  # not JSON
        raise HTTPException(status_code=400, detail=f"The body is not JSON: {exc}") from exc


def _spec_from(body: dict[str, Any]) -> PipelineSpec:
    try:
        return PipelineSpec.model_validate(body)
    except ValidationError as exc:
        message = "; ".join(f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors())
        raise HTTPException(status_code=422, detail=message) from exc


def _refuse_invalid(validation: ValidationResult) -> None:
    if not validation.valid:
        raise HTTPException(
            status_code=422,
            detail={"message": "Pipeline validation failed", "checks": validation.model_dump(mode="json")},
        )


@router.get("", response_class=Response, responses={200: {"model": PipelineList}})
def pipelines(request: Request) -> Response:
    """The stored pipelines."""
    names, mount = views.Names(), mount_prefix(request)
    items = [views.pipeline_view(record, mount, names) for record in store.list_records()]
    return JSONResponse(PipelineList(items=items).model_dump(mode="json"))


@router.get("/workflows", response_model=PipelineWorkflows)
def workflows_for_pipelines(request: Request) -> PipelineWorkflows:
    """The workflows a pipeline can run, each parameter described as a field.

    A stored workflow is listed only to its owner and operators, as `GET /process_graphs` lists it.

    The datasets a `dataset` field takes are the published ones of its `item_type` in
    `GET /datasets`, and a `features` field takes a collection from `GET /features`.
    """
    return pipeline_workflows(principal_of(request))


@router.get("/destinations", response_model=PipelineDestinations)
def destinations_for_pipelines() -> PipelineDestinations:
    """The destinations a pipeline can deliver to, each with its settings form.

    Reading it never contacts a destination; a `lookup` field is searched with
    POST /pipelines/lookups.
    """
    return pipeline_destinations()


@router.post(
    "/lookups/{plugin_id}/{lookup}",
    response_model=LookupChoices,
    openapi_extra=_body_schema(LookupRequest),
    responses={
        **error_responses(400, 403, 404),
        502: {"model": ErrorDetail, "description": "The destination could not be searched; the detail says why."},
    },
)
async def lookup_options(request: Request, plugin_id: str, lookup: str) -> LookupChoices:
    """The choices a destination offers for one of its lookup fields, searched as the form is filled in.

    Takes the settings entered so far with ``q``, so the search follows the connection and the
    other settings chosen; the plugin reads from them what it needs. For a column of a list of
    rows, ``row`` holds that row's values.
    """
    _require_writable()
    plugin = service.destination_plugins().get(plugin_id)
    if plugin is None:
        raise HTTPException(status_code=404, detail=f"'{plugin_id}' is not a pipeline destination plugin")
    body = await _json_body(request, LookupRequest)
    query, settings, row = body.q, body.settings, body.row
    search = partial(plugin.lookup_options, lookup, settings, query)
    # A plugin written before rows were passed takes three arguments; it is searched without the row.
    if row is not None and "row" in inspect.signature(plugin.lookup_options).parameters:
        search = partial(search, row=row)
    try:
        options = await run_in_threadpool(search)
    except NotImplementedError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # the destination, its connection, or its token
        raise HTTPException(status_code=502, detail=f"the destination could not be searched: {exc}") from exc
    return LookupChoices(options=[LookupChoice(**asdict(option)) for option in options])


@router.post(
    "",
    status_code=201,
    response_class=Response,
    responses={
        201: {
            "model": PipelineView,
            "description": "Created; the pipeline is at the Location header.",
            "headers": {"Location": {"description": "The pipeline", "schema": {"type": "string"}}},
        },
        **error_responses(403, 409, 422),
    },
)
async def create_pipeline(request: Request, spec: PipelineSpec) -> Response:
    """Save a new pipeline. It is validated first and refused with its checks when any fails."""
    _require_writable()
    if store.get_record(spec.id) is not None:
        raise HTTPException(status_code=409, detail=f"A pipeline with id '{spec.id}' already exists")
    candidate = PipelineRecord(spec=spec, created_at=utc_now().isoformat())
    validation = service.validate_pipeline(candidate)
    _refuse_invalid(validation)
    try:
        record = store.create_record(spec, validation)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    view = _public(request, record)
    return JSONResponse(status_code=201, content=view, headers={"Location": view["links"]["self"]})


@router.get(
    "/{pipeline_id}",
    response_class=Response,
    responses={200: {"model": PipelineView}, **error_responses(404)},
)
def pipeline(request: Request, pipeline_id: str) -> Response:
    """Read one stored pipeline without revalidating it or changing its record."""
    return JSONResponse(_public(request, _record_or_404(pipeline_id)))


@router.put(
    "/{pipeline_id}",
    response_class=Response,
    responses={200: {"model": PipelineView, "description": "Saved."}, **error_responses(403, 404, 409, 422)},
)
async def save_pipeline(request: Request, pipeline_id: str, change: PipelineChange) -> Response:
    """Replace a pipeline's definition. Validated first; a change that fails any check, or a stale edit, is refused."""
    _require_writable()
    record = _record_or_404(pipeline_id)
    if change.id not in (None, pipeline_id):
        raise HTTPException(status_code=422, detail=f"id '{change.id}' does not match the pipeline '{pipeline_id}'")
    parsed = _spec_from({**change.model_dump(mode="json", exclude={"revision"}), "id": pipeline_id})
    candidate = record.model_copy(deep=True)
    candidate.spec = parsed
    validation = service.validate_pipeline(candidate)
    _refuse_invalid(validation)

    def _apply(current: PipelineRecord) -> None:
        # The validation judged `parsed` itself; it becomes the verdict on the revision `parsed` creates.
        store.replace_spec(current, parsed, expected_revision=change.revision)
        current.validation = validation.model_copy(update={"revision": current.revision})
        # The approval names the bindings it judged; it lapses by itself when they change,
        # and is dropped so the pipeline does not show a dry run for something else.
        if current.dry_run is not None and current.dry_run.bindings != validation.bindings:
            current.dry_run = None

    try:
        saved, _ = store.update_record(pipeline_id, _apply)
    except store.StaleRevision as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return JSONResponse(_public(request, saved))


@router.delete("/{pipeline_id}", status_code=204)
def delete_pipeline(pipeline_id: str) -> Response:
    """Remove a stored pipeline and its run history. Jobs and deliveries already made are kept."""
    _require_writable()
    _record_or_404(pipeline_id)
    store.delete_record(pipeline_id)
    return Response(status_code=204)


@router.post(
    "/{pipeline_id}/validate",
    response_class=Response,
    responses={
        200: {"model": ValidationResult, "description": "The checks, as kept."},
        **error_responses(403, 404, 409),
    },
)
async def validate_pipeline(request: Request, pipeline_id: str) -> Response:
    """Re-check every binding the pipeline relies on, in OGS and at its destination, and keep the result."""
    _require_writable()
    record = _record_or_404(pipeline_id)
    validation = service.validate_pipeline(record)

    def _apply(current: PipelineRecord) -> None:
        store.install_validation(current, validation, judged_revision=record.revision)

    try:
        store.update_record(pipeline_id, _apply)
    except store.StaleRevision as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return JSONResponse(validation.model_dump(mode="json"))


@router.post(
    "/{pipeline_id}/dry-run",
    response_class=Response,
    openapi_extra=_body_schema(RunInterval),
    responses={
        200: {"model": DryRunResult, "description": "What was rendered, and the destination's verdict on it."},
        **error_responses(400, 403, 404, 409),
    },
)
async def dry_run_pipeline(request: Request, pipeline_id: str) -> Response:
    """Run the workflow over a bounded range and dry-run the result at the destination; nothing is stored there."""
    _require_writable()
    record = _record_or_404(pipeline_id)
    interval = await _json_body(request, RunInterval)
    result = await run_in_threadpool(service.dry_run_pipeline, record, interval.start, interval.end)

    def _apply(current: PipelineRecord) -> None:
        if current.revision != record.revision:
            raise store.StaleRevision(f"pipeline '{pipeline_id}' changed during the dry run; run it again")
        current.dry_run = result

    try:
        store.update_record(pipeline_id, _apply)
    except store.StaleRevision as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return JSONResponse(json.loads(result.model_dump_json()))


def _start(pipeline_id: str, context: runner.RunContext) -> Any:
    try:
        return runner.run_pipeline(pipeline_id, context)[0]
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post(
    "/{pipeline_id}/runs",
    status_code=202,
    response_class=Response,
    openapi_extra=_body_schema(RunRequest),
    responses={**_RUN_STARTED, **error_responses(400, 403, 404, 409)},
)
async def run_pipeline(request: Request, pipeline_id: str) -> Response:
    """Run once over an explicit range: a batch job of the workflow, delivered when it finishes."""
    _require_writable()
    _record_or_404(pipeline_id)
    body = await _json_body(request, RunRequest)
    caller = principal_of(request)  # recorded on the run for audit, with a person's name
    context = runner.RunContext(
        intervals=[(body.start, body.end)], mode=body.mode, started_by=caller.owner_id, started_by_name=caller.name
    )
    run = _start(pipeline_id, context)
    return _started(request, pipeline_id, run)


@router.get("/{pipeline_id}/runs", response_model=PipelineRunList, responses=error_responses(404))
def pipeline_runs(request: Request, pipeline_id: str) -> PipelineRunList:
    """The pipeline's runs, newest first, each with its workflow and delivery jobs' current states."""
    return PipelineRunList(items=runner.run_views(_record_or_404(pipeline_id), mount_prefix(request)))


@router.get("/{pipeline_id}/runs/{run_id}", response_model=PipelineRunView, responses=error_responses(404))
def pipeline_run(request: Request, pipeline_id: str, run_id: str) -> PipelineRunView:
    """One run, to poll until its status is final; ``links`` lead to its workflow and delivery jobs."""
    record = _record_or_404(pipeline_id)
    return runner.run_view(pipeline_id, _run_or_404(record, run_id), mount_prefix(request))


@router.post(
    "/{pipeline_id}/runs/{run_id}/retry",
    status_code=202,
    response_class=Response,
    responses={**_RUN_STARTED, **error_responses(403, 404, 409)},
)
def retry_pipeline_run(request: Request, pipeline_id: str, run_id: str) -> Response:
    """Run a failed or unwanted run's interval again, in the same mode, as a new run."""
    _require_writable()
    record = _record_or_404(pipeline_id)
    previous = next((item for item in record.runs if run_id in (item.run_id, item.job_id)), None)
    if previous is None:
        raise HTTPException(status_code=404, detail=f"pipeline '{pipeline_id}' has no run '{run_id}'")
    caller = principal_of(request)
    context = runner.RunContext(
        intervals=[(previous.start, previous.end)],
        trigger="retry",
        started_by=caller.owner_id,
        started_by_name=caller.name,
        mode=previous.mode,
        retry_of=previous.run_id,
    )
    run = _start(pipeline_id, context)
    return _started(request, pipeline_id, run)


@router.post(
    "/{pipeline_id}/runs/{run_id}/deliver",
    response_class=Response,
    responses={**_RUN_CHANGED, **error_responses(403, 404, 409, 503)},
)
def deliver_pipeline_run(request: Request, pipeline_id: str, run_id: str) -> Response:
    """Submit the delivery a finished run still owes: a missed hand-off, a held one or a failed one."""
    _require_writable()
    _record_or_404(pipeline_id)
    try:
        run = runner.deliver_run(pipeline_id, run_id, operator=True)
    except HTTPException:
        raise
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        # A transient failure while handing off; the run records it and nothing was sent twice.
        raise HTTPException(status_code=503, detail=f"Delivery could not be submitted now; try again: {exc}") from exc
    return _changed(request, pipeline_id, run)


@router.post(
    "/{pipeline_id}/runs/{run_id}/redeliver",
    response_class=Response,
    responses={**_RUN_CHANGED, **error_responses(403, 404, 409, 503)},
)
def redeliver_pipeline_run(request: Request, pipeline_id: str, run_id: str) -> Response:
    """Send a run again whose delivery job failed at the destination, as a new delivery."""
    _require_writable()
    _record_or_404(pipeline_id)
    try:
        run = runner.deliver_run(pipeline_id, run_id, operator=True, redeliver=True)
    except HTTPException:
        raise
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        # A transient failure while handing off; the run records it and nothing was sent twice.
        raise HTTPException(status_code=503, detail=f"Delivery could not be submitted now; try again: {exc}") from exc
    return _changed(request, pipeline_id, run)


@router.post(
    "/{pipeline_id}/runs/{run_id}/acknowledge",
    response_class=Response,
    responses={**_RUN_CHANGED, **error_responses(403, 404, 409)},
)
def acknowledge_pipeline_delivery(request: Request, pipeline_id: str, run_id: str) -> Response:
    """Record that the destination was checked and an unconfirmed delivery is settled; nothing is sent."""
    _require_writable()
    _record_or_404(pipeline_id)
    try:
        run = runner.acknowledge_delivery(pipeline_id, run_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _changed(request, pipeline_id, run)


@router.post(
    "/{pipeline_id}/mode/{mode}",
    response_class=Response,
    responses={200: {"model": PipelineView, "description": "Switched."}, **error_responses(403, 404, 409)},
)
def set_delivery_mode(request: Request, pipeline_id: str, mode: Literal["dry_run", "live", "paused"]) -> Response:
    """Switch delivery between dry run, live and paused.

    Going live re-runs every check, the destination's included, and needs a dry run that
    passed for the bindings being validated.
    """
    _require_writable()
    record = _record_or_404(pipeline_id)
    candidate = record.model_copy(deep=True)
    candidate.spec = candidate.spec.model_copy(
        update={"delivery": candidate.spec.delivery.model_copy(update={"mode": mode})}
    )
    validation = service.validate_pipeline(candidate)
    if not validation.valid:
        raise HTTPException(status_code=409, detail=f"Pipeline validation failed: {_failures(validation)}")
    if mode == "live" and not (candidate.dry_run and candidate.dry_run.bindings == validation.bindings):
        raise HTTPException(
            status_code=409, detail="Live delivery requires a successful dry run of the current bindings"
        )

    def _apply(current: PipelineRecord) -> None:
        store.replace_spec(current, candidate.spec, expected_revision=record.revision)
        current.validation = validation.model_copy(update={"revision": current.revision})

    try:
        saved, _ = store.update_record(pipeline_id, _apply)
    except store.StaleRevision as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if mode != "paused":
        # Resuming, or going live, releases the held deliveries that are eligible now.
        runner.release_held(pipeline_id)
        saved = store.get_record(pipeline_id) or saved
    return JSONResponse(_public(request, saved))
