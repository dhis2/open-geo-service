"""Run a derived dataset's recipe again when the dataset it refreshes on updates.

Dataset maintenance owns derivation; pipelines own delivery. A recipe with ``refresh_on``
(`data_registry.recipes`) is computed again after each ``dataset.updated`` event of its driving
dataset, once for each range of periods the event lists in ``changes``. Each run is an openEO
batch job of the recipe's workflow over that range, which writes the periods it computed into
the derived dataset's store and keeps the others (``merge_publication``). That publication emits
the derived dataset's own update, listing those periods, so a pipeline or recipe on the derived
dataset reruns only them. A range computed on its own is right for a workflow whose output
periods depend only on input inside them, as every shipped recipe's do; CLIM-2052 is for
workflows that need more. A merge leaves out the empty periods at the end of its result that
come after the stored ones, so a range that starts after the period following the stored ones
starts there instead, as a sync does, and asks for those periods again.

The whole history is computed again instead, replacing the store, when the recipe or the
workflow it runs changed since the last refresh, or for the update after a refresh that failed
or was cancelled, whose periods were then never written. An update that rewrote its input from
the start already lists the whole coverage.

Only a derived dataset an operator asked for is kept current: one that exists, or whose first
run (`run`, which is how `POST /ingestions` and the data source page start a recipe) has not
ended. A recipe therefore costs nothing on an instance that never asked for its dataset. The
run that creates it covers the updates before it, and those during it queue behind it. A first
run that ends without publishing leaves the next attempt to the operator: the refreshes queued
behind it are dropped, and later updates are not acted on.

Each refresh is one job whose id is derived from the driving update, its range (or ``full``),
the recipe's digest and the digest of the workflow definition it runs, frozen with its nested
workflows. The job carries that frozen graph, so it runs what was current when it was
submitted, and submitting it again finds the same job. An update is handled once a job names
each of its ranges, or a full refresh names it. Refreshes of one derived dataset run one at a
time, since each writes the same store: the others wait as created jobs and start in the order
they were created, the next when one finishes.

`consume` handles the updates just persisted. `reconcile`, at startup, reads the event log once
and handles again every update of the input since the derived dataset was created, so a range
a stopped process never got to is still refreshed, whichever update came after it.
`start_waiting`, on the maintenance interval, starts a refresh left waiting, such as one queued
behind a refresh that failed, without reading the log.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException

from open_geo_service import config as api_config
from open_geo_service.data_registry import recipes
from open_geo_service.data_registry.recipes import OUTPUT_PARAMETER, Recipe
from open_geo_service.derivations.inputs import missing_inputs
from open_geo_service.features.bindings import feature_versions, resolve_feature_references
from open_geo_service.jobs.models import DATASET_UPDATED_EVENT_TYPE, JobEvent
from open_geo_service.openeo.schemas import OpenEOJobCreate, OpenEOJobRecord, OpenEOJobStatus, WorkflowRecord

if TYPE_CHECKING:
    from open_geo_service.ingestions.schemas import ArtifactRecord

logger = logging.getLogger(__name__)

TRIGGER_PREFIX = "derive:"
MAX_ATTEMPTS = 3
_ACTIVE = frozenset({OpenEOJobStatus.QUEUED, OpenEOJobStatus.RUNNING})


def trigger_id(output: str) -> str:
    """The trigger id every refresh job of ``output`` carries, which is how its jobs are found."""
    return f"{TRIGGER_PREFIX}{output}"


def _templates() -> list[dict[str, Any]]:
    from open_geo_service.data_registry.services import datasets

    return datasets.list_datasets()


def list_recipes(templates: list[dict[str, Any]] | None = None) -> list[Recipe]:
    """Every recipe the dataset templates declare; *templates* when the caller has read them already."""
    read = _templates() if templates is None else templates
    return [found for template in read if (found := recipes.recipe(template)) is not None]


# --- validation --------------------------------------------------------------------------------


def _publishes_output(record: WorkflowRecord) -> bool:
    """Whether the workflow's result saves and publishes a managed Zarr dataset named by ``output_dataset_id``.

    Publishing is part of it: a recipe's dataset is created and refreshed published, which is
    why `POST /ingestions` refuses ``publish: false`` for one.
    """
    for node in record.process_graph.values():
        if not isinstance(node, dict) or not node.get("result") or node.get("process_id") != "save_result":
            continue
        arguments = node.get("arguments") or {}
        options = (arguments.get("options") or {}) if isinstance(arguments, dict) else None
        # A workflow saved through `PUT /process_graphs` is not schema-checked, so these may be anything.
        if not isinstance(options, dict):
            return False
        return (
            str(arguments.get("format", "")).lower() == "zarr"
            and options.get("dataset_id") == {"from_parameter": OUTPUT_PARAMETER}
            and options.get("publish", True) is True
        )
    return False


def recipe_problems(recipe: Recipe, record: WorkflowRecord | None = None) -> list[str]:
    """Why the recipe cannot run against its registered workflow, or ``record``; empty when it can."""
    from open_geo_service.openeo import workflows as workflow_registry
    from open_geo_service.pipelines import workflow as binding

    if record is None:
        record = workflow_registry.get_workflow(recipe.workflow)
    if record is None:
        return [f"'{recipe.workflow}' is not a registered workflow"]
    problems: list[str] = []
    declared = {str(p["name"]): p for p in binding.parameters(record)}
    if OUTPUT_PARAMETER not in declared or not _publishes_output(record):
        problems.append(f"workflow '{recipe.workflow}' does not publish a dataset named by {OUTPUT_PARAMETER}")
    for name, value in recipe.arguments.items():
        if name not in declared:
            problems.append(f"'{name}' is not a parameter of workflow '{recipe.workflow}'")
        elif (problem := binding.type_problem(name, binding.parameter_schema(declared[name]), value)) is not None:
            problems.append(problem)
    intervals = binding.interval_parameters(record)
    open_intervals = [name for name in intervals if name not in recipe.arguments]
    if len(intervals) != 1:
        problems.append(f"workflow '{recipe.workflow}' must declare exactly one temporal-interval parameter")
    elif recipe.refresh_on is not None and not open_intervals:
        problems.append(f"leave '{intervals[0]}' out: each refresh fills it with the periods the input changed")
    elif recipe.refresh_on is None and open_intervals:
        problems.append(f"set '{intervals[0]}': a recipe without refresh_on runs over a fixed range")
    supplied = {*recipe.arguments, OUTPUT_PARAMETER, *open_intervals}
    missing = sorted(name for name, p in declared.items() if binding.is_required(p) and name not in supplied)
    if missing:
        problems.append(f"missing argument(s) {', '.join(missing)}")
    return problems


def _cycles(found: list[Recipe]) -> list[str]:
    """The recipe outputs whose updates lead back to themselves through other recipes."""
    feeds: dict[str, set[str]] = {}
    for source, output in {(r.input, r.output) for r in found if r.input is not None}:
        feeds.setdefault(source, set()).add(output)

    def returns_to(start: str) -> bool:
        seen: set[str] = set()
        pending = list(feeds.get(start, ()))
        while pending:
            current = pending.pop()
            if current == start:
                return True
            if current not in seen:
                seen.add(current)
                pending.extend(feeds.get(current, ()))
        return False

    return sorted({recipe.output for recipe in found if recipe.input is not None and returns_to(recipe.output)})


def validate_recipes() -> None:
    """Refuse startup for recipes whose templates are wrong; warn of those their workflow cannot run.

    A template that names an unknown ``refresh_on`` or makes recipes refresh each other in a
    loop is wrong in its file, and nothing at runtime can fix it. A workflow is another matter:
    it can be edited through the API, so one that cannot run a recipe now is reported, and the
    recipe shows Invalid workflow and is not run (`recipe_workflow`), while the instance starts.
    """
    found = list_recipes()
    for recipe in found:
        try:
            recipe_workflow(recipe)
        except RecipeWorkflowError as exc:
            logger.warning("Derived dataset %s cannot run until its workflow is fixed: %s", recipe.output, exc)
    known = {str(template["id"]) for template in _templates()}
    problems = [
        f"'{recipe.output}': refresh_on names '{recipe.input}', which is not a dataset template"
        for recipe in found
        if recipe.input is not None and recipe.input not in known
    ]
    problems.extend(f"'{output}': its updates lead back to itself through recipes" for output in _cycles(found))
    if problems:
        raise ValueError("Derived dataset recipes cannot run:\n- " + "\n- ".join(problems))


# --- refreshing -------------------------------------------------------------------------------

_FULL = "full"
_FAILED = frozenset({OpenEOJobStatus.ERROR, OpenEOJobStatus.CANCELED})
_PENDING = _ACTIVE | {OpenEOJobStatus.CREATED}
_RUN_PREFIX = "run-"
"""Starts the event id of a run an operator asked for, which answers no update."""


@dataclass(frozen=True)
class _Source:
    """What a refresh job answers: an update, the range it computes or ``full``, and the definition it runs."""

    event_id: str
    span: str
    recipe_digest: str
    workflow_digest: str

    def __str__(self) -> str:
        return f"{self.event_id}:{self.span}:{self.recipe_digest}:{self.workflow_digest}"

    @classmethod
    def of(cls, job: OpenEOJobRecord) -> _Source | None:
        # From the right: an event id may hold colons, a period never does.
        parts = (job.source_event_id or "").rsplit(":", 3)
        return cls(*parts) if len(parts) == 4 else None


@dataclass(frozen=True)
class _Definition:
    """A recipe's workflow as a refresh submitted now runs it."""

    snapshot: WorkflowRecord
    digest: str
    interval: str | None
    """The temporal-interval parameter a run fills; None for a recipe whose arguments fix the range."""


class RecipeWorkflowError(ValueError):
    """The recipe's workflow, as it stands now, cannot run it; the message says why."""


def recipe_workflow(recipe: Recipe) -> WorkflowRecord:
    """The workflow a run of the recipe would submit now, nested workflows inlined.

    Raises RecipeWorkflowError when it cannot run the recipe: the check `POST /ingestions` and
    every refresh make, so the Data sources list and the page say the same.
    """
    return _definition(recipe).snapshot


def _definition(recipe: Recipe) -> _Definition:
    from open_geo_service.openeo import workflows as workflow_registry
    from open_geo_service.pipelines import workflow as binding

    record = workflow_registry.get_workflow(recipe.workflow)
    if record is None:
        raise RecipeWorkflowError(f"workflow '{recipe.workflow}' is not registered")
    # One snapshot of the definition, nested workflows inlined, for the identity, the interval
    # and the submitted graph alike: the job runs what its id names, whatever is edited later.
    try:
        snapshot = binding.frozen(record)
    except ValueError as exc:  # a workflow it calls is gone, or the calls go round in a cycle
        raise RecipeWorkflowError(str(exc)) from None
    # Checked on every run, since a workflow can be edited while OGS runs.
    problems = recipe_problems(recipe, snapshot)
    if problems:
        raise RecipeWorkflowError("; ".join(problems))
    open_intervals = [name for name in binding.interval_parameters(snapshot) if name not in recipe.arguments]
    return _Definition(snapshot, binding.definition_digest(snapshot), open_intervals[0] if open_intervals else None)


def _latest(dataset_id: str) -> ArtifactRecord | None:
    from open_geo_service.ingestions.services import get_latest_artifact_for_dataset_or_404

    try:
        return get_latest_artifact_for_dataset_or_404(dataset_id)
    except HTTPException as exc:
        if exc.status_code == 404:
            return None
        raise


def _exists(dataset_id: str) -> bool:
    return _latest(dataset_id) is not None


def _merge_cursor(output: str) -> str | None:
    """The period after the derived dataset's last stored one, where its next merge must start.

    None when the dataset is not stored or has no periods to follow.
    """
    from open_geo_service.shared.time import next_period_string

    record = _latest(output)
    if record is None or record.period_type in (None, "climatology") or record.coverage.temporal.end is None:
        return None
    return next_period_string(record.coverage.temporal.end, record.period_type)


def _from_cursor(span: str, cursor: str | None) -> list[str]:
    """A merge range as an interval, started at ``cursor`` when it starts after it.

    A merge leaves out the empty periods at the end of its result, so the next range the input
    lists may start after them; starting it at the cursor computes them again rather than leave
    a gap, which the merge would refuse.
    """
    from open_geo_service.shared.time import parse_period_string_to_datetime

    start, end = span.split("/")
    if cursor is not None and parse_period_string_to_datetime(start) > parse_period_string_to_datetime(cursor):
        return [cursor, end]
    return [start, end]


def _is_update(event: JobEvent) -> bool:
    return event.type == DATASET_UPDATED_EVENT_TYPE and isinstance(event.data.get("dataset_id"), str)


def _jobs(output: str) -> list[OpenEOJobRecord]:
    """The refresh jobs of a derived dataset, oldest first."""
    from open_geo_service.openeo.jobs import store_list_jobs

    jobs = [job for job in store_list_jobs() if job.trigger_id == trigger_id(output)]
    return sorted(jobs, key=lambda job: (job.created, job.id))


def pending_refresh_jobs(output: str) -> list[OpenEOJobRecord]:
    """The refresh jobs of *output* that are created, queued or running."""
    return [job for job in _jobs(output) if job.status in _PENDING]


def _full_due(jobs: list[OpenEOJobRecord], recipe: Recipe, definition: _Definition, *, after_failure: bool) -> bool:
    """Whether the next refresh must compute the whole history.

    Reads the jobs since the newest full refresh of the current definition that did not fail.
    One of another definition computed the stored periods differently; with ``after_failure``,
    one that failed or was cancelled left its range unwritten.
    """
    current = (recipe.digest, definition.digest)
    since = jobs
    for index in range(len(jobs) - 1, -1, -1):
        source = _Source.of(jobs[index])
        if (
            source is not None
            and source.span == _FULL
            and (source.recipe_digest, source.workflow_digest) == current
            and jobs[index].status not in _FAILED
        ):
            since = jobs[index + 1 :]
            break
    for job in since:
        source = _Source.of(job)
        if source is None or (source.recipe_digest, source.workflow_digest) != current:
            return True
        if after_failure and job.status in _FAILED:
            return True
    return False


def _create(
    recipe: Recipe,
    definition: _Definition,
    source: _Source,
    interval: list[str] | None,
    *,
    merge: bool,
    requested: bool = False,
) -> OpenEOJobRecord:
    """Create the job ``source`` names, over ``interval``, without starting it.

    ``interval`` fills the recipe's open temporal-interval parameter; None for a recipe whose
    arguments fix its range. ``requested`` marks a run an operator asked for (`run`) rather
    than a refresh after an update.
    """
    from open_geo_service.openeo import workflows as workflow_registry
    from open_geo_service.openeo.jobs import get_openeo_job_service

    # A feature collection bound by id is loaded at the version current now, as a pipeline run does.
    feature_nodes: dict[str, Any] = {}
    arguments: dict[str, Any] = {
        **resolve_feature_references(recipe.arguments, feature_nodes, feature_versions(recipe.arguments)),
        OUTPUT_PARAMETER: recipe.output,
    }
    if definition.interval is not None and interval is not None:
        arguments[definition.interval] = interval
    call = {**feature_nodes, "derive": {"process_id": recipe.workflow, "arguments": arguments, "result": True}}
    if interval is None:
        scope = "the range its recipe fixes"
    else:
        scope = f"{interval[0]} to {interval[1]}" if merge else "its whole history"
    cause = "at an operator's request" if requested else f"after update {source.event_id} of '{recipe.input}'"
    job, _ = get_openeo_job_service().create_triggered_job(
        OpenEOJobCreate(
            title=f"{'Run' if requested else 'Refresh'} {recipe.output}: {scope}",
            description=(
                f"Computes derived dataset '{recipe.output}' ({scope}) with workflow '{recipe.workflow}' {cause} "
                f"(recipe {recipe.digest[:12]}, workflow {definition.digest[:12]})"
            ),
            process={
                "process_graph": workflow_registry.freeze_process_graph(
                    call, resolve=lambda name: definition.snapshot if name == recipe.workflow else None
                )
            },
        ),
        source_event_id=str(source),
        trigger_id=trigger_id(recipe.output),
        max_attempts=MAX_ATTEMPTS,
        merge_publication=merge,
    )
    return job


def _create_full(recipe: Recipe, definition: _Definition, update: JobEvent, newest: JobEvent) -> list[OpenEOJobRecord]:
    """Create a refresh of the whole input, named after ``update``.

    It covers the input as of ``newest``, the latest update being handled: at startup an
    earlier update can call for it, and its own coverage would leave out the periods added since.
    """
    coverage = [newest.data.get("coverage_start"), newest.data.get("coverage_end")]
    if not all(isinstance(value, str) for value in coverage):
        # An event recorded before CLIM-2029 renamed the coverage fields.
        logger.warning("Not refreshing %s: update %s does not name its coverage", recipe.output, newest.event_id)
        return []
    source = _Source(update.event_id, _FULL, recipe.digest, definition.digest)
    return [_create(recipe, definition, source, [str(value) for value in coverage], merge=False)]


def _plan(
    recipe: Recipe,
    definition: _Definition,
    update: JobEvent,
    newest: JobEvent,
    jobs: list[OpenEOJobRecord],
    named: set[str],
    cursor: str | None,
) -> list[OpenEOJobRecord]:
    """Create the refresh jobs one update of the input calls for that no job names yet.

    ``named`` holds the spans of the jobs that name the update. None is created once a full
    refresh names it or a job names each of its ranges. A stop part way through creating them
    leaves the rest to create here, when `reconcile` handles the update again. A full refresh
    covers the input as of ``newest``; a range after ``cursor`` starts there (`_merge_cursor`).
    """
    from open_geo_service.ingestions.processes import update_intervals

    ranges = [f"{start}/{end}" for start, end in update_intervals(update.data)]
    if _FULL in named or (named and named.issuperset(ranges)):
        return []
    if _full_due(jobs, recipe, definition, after_failure=True):
        return _create_full(recipe, definition, update, newest)
    if not ranges:
        logger.warning("Not refreshing %s: update %s lists no changed periods", recipe.output, update.event_id)
    return [
        _create(
            recipe,
            definition,
            _Source(update.event_id, span, recipe.digest, definition.digest),
            _from_cursor(span, cursor),
            merge=True,
        )
        for span in ranges
        if span not in named
    ]


def _requested(job: OpenEOJobRecord) -> bool:
    source = _Source.of(job)
    return source is not None and source.event_id.startswith(_RUN_PREFIX)


def _start_next(output: str, jobs: list[OpenEOJobRecord]) -> None:
    """Start the oldest waiting refresh, unless one is queued or running."""
    from open_geo_service.openeo.jobs import get_openeo_job_service

    if any(job.status in _ACTIVE for job in jobs):
        return  # its completion starts the next
    waiting = [job for job in jobs if job.status == OpenEOJobStatus.CREATED]
    if waiting and not _exists(output):
        # The run creating the dataset ended without publishing it, so the refreshes queued
        # behind it have no store to write into; the next attempt is the operator's.
        for job in waiting:
            if not _requested(job):
                get_openeo_job_service().delete_job(job.id)
                logger.info("Dropped refresh %s of %s: the run creating it did not publish", job.id, output)
        waiting = [job for job in waiting if _requested(job)]
    if waiting and get_openeo_job_service().start_triggered_job(waiting[0].id):
        logger.info("Refreshing derived dataset as job %s (%s)", waiting[0].id, waiting[0].title)


def _refresh(recipe: Recipe, updates: list[JobEvent], *, since: datetime | None = None) -> list[OpenEOJobRecord]:
    """Create the refreshes these updates of the input call for, start the next one, and return those created.

    ``since`` is for `reconcile`: updates before it count as handled, and a recipe or workflow
    changed with no update to answer still gets its full refresh.

    Reading the jobs, creating the next ones and starting one happen under one lock per derived
    dataset, shared by every process on the data directory, so two callers handling the same
    update create its jobs once and start one refresh between them.
    """
    from open_geo_service.shared.persistence import index_lock

    with index_lock(api_config.get_data_root() / "derivations" / recipe.output):
        if recipe.input is None:
            return []
        jobs = _jobs(recipe.output)
        # An update during the run that creates the dataset queues behind it; once a first run
        # ended without publishing, the dataset waits for the operator rather than an update.
        if not any(job.status in _PENDING for job in jobs) and not _exists(recipe.output):
            return []
        definition = _definition(recipe)
        named: dict[str, set[str]] = {}  # the spans of the jobs that name each update
        for job in jobs:
            if (source := _Source.of(job)) is not None:
                named.setdefault(source.event_id, set()).add(source.span)
        created: list[OpenEOJobRecord] = []
        cursor = _merge_cursor(recipe.output)
        for update in updates:
            if since is not None and _utc(update.time) < since:
                continue
            mine = named.setdefault(update.event_id, set())
            new = _plan(recipe, definition, update, updates[-1], jobs, mine, cursor)
            mine.update(source.span for job in new if (source := _Source.of(job)) is not None)
            jobs.extend(new)
            created.extend(new)
        if since is not None and not created and updates and _full_due(jobs, recipe, definition, after_failure=False):
            # The recipe or the workflow changed while no update arrived.
            new = _create_full(recipe, definition, updates[-1], updates[-1])
            jobs.extend(new)
            created.extend(new)
        _start_next(recipe.output, jobs)
        return created


def _refuse_missing(recipe: Recipe, workflow: WorkflowRecord) -> None:
    missing = missing_inputs(recipe, workflow)
    reasons = []
    if missing.absent:
        reasons.append(
            f"{', '.join(repr(m) for m in missing.absent)}, which this instance does not hold yet; ingest or "
            f"create {'it' if len(missing.absent) == 1 else 'them'} first"
        )
    if missing.drafts:
        reasons.append(
            f"{', '.join(repr(m) for m in missing.drafts)}, held only as a draft, which the workflow cannot "
            f"load; publish {'it' if len(missing.drafts) == 1 else 'them'} first"
        )
    if reasons:
        raise HTTPException(status_code=409, detail=f"'{recipe.output}' is computed from {'; and '.join(reasons)}")


def run(recipe: Recipe) -> OpenEOJobRecord:
    """Create the derived dataset, or compute it again, at an operator's request; return its job.

    A recipe with ``refresh_on`` runs over its input's whole published coverage and replaces the
    store, as a full refresh does; one without runs over the range its arguments fix.

    The job is one of the dataset's refreshes: it waits behind one already running, and once it
    is created, updates of the input refresh the dataset (`consume`). Raises an HTTPException
    the caller can pass on: 409 while a data source it reads (its input, or another such as the
    normal an anomaly compares with) cannot be loaded, or while its workflow no longer fits it.
    """
    from uuid import uuid4

    from open_geo_service.ingestions.services import openeo_collection_artifact
    from open_geo_service.openeo.jobs import store_get_job
    from open_geo_service.shared.persistence import index_lock

    with index_lock(api_config.get_data_root() / "derivations" / recipe.output):
        # Under the lock `_refresh` takes: an update of the input either lands before the
        # coverage is read, and this run covers it, or is handled after the job exists, and
        # queues behind it.
        try:
            definition = _definition(recipe)
        except RecipeWorkflowError as exc:
            raise HTTPException(status_code=409, detail=f"'{recipe.output}' cannot run: {exc}") from None
        _refuse_missing(recipe, definition.snapshot)
        interval: list[str] | None = None
        if recipe.input is not None:
            artifact = openeo_collection_artifact(recipe.input)
            temporal = artifact.coverage.temporal if artifact is not None else None
            if temporal is None or temporal.start is None or temporal.end is None:
                raise HTTPException(
                    status_code=409, detail=f"'{recipe.input}' has no time range for '{recipe.output}' to follow"
                )
            interval = [temporal.start, temporal.end]
        jobs = _jobs(recipe.output)
        # No event to name, so a fresh id: each request is its own run.
        source = _Source(f"{_RUN_PREFIX}{uuid4().hex}", _FULL, recipe.digest, definition.digest)
        job = _create(recipe, definition, source, interval, merge=False, requested=True)
        _start_next(recipe.output, [*jobs, job])
    logger.info("Running derived dataset %s as job %s (%s)", recipe.output, job.id, job.title)
    return store_get_job(job.id) or job


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def consume(events: list[JobEvent]) -> None:
    """Refresh the derived datasets whose driving dataset these events updated."""
    updates = [event for event in events if _is_update(event)]
    if not updates or api_config.is_reader():
        return
    for recipe in list_recipes():
        mine = [event for event in updates if event.data["dataset_id"] == recipe.input]
        if not mine:
            continue
        try:
            _refresh(recipe, mine)
        except RecipeWorkflowError as exc:
            logger.warning("Derived dataset %s was not refreshed: %s", recipe.output, exc)
        except Exception:
            logger.exception("Derived dataset %s could not be refreshed", recipe.output)


def reconcile() -> None:
    """At startup, refresh each derived dataset for the updates of its input a stopped process missed.

    Reads the event log once and handles again every update since the dataset was created;
    those before are covered by the run that created it. One already handled creates nothing
    (`_plan`), so an update whose ranges a stopped process left part-created is completed,
    even after a later update was handled. An update stamped before the read but persisted
    after it can only come from a native job still unfinished, so the bound moves back to the
    oldest of those.
    """
    from open_geo_service.jobs.events import read_event_log

    if api_config.is_reader():
        return
    found = [recipe for recipe in list_recipes() if recipe.input is not None]
    if not found:
        return
    log = read_event_log()
    for recipe in found:
        updates = [event for event in log.events if _is_update(event) and event.data["dataset_id"] == recipe.input]
        try:
            created = next(
                (
                    _utc(event.time)
                    for event in log.events
                    if _is_update(event) and event.data["dataset_id"] == recipe.output
                ),
                None,
            )
            jobs = _jobs(recipe.output)
            # A dataset whose creation is no longer in the log: its first refresh bounds it.
            since = created if created is not None else (jobs[0].created if jobs else None)
            if since is None:
                continue  # never published, so nothing to keep current
            since = _utc(since) if log.open_since is None else min(_utc(since), _utc(log.open_since))
            _refresh(recipe, updates, since=since)
        except RecipeWorkflowError as exc:
            logger.warning("Derived dataset %s was not reconciled: %s", recipe.output, exc)
        except Exception:
            logger.exception("Derived dataset %s could not be reconciled", recipe.output)


def start_waiting() -> None:
    """Start the next waiting run of each derived dataset that has none running. Reads no event log."""
    from open_geo_service.shared.persistence import index_lock

    if api_config.is_reader():
        return
    for recipe in list_recipes():
        try:
            with index_lock(api_config.get_data_root() / "derivations" / recipe.output):
                _start_next(recipe.output, _jobs(recipe.output))
        except Exception:
            logger.exception("Derived dataset %s could not start its next refresh", recipe.output)


def on_job_finished(job: OpenEOJobRecord) -> None:
    """Start the refresh waiting behind one that just finished. Never raises."""
    from open_geo_service.shared.persistence import index_lock

    trigger = job.trigger_id
    if not isinstance(trigger, str) or not trigger.startswith(TRIGGER_PREFIX):
        return
    output = trigger.removeprefix(TRIGGER_PREFIX)
    try:
        with index_lock(api_config.get_data_root() / "derivations" / output):
            _start_next(output, _jobs(output))
    except Exception:
        logger.exception("Derived dataset %s could not start its next refresh", output)
