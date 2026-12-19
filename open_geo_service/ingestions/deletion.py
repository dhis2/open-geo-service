"""Deleting a managed dataset: its records, its sync schedule and its folder (docs/reference/api.md).

A delete marks the dataset in the state database in the transaction that removes its records,
then removes its files and the mark. A delete stopped in between is finished by the next one or
at startup (`finish_interrupted_deletes`), and while the mark is there no new record of the id
is written (`records.DatasetBeingDeleted`), so a new ingest cannot start on half-removed files.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Mapping
from contextlib import ExitStack
from dataclasses import dataclass
from typing import Any

from open_geo_service import storage
from open_geo_service.data_registry.services import datasets as templates
from open_geo_service.derivations import service as derivations
from open_geo_service.derivations.inputs import recipe_inputs
from open_geo_service.ingestions import records as record_store
from open_geo_service.ingestions.services import rewrite_catalog
from open_geo_service.jobs.models import JobStatus
from open_geo_service.jobs.service import get_job_service
from open_geo_service.openeo.job_store import store_list_jobs
from open_geo_service.openeo.schemas import OpenEOJobStatus
from open_geo_service.openeo.workflows import freeze_process_graph
from open_geo_service.pipelines import store as pipeline_store
from open_geo_service.pipelines import workflow
from open_geo_service.pipelines.service import destination_plugins
from open_geo_service.profiles import build as profile_build
from open_geo_service.scheduler.service import get_scheduler_service
from open_geo_service.shared.time import utc_now
from open_geo_service.shared.urls import require_segment_safe_id
from open_geo_service.state import db
from open_geo_service.storage import layout, retention, writer_lease

logger = logging.getLogger(__name__)


class DatasetInUse(Exception):
    """A delete refused: the dataset is being written, or a pipeline or recipe uses it. Each reason is a sentence."""

    def __init__(self, dataset_id: str, reasons: list[str]) -> None:
        self.reasons = reasons
        super().__init__(f"Dataset '{dataset_id}' cannot be deleted: " + " ".join(reasons))


class DeleteUnfinished(Exception):
    """The dataset is deleted, but some of its files remain; a later delete or startup removes them."""


@dataclass(frozen=True)
class Deleted:
    """What a delete removed."""

    dataset_id: str
    records: int
    files: int
    schedule: bool
    template: bool


def delete_dataset(dataset_id: str) -> Deleted:
    """Delete every version of *dataset_id*, its sync schedule and its folders, then rewrite the catalog.

    Its folder of every kind is removed: an instance from before one id named one dataset can
    hold a raster and a table under the same id.

    Raises `LookupError` for a dataset with no records and no unfinished delete,
    :class:`DatasetInUse` while it is written or a pipeline or recipe uses it, and
    :class:`DeleteUnfinished` when its files could not all be removed. Its access
    restriction stays, so data ingested again under the same id is restricted as before.
    """
    try:
        require_segment_safe_id(dataset_id, "dataset id")
    except ValueError as exc:
        raise LookupError(f"Unknown dataset '{dataset_id}'") from exc
    if not record_store.dataset_records(dataset_id) and not _is_marked(dataset_id):
        raise LookupError(f"Unknown dataset '{dataset_id}'")
    if reasons := _uses(dataset_id):
        raise DatasetInUse(dataset_id, reasons)
    with ExitStack() as held:
        # Every writer of the dataset takes one of these, so none starts while it is deleted.
        for lock in (retention.store_lock(layout.raster_store(dataset_id)), writer_lease.dataset_lock(dataset_id)):
            if not lock.acquire(blocking=False):
                raise DatasetInUse(dataset_id, ["An ingest, sync or refresh is writing it now."])
            held.callback(lock.release)
        removed, schedule = _forget(dataset_id)
        _reload_schedules(schedule)
        profile_build.datasets_changed({dataset_id})
        try:
            return _remove_files(dataset_id, records=removed, schedule=schedule)
        except OSError as exc:
            raise DeleteUnfinished(
                f"Dataset '{dataset_id}' is deleted, but some of its files could not be removed yet ({exc}); "
                "deleting it again or restarting GeoService removes them"
            ) from exc


def finish_interrupted_deletes() -> list[str]:
    """Finish every delete a stop interrupted; return their dataset ids. Run by the writer at startup."""
    finished: list[str] = []
    for dataset_id in _marked():
        try:
            _remove_files(dataset_id, records=0, schedule=False)
        except OSError:
            logger.exception("Could not finish deleting dataset '%s'; deleting it again retries", dataset_id)
            continue
        finished.append(dataset_id)
    return finished


def _uses(dataset_id: str) -> list[str]:
    """Why *dataset_id* cannot be deleted now, one sentence each; empty when it can."""
    reasons = [f"Job '{job}' is writing it; wait for it to finish or cancel it." for job in _writing_jobs(dataset_id)]
    reasons += [
        f"Pipeline '{pipeline_id}' {verb} it; change or delete the pipeline first."
        for pipeline_id, verb in _pipelines(dataset_id)
    ]
    reasons += [
        f"Derived dataset '{output}' is computed from it; delete '{output}' first, or change its recipe."
        for output in _recipes_reading(dataset_id)
    ]
    return reasons


def _writing_jobs(dataset_id: str) -> list[str]:
    """The native and openEO jobs queued or running that write *dataset_id*."""
    active = {JobStatus.ACCEPTED, JobStatus.RUNNING, JobStatus.RETRYING}
    native = [
        job.job_id
        for job in get_job_service().list_jobs().jobs
        if job.status in active and dataset_id in (job.request.get("dataset_id"), job.request.get("collection_id"))
    ]
    running = {OpenEOJobStatus.QUEUED, OpenEOJobStatus.RUNNING}
    publishing = [
        job.id
        for job in store_list_jobs()
        if (
            job.publication is not None
            and job.publication.dataset_id == dataset_id
            and job.publication.state in ("planned", "committing")
        )
        # Its publication is planned only once the result is computed, which can take long.
        or (job.status in running and dataset_id in _saved_datasets(job.process))
    ]
    return (
        native
        + publishing
        + [job.id for job in derivations.pending_refresh_jobs(dataset_id) if job.id not in publishing]
    )


def _saved_datasets(process: Mapping[str, Any]) -> set[str]:
    """The managed datasets a job's process graph saves to, through the workflows it calls too."""
    graph = process.get("process_graph")
    if not isinstance(graph, dict):
        return set()
    try:
        graph = freeze_process_graph(graph)
    except ValueError:  # a workflow it calls is gone or calls itself: the job cannot reach its save
        return set()
    return set(_save_targets(graph))


def _save_targets(value: Any) -> Iterator[str]:
    if isinstance(value, Mapping):
        arguments = value.get("arguments")
        if value.get("process_id") == "save_result" and isinstance(arguments, Mapping):
            options = arguments.get("options")
            if isinstance(options, Mapping) and isinstance(target := options.get("dataset_id"), str):
                yield target
        for item in value.values():
            yield from _save_targets(item)
    elif isinstance(value, list):
        for item in value:
            yield from _save_targets(item)


def _pipelines(dataset_id: str) -> list[tuple[str, str]]:
    """``(pipeline id, "reads" or "writes")`` for each pipeline that reads or writes *dataset_id*."""
    plugins = destination_plugins()
    found: list[tuple[str, str]] = []
    for record in pipeline_store.list_records():
        spec = record.spec
        plugin = plugins.get(spec.destination.plugin)
        if plugin is not None and plugin.written_dataset(spec.destination.settings) == dataset_id:
            found.append((spec.id, "writes"))
        elif any(input_id == dataset_id for _kind, input_id, _parameter in workflow.inputs(spec.workflow)):
            found.append((spec.id, "reads"))
    return found


def _recipes_reading(dataset_id: str) -> list[str]:
    """The derived datasets that exist and whose recipe reads *dataset_id*; a recipe never run uses nothing."""
    found: list[str] = []
    for recipe in derivations.list_recipes():
        if recipe.output == dataset_id or not record_store.dataset_records(recipe.output):
            continue
        try:
            reads = {read.dataset_id for read in recipe_inputs(recipe, derivations.recipe_workflow(recipe))}
        except derivations.RecipeWorkflowError:
            # Its workflow cannot run it now; the arguments still name what it was made from.
            reads = {value for value in recipe.arguments.values() if isinstance(value, str)}
        if dataset_id in reads:
            found.append(recipe.output)
    return found


def _forget(dataset_id: str) -> tuple[int, bool]:
    """Remove the records and the schedule of *dataset_id* and mark it, in one transaction; rewrite the catalog.

    Return how many records were removed and whether there was a schedule.
    """
    with db.store_write() as connection:
        removed = connection.execute("SELECT count(*) FROM records WHERE dataset_id = ?", (dataset_id,)).fetchone()[0]
        connection.execute("DELETE FROM records WHERE dataset_id = ?", (dataset_id,))
        schedule = connection.execute("DELETE FROM schedules WHERE dataset_id = ?", (dataset_id,)).rowcount > 0
        connection.execute(
            "INSERT INTO dataset_deletions VALUES (?, ?) ON CONFLICT (dataset_id) DO NOTHING",
            (dataset_id, db.utc_text(utc_now())),
        )
    rewrite_catalog()
    return int(removed), schedule


def _reload_schedules(changed: bool) -> None:
    if not changed:
        return
    service = get_scheduler_service()
    service.reload()
    if reason := service.status().reload_error:
        logger.warning("The deleted dataset's schedule is removed, but the scheduler could not reload: %s", reason)


def _remove_files(dataset_id: str, *, records: int, schedule: bool) -> Deleted:
    """Remove *dataset_id*'s folder of every kind and its generated template, then its mark."""
    files = sum(storage.remove_folder(layout.dataset_dir(kind, dataset_id)) for kind in layout.Kind)
    template = templates.remove_generated_template(dataset_id)
    with db.store_write() as connection:
        connection.execute("DELETE FROM dataset_deletions WHERE dataset_id = ?", (dataset_id,))
    logger.info("Deleted dataset '%s': %d records, %d files", dataset_id, records, files)
    return Deleted(dataset_id, records=records, files=files, schedule=schedule, template=template)


def _is_marked(dataset_id: str) -> bool:
    query = "SELECT 1 FROM dataset_deletions WHERE dataset_id = ?"
    return db.connection().execute(query, (dataset_id,)).fetchone() is not None


def _marked() -> list[str]:
    rows = db.connection().execute("SELECT dataset_id FROM dataset_deletions ORDER BY dataset_id").fetchall()
    return [str(row[0]) for row in rows]
