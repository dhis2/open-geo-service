"""Save a workflow's values to a table dataset once, without a pipeline (`POST /tables`, CLIM-2287).

A pipeline keeps a table up to date with new periods. Values wanted once, or with no period at
all (elevation at a set of stations, say), are saved here instead: the workflow runs once in
this process, and its result is rendered by the pipeline table destination's own code
(`exports.table`) and written as its rendered payload (`tables.payload`), so the rows and checks
are the same.

A table has one writer (`tables.store.require_writer`): a table saved once records its
provenance as a `workflow_run`, so no pipeline takes it over, and a table a pipeline writes
refuses a save. What a save replaces is set by the interval the workflow ran with, given as
start and end, bound in its arguments or declared as its default: without one, the run computed
the whole table, and every stored row it lacks is removed; with one, the stored rows of the periods wholly inside the
interval are, which the store finds by comparing instants. A period the interval covers in part
keeps the rows the run lacks, since the workflow loaded only the steps inside the interval, which
may not be that period's. A table without periods is held in full by any save.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, TypeGuard

from pydantic import BaseModel, ConfigDict, Field, model_validator

from open_geo_service.pipelines.schemas import WorkflowReference
from open_geo_service.shared.cancellation import ExecutionCancelled, cancellation_scope, enter_publication
from open_geo_service.shared.urls import SEGMENT_SAFE_ID_PATTERN

_EXPORT_ID = "table-save"
"""The id the run's export definition is resolved under; it names no saved export."""
_CHANGED = "changed_periods"
"""The job cursor's key for the periods a save changed, saved in the transaction that commits its rows."""
SAVE_LABEL = "table save"
"""The process name a save's job, or the completed job recording an inline save, is listed under."""


class TableSave(BaseModel):
    """A workflow to run once, and the table dataset its values are saved to."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str = Field(
        pattern=SEGMENT_SAFE_ID_PATTERN.pattern,
        description="Id of the table dataset the values are saved to, created on the first save.",
    )
    name: str | None = Field(default=None, description="Display name of the table dataset. Defaults to its id.")
    workflow: WorkflowReference = Field(
        description=(
            "The workflow and its arguments, as a pipeline binds them. A feature collection is bound as "
            '`{"from_features": "<collection id>"}`.'
        )
    )
    start: str | None = Field(
        default=None,
        description=(
            "First period of the interval the workflow's temporal-interval parameter receives, named as the "
            "source names its periods (`2025-01`), as a date or as a timestamp. Leave start and end out for a "
            "source with no periods, to run the workflow over everything it reads, or when the workflow's "
            "arguments bind its interval, which is then the save's."
        ),
    )
    end: str | None = Field(default=None, description="Last period of the interval, with start.")

    @model_validator(mode="after")
    def _start_with_end(self) -> TableSave:
        if (self.start is None) != (self.end is None):
            raise ValueError("give start and end together, or neither")
        return self


class TableTaken(ValueError):
    """The table dataset has another writer, or its id another kind of dataset."""


def save(
    request: TableSave,
    *,
    load_cursor: Callable[[], dict[str, Any] | None] | None = None,
    save_cursor: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[Any, list[Any]]:
    """Run the workflow once and save its values to the table dataset.

    Returns the dataset's detail and the `dataset.updated` events the save owes, for the periods
    it changed. Raises what `check` raises, before anything runs, `AccessRefused` when the run
    read a restricted dataset, and `tables.store.StaleWrite` when a later computation last
    computed a period the save holds in full; nothing is written then.

    A job passes its cursor, saved in the transaction that commits the rows: a save job run
    again after its rows committed runs nothing and writes nothing, so it cannot replace a later
    save's rows with its own, and returns the event it still owes.
    """
    from open_geo_service import __version__
    from open_geo_service.exports.service import render_resolved_export, resolve_export_definition
    from open_geo_service.exports.table import plugin as table_plugin
    from open_geo_service.ingestions import access
    from open_geo_service.ingestions.schemas import ArtifactProvenance
    from open_geo_service.ingestions.services import get_dataset_or_404
    from open_geo_service.openeo import execution
    from open_geo_service.openeo.provenance import recorded_process
    from open_geo_service.pipelines import workflow as workflow_binding
    from open_geo_service.pipelines.service import bound_context
    from open_geo_service.tables.payload import saved_events, write_saved

    committed = load_cursor() if load_cursor is not None else None
    if committed is not None:
        return get_dataset_or_404(request.dataset_id), saved_events(request.dataset_id, committed.get(_CHANGED, []))
    bound, interval = _checked(request)
    replaces = _holds(interval)

    settings = {"dataset_id": request.dataset_id, **({"name": request.name} if request.name else {})}
    definition = {**table_plugin.export_definition(settings, bound_context(_EXPORT_ID, bound)), "once": True}
    resolved = resolve_export_definition({**definition, "id": _EXPORT_ID, "plugin": table_plugin.id})
    # The workflow runs with the interval the save replaces, so the two cannot disagree.
    reference, start, end = request.workflow, None, None
    if interval is not None:
        start, end, argument = interval
        if argument is not None:
            reference = reference.model_copy(update={"arguments": {**reference.arguments, argument: [start, end]}})
            start = end = None
    process, _ = workflow_binding.build_process(
        reference, bound, start=start, end=end, save_format=table_plugin.format, export_id=None
    )
    with access.noting_reads() as loaded:
        envelope = execution.run_process_graph(process)
    # Before rendering, so a restricted input's values are never written to a table others read.
    access.refuse_carrying(loaded)
    if not isinstance(envelope, execution.SaveResultEnvelope) or envelope.provenance is None:
        raise ValueError(f"workflow '{request.workflow.id}' returned no result to save")
    rendered = render_resolved_export(envelope.data, resolved, provenance=envelope.provenance)
    if rendered.record_count == 0:
        raise ValueError(f"workflow '{request.workflow.id}' produced no values to save")
    # A save job cancelled by now writes nothing; one that passes this point writes its rows.
    enter_publication()
    _, events = write_saved(
        rendered.content,
        execution=envelope.provenance,
        provenance=ArtifactProvenance(
            producer_kind="workflow_run",
            execution=envelope.provenance,
            process=recorded_process(process),
            ogs_version=__version__,
        ),
        replaces=replaces,
        note=(lambda periods: save_cursor({_CHANGED: periods})) if save_cursor is not None else None,
    )
    return get_dataset_or_404(request.dataset_id), events


def execute_save(**kwargs: Any) -> Any:
    """The body of a save job (`Prefer: respond-async`). A module-level function, so a job can store its path.

    The job passes its stored request, the `TableSave` body, as keyword arguments, beside its
    callbacks; a save keeps its changed periods in the job's cursor.
    """
    from open_geo_service.jobs.models import JobCancelledError, JobExecutionResult

    request = {name: value for name, value in kwargs.items() if name in TableSave.model_fields}
    is_cancel_requested = kwargs.get("is_cancel_requested") or (lambda: False)
    try:
        with cancellation_scope(is_cancel_requested):
            detail, events = save(
                TableSave.model_validate(request),
                load_cursor=kwargs.get("load_cursor"),
                save_cursor=kwargs.get("save_cursor"),
            )
    except ExecutionCancelled:
        raise JobCancelledError("Table save cancelled") from None
    return JobExecutionResult(result=detail.model_dump(mode="json"), events=events)


def check(request: TableSave) -> tuple[Any, Literal["table"] | tuple[datetime, datetime]]:
    """Refuse a request that cannot be saved, before anything runs; a save job's request is checked before it is queued.

    Raises TableTaken when the table is another writer's, and ValueError for a request the
    workflow cannot run. Returns the bound workflow and what the save holds in full: the whole
    table, or its interval as UTC instants, the end exclusive.
    """
    bound, interval = _checked(request)
    return bound, _holds(interval)


def _checked(request: TableSave) -> tuple[Any, tuple[str, str, str | None] | None]:
    """The bound workflow and the interval it runs with (see `_interval`), refusing what `check` refuses."""
    from open_geo_service.pipelines import workflow as workflow_binding

    # The table's writer first, so a save refused for that binds nothing.
    check_writer(request.dataset_id)
    bound = workflow_binding.bind(request.workflow, once=True)
    return bound, _interval(request, bound)


def check_writer(dataset_id: str) -> None:
    """Raise TableTaken when the table dataset is another writer's, or its id another kind of dataset's."""
    from open_geo_service.exports.table import require_no_other_pipeline
    from open_geo_service.tables import store

    try:
        store.require_table_id(dataset_id)
        require_no_other_pipeline(dataset_id)
        store.require_writer(dataset_id, None, once=True)
    except ValueError as exc:
        raise TableTaken(str(exc)) from None


def save_inline(request: TableSave) -> Any:
    """Save without a job, recording any update as a completed job for automation to see."""
    from open_geo_service.ingestions.processes import record_inline_update

    detail, events = save(request)
    record_inline_update(
        label=SAVE_LABEL,
        request=request.model_dump(mode="json", exclude_none=True),
        result=detail.model_dump(mode="json"),
        events=events,
    )
    return detail


def _holds(interval: tuple[str, str, str | None] | None) -> Literal["table"] | tuple[datetime, datetime]:
    return _replaced(interval[0], interval[1]) if interval is not None else "table"


def _interval(request: TableSave, bound: Any) -> tuple[str, str, str | None] | None:
    """The interval the workflow runs with, None for none, and the argument that binds it, if one does.

    The interval is the request's start and end, the one bound in the arguments, or else the
    interval parameter's declared default. A timestamp with an offset is given as its UTC time
    without one, so the workflow loads the interval the save replaces. Refuses an interval the
    workflow cannot take, a missing one it needs, and one given twice.
    """
    from open_geo_service.pipelines import workflow as workflow_binding

    workflow_id = request.workflow.id
    arguments = request.workflow.arguments
    bound_intervals = [
        name for name in workflow_binding.interval_parameters(bound.record) if arguments.get(name) is not None
    ]
    if request.start is not None and request.end is not None:
        if bound_intervals:
            raise ValueError(
                f"the arguments bind '{bound_intervals[0]}', the save's interval; leave start and end out, "
                f"or leave '{bound_intervals[0]}' unbound"
            )
        if not bound.interval_parameter:
            raise ValueError(f"workflow '{workflow_id}' has no temporal-interval parameter to receive start and end")
        return _utc(request.start), _utc(request.end), None
    if len(bound_intervals) > 1:
        raise ValueError(f"the arguments bind {', '.join(bound_intervals)}, so the save cannot tell its interval")
    if bound_intervals:
        value = arguments[bound_intervals[0]]
        if not _is_interval(value):
            raise ValueError(f"give '{bound_intervals[0]}' a start and an end, or leave it unbound")
        return _utc(value[0]), _utc(value[1]), bound_intervals[0]
    if bound.interval_parameter:
        declared = {str(p["name"]): p for p in workflow_binding.parameters(bound.record)}
        parameter = declared[bound.interval_parameter]
        if workflow_binding.is_required(parameter):
            raise ValueError(
                f"workflow '{workflow_id}' needs an interval for '{bound.interval_parameter}': give start and end"
            )
        default = parameter.get("default")
        if _is_interval(default):
            return _utc(default[0]), _utc(default[1]), None
    return None


def _is_interval(value: Any) -> TypeGuard[list[str]]:
    return isinstance(value, list) and len(value) == 2 and all(isinstance(end, str) for end in value)


def _utc(value: str) -> str:
    """A timestamp with an offset as its UTC time without one; any other value unchanged."""
    try:
        instant = datetime.fromisoformat(value)
    except ValueError:
        return value
    return value if instant.tzinfo is None else instant.astimezone(UTC).replace(tzinfo=None).isoformat()


def _replaced(start: str, end: str) -> tuple[datetime, datetime]:
    """The interval from period *start* to *end* as UTC instants, the end exclusive.

    A date as the end includes its day; a timestamp is its own instant. An instant without an
    offset is UTC.
    """
    from open_geo_service.shared.time import period_days

    first, last = period_days(start, end)
    end_instant = _instant(last)
    return _instant(first), end_instant + timedelta(days=1) if _is_date(last) else end_instant


def _instant(value: str) -> datetime:
    try:
        instant = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError(f"'{value}' is not a period, a date or a timestamp") from None
    return instant.replace(tzinfo=UTC) if instant.tzinfo is None else instant.astimezone(UTC)


def _is_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True
