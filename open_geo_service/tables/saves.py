"""Save a workflow's values to a table dataset once, without a pipeline (`POST /tables`, CLIM-2287).

A pipeline keeps a table up to date with new periods. Values wanted once, or with no period at
all (elevation at a set of stations, say), are saved here instead: the workflow runs once in
this process, and its result is rendered and written by the pipeline table destination's own
code (`exports.table`), so the rows and checks are the same.

A table has one writer (`tables.store.require_writer`): a table saved once records its
provenance as a `workflow_run`, so no pipeline takes it over, and a table a pipeline writes
refuses a save. What a save replaces is set by its interval: without one, the run computed the
whole table, and every stored row it lacks is removed; with one, the stored rows of the periods
wholly inside the interval are. A period the interval covers in part keeps the rows the run
lacks, since the workflow loaded only the steps inside the interval, which may not be that
period's.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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
            "source names its periods (`2025-01`) or as a date, not a timestamp. Leave start and end out for a "
            "source with no periods, or to run the workflow over everything it reads."
        ),
    )
    end: str | None = Field(default=None, description="Last period of the interval, with start.")

    @field_validator("start", "end")
    @classmethod
    def _no_time_of_day(cls, value: str | None) -> str | None:
        # The periods a save replaces are whole days (`_interval_periods`), so a time of day
        # would count a period the run loaded only in part as covered and drop its rows.
        if value is not None and ("T" in value.upper() or ":" in value):
            raise ValueError(f"'{value}' has a time of day; give a period or a date")
        return value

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
    it changed. Raises TableTaken when the table is another writer's, ValueError for a request
    that cannot be saved, before anything is written, and `AccessRefused` when the run read a
    restricted dataset. A job passes its cursor, saved in the transaction that commits the rows:
    a save job run again after its rows committed runs nothing and writes nothing, so it cannot
    replace a later save's rows with its own, and returns the event it still owes.
    """
    from open_geo_service import __version__
    from open_geo_service.exports.service import render_resolved_export, resolve_export_definition
    from open_geo_service.exports.table import plugin as table_plugin
    from open_geo_service.exports.table import saved_events, write_saved
    from open_geo_service.ingestions import access
    from open_geo_service.ingestions.schemas import ArtifactProvenance
    from open_geo_service.ingestions.services import get_dataset_or_404
    from open_geo_service.openeo import execution
    from open_geo_service.openeo.provenance import recorded_process
    from open_geo_service.pipelines import workflow as workflow_binding
    from open_geo_service.pipelines.service import bound_context

    committed = load_cursor() if load_cursor is not None else None
    if committed is not None:
        return get_dataset_or_404(request.dataset_id), saved_events(request.dataset_id, committed.get(_CHANGED, []))
    # The table's writer first, so a save refused for that runs nothing.
    check_writer(request.dataset_id)
    bound = workflow_binding.bind(request.workflow, once=True)
    _check_interval(request, bound)

    settings = {"dataset_id": request.dataset_id, **({"name": request.name} if request.name else {})}
    definition = table_plugin.export_definition(settings, bound_context(_EXPORT_ID, bound))
    resolved = resolve_export_definition({**definition, "id": _EXPORT_ID, "plugin": table_plugin.id})
    process, _ = workflow_binding.build_process(
        request.workflow, bound, start=request.start, end=request.end, save_format=table_plugin.format, export_id=None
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
        complete=request.start is None,
        complete_periods=_interval_periods(request, rendered.content),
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


def _check_interval(request: TableSave, bound: Any) -> None:
    """Refuse an interval the workflow cannot take, or a missing one it needs."""
    from open_geo_service.pipelines import workflow as workflow_binding

    workflow_id = request.workflow.id
    if request.start is not None and not bound.interval_parameter:
        raise ValueError(
            f"workflow '{workflow_id}' has no temporal-interval parameter left to receive start and end; leave them out"
        )
    if request.start is None and bound.interval_parameter:
        declared = {str(p["name"]): p for p in workflow_binding.parameters(bound.record)}
        if workflow_binding.is_required(declared[bound.interval_parameter]):
            raise ValueError(
                f"workflow '{workflow_id}' needs an interval for '{bound.interval_parameter}': give start and end"
            )


def _interval_periods(request: TableSave, payload: bytes) -> list[str]:
    """The labels of the table's periods wholly inside the interval, which the save holds in full."""
    import io

    import pyarrow.parquet as pq

    from open_geo_service.shared.time import period_days
    from open_geo_service.tables.store import PERIOD_TYPE_KEY, end_of_period, period_label, start_of_period

    if request.start is None or request.end is None:
        return []
    stored = pq.read_schema(io.BytesIO(payload)).metadata or {}
    period_type = stored[PERIOD_TYPE_KEY].decode() if PERIOD_TYPE_KEY in stored else None
    first, last = (date.fromisoformat(day[:10]) for day in period_days(request.start, request.end))
    labels: set[str] = set()
    day = first
    while day <= last:
        start = start_of_period(day, period_type)
        if start >= first and (end_of_period(start, period_type) or start) <= last:
            labels.add(period_label(start, period_type))
        day += timedelta(days=1)
    return sorted(labels)
