"""Derived dataset recipes: what a template may declare, and refreshing after the input updates."""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest

from open_geo_service.data_registry import recipes
from open_geo_service.data_registry.recipes import Recipe
from open_geo_service.derivations import service as derivations
from open_geo_service.ingestions.services import get_latest_artifact_for_dataset_or_404
from open_geo_service.jobs import dispatch
from open_geo_service.jobs.models import DATASET_UPDATED_EVENT_TYPE, JobEvent
from open_geo_service.openeo import execution, workflows
from open_geo_service.openeo import jobs as openeo_jobs
from open_geo_service.openeo.execution import SaveResultEnvelope
from open_geo_service.openeo.schemas import OpenEOJobRecord, OpenEOJobStatus
from tests.conftest import MountedClientFactory
from tests.test_managed_publish_units import managed_instance  # noqa: F401  # pyright: ignore[reportUnusedImport]
from tests.test_openeo_publication_events import (
    _DATASET,
    _cube,
    _job,
    service,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)

_ANOMALY = Recipe(
    output="rain_anomaly",
    workflow="climate_anomaly",
    arguments={"observed_dataset_id": "rain", "normal_dataset_id": "rain_normal", "variable": "tp"},
    refresh_on="observed_dataset_id",
)


def test_both_forms_name_their_workflow_and_only_a_recipe_runs() -> None:
    named = {"id": "rain_normal", "produced_by": "climate_normal"}
    recipe = {"id": "rain_anomaly", "produced_by": {"workflow": "climate_anomaly", **_recipe_body()}}

    assert [recipes.producing_workflow(t) for t in (named, recipe)] == ["climate_normal", "climate_anomaly"]
    assert recipes.recipe(named) is None
    assert recipes.recipe(recipe) == _ANOMALY
    assert _ANOMALY.input == "rain"
    changed = replace(_ANOMALY, arguments={**_ANOMALY.arguments, "variable": "t2m"})
    assert changed.digest != _ANOMALY.digest


def _recipe_body() -> dict[str, Any]:
    return {"arguments": dict(_ANOMALY.arguments), "refresh_on": "observed_dataset_id"}


def test_an_instance_recipe_is_refreshed_by_the_dataset_it_names(derived_templates: dict[str, str]) -> None:
    drivers = {recipe.output: recipe.input for recipe in derivations.list_recipes()}

    assert drivers == {derived_templates["anomaly"]: "chirps3_precipitation_monthly"}


def test_startup_warns_of_recipes_their_workflow_cannot_run_and_starts(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, derived_templates: dict[str, str]
) -> None:
    """A workflow can be edited through the API, so one that cannot run a recipe leaves the instance starting."""

    def warned() -> dict[str, str]:
        return {r.args[0]: str(r.args[1]) for r in caplog.records if r.name == derivations.logger.name}  # type: ignore[index]

    derivations.validate_recipes()  # the instance's recipes run
    assert warned() == {}

    broken = [
        Recipe(output="a", workflow="no_such_workflow", arguments={}),
        Recipe(output="b", workflow="aggregate_by_features", arguments={}),
        Recipe(output="c", workflow="climate_anomaly", arguments={**_ANOMALY.arguments, "unknown": 1}),
        Recipe(output="d", workflow="climate_anomaly", arguments={"observed_dataset_id": "rain"}),
        Recipe(output="e", workflow="climate_anomaly", arguments=dict(_ANOMALY.arguments)),
        replace(_ANOMALY, output="f", arguments={**_ANOMALY.arguments, "temporal_extent": ["2020-01", "2020-12"]}),
        replace(_ANOMALY, output="i", workflow="draft_anomaly"),
    ]
    monkeypatch.setattr(derivations, "list_recipes", lambda: broken)
    monkeypatch.setattr(derivations, "_templates", lambda: [{"id": "rain"}])
    draft = _draft_anomaly().model_copy(update={"id": "draft_anomaly"})
    real = workflows.get_workflow
    monkeypatch.setattr(workflows, "get_workflow", lambda i: draft if i == "draft_anomaly" else real(i))

    derivations.validate_recipes()  # starts

    # Each warned of, with the reason its page gives.
    assert warned().keys() == {"a", "b", "c", "d", "e", "f", "i"}
    for output, expected in {
        "a": "workflow 'no_such_workflow' is not registered",
        "b": "workflow 'aggregate_by_features' does not publish",
        "c": "'unknown' is not a parameter of workflow 'climate_anomaly'",
        "d": "missing argument(s) normal_dataset_id, variable",
        "e": "set 'temporal_extent': a recipe without refresh_on runs over a fixed range",
        "f": "leave 'temporal_extent' out",
        "i": "workflow 'draft_anomaly' does not publish",
    }.items():
        assert expected in warned()[output], output


def test_startup_refuses_recipes_whose_templates_are_wrong(monkeypatch: pytest.MonkeyPatch) -> None:
    """Wrong in the template files themselves, which nothing at runtime can fix: a loop must never run."""
    looping = [
        replace(_ANOMALY, output="g", arguments={**_ANOMALY.arguments, "observed_dataset_id": "h"}),
        replace(_ANOMALY, output="h", arguments={**_ANOMALY.arguments, "observed_dataset_id": "g"}),
    ]
    monkeypatch.setattr(derivations, "list_recipes", lambda: [*looping, _ANOMALY])
    monkeypatch.setattr(derivations, "_templates", lambda: [{"id": i} for i in ("g", "h")])

    with pytest.raises(ValueError) as refused:
        derivations.validate_recipes()

    message = str(refused.value)
    for expected in (
        *(f"'{output}': its updates lead back to itself" for output in ("g", "h")),
        "'rain_anomaly': refresh_on names 'rain', which is not a dataset template",
    ):
        assert expected in message


def _draft_anomaly() -> Any:
    """The anomaly workflow saving its result as a draft: the page would promise a published dataset."""
    anomaly = workflows.get_workflow("climate_anomaly")
    assert anomaly is not None
    save = anomaly.process_graph["save"]
    options = {**save["arguments"]["options"], "publish": False}
    graph = {**anomaly.process_graph, "save": {**save, "arguments": {**save["arguments"], "options": options}}}
    return anomaly.model_copy(update={"process_graph": graph})


class _FakeOpenEO:
    """Records the jobs refreshes create; nothing runs until a test says how it ended."""

    def __init__(self) -> None:
        self.jobs: dict[str, OpenEOJobRecord] = {}

    def create_triggered_job(
        self,
        body: Any,
        *,
        source_event_id: str,
        trigger_id: str,
        max_attempts: int = 1,
        merge_publication: bool = False,
    ) -> tuple[OpenEOJobRecord, bool]:
        job_id = openeo_jobs.triggered_job_id(source_event_id, trigger_id)
        if job_id in self.jobs:
            return self.jobs[job_id], False
        self.jobs[job_id] = OpenEOJobRecord(
            id=job_id,
            title=body.title,
            description=body.description,
            process=body.process,
            status=OpenEOJobStatus.CREATED,
            created=datetime.now(UTC),
            trigger_id=trigger_id,
            source_event_id=source_event_id,
            max_attempts=max_attempts,
            merge_publication=merge_publication,
        )
        return self.jobs[job_id], True

    def start_triggered_job(self, job_id: str) -> bool:
        if self.jobs[job_id].status != OpenEOJobStatus.CREATED:
            return False
        self.set(job_id, OpenEOJobStatus.QUEUED)
        return True

    def set(self, job_id: str, status: OpenEOJobStatus) -> OpenEOJobRecord:
        self.jobs[job_id] = self.jobs[job_id].model_copy(update={"status": status})
        return self.jobs[job_id]

    def delete_job(self, job_id: str) -> None:
        del self.jobs[job_id]


def _update(day: int, dataset_id: str = "rain", *changes: tuple[str, str]) -> JobEvent:
    """An update of ``dataset_id`` on day ``day`` of November 2026; by default it changed month ``day``."""
    ranges = changes or ((f"2026-{day:02d}", f"2026-{day:02d}"),)
    return JobEvent(
        event_id=f"{dataset_id}-{day}:0",
        time=datetime(2026, 11, day, tzinfo=UTC),
        type=DATASET_UPDATED_EVENT_TYPE,
        source=f"/datasets/{dataset_id}",
        data={
            "dataset_id": dataset_id,
            "changes": [{"start": start, "end": end} for start, end in ranges],
            "coverage_start": "1991-01",
            "coverage_end": max(end for _, end in ranges),
        },
    )


class _Instance:
    """Recipes, the persisted event log and the derived datasets that exist, as a test sets them."""

    def __init__(self) -> None:
        self.openeo = _FakeOpenEO()
        self.log: list[JobEvent] = []
        self.created: set[str] = set()
        self.recipes = [_ANOMALY]

    def arrive(self, event: JobEvent) -> None:
        """Persist an update and hand it to the live consumer."""
        self.log.append(event)
        derivations.consume([event])

    def job(self, index: int) -> OpenEOJobRecord:
        return list(self.openeo.jobs.values())[index]


@pytest.fixture
def instance(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _Instance:
    from open_geo_service.jobs import events as job_events

    state = _Instance()
    monkeypatch.setattr(derivations.api_config, "get_data_root", lambda: tmp_path)
    monkeypatch.setattr(openeo_jobs, "get_openeo_job_service", lambda: state.openeo)
    monkeypatch.setattr(openeo_jobs, "store_list_jobs", lambda: list(state.openeo.jobs.values()))
    monkeypatch.setattr(job_events, "read_event_log", lambda: job_events.EventLog(list(state.log), None))
    monkeypatch.setattr(derivations, "list_recipes", lambda: state.recipes)
    monkeypatch.setattr(derivations, "_exists", lambda dataset_id: dataset_id in state.created)
    return state


def _graph(start: str, end: str, recipe: Recipe = _ANOMALY) -> dict[str, Any]:
    """The frozen graph a refresh of ``recipe`` over ``start`` to ``end`` submits."""
    arguments = {**recipe.arguments, "output_dataset_id": recipe.output, "temporal_extent": [start, end]}
    return workflows.freeze_process_graph(
        {"derive": {"process_id": recipe.workflow, "arguments": arguments, "result": True}}
    )


def test_a_derived_dataset_recomputes_each_range_its_input_changed_one_at_a_time(
    instance: _Instance, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    fake = instance.openeo
    queued, created, finished = OpenEOJobStatus.QUEUED, OpenEOJobStatus.CREATED, OpenEOJobStatus.FINISHED

    instance.arrive(_update(1))
    assert fake.jobs == {}  # never created, so nothing to keep current
    instance.created.add("rain_anomaly")
    instance.log.append(_update(2, "rain_anomaly"))  # an operator ran the workflow by hand
    derivations.reconcile()
    assert fake.jobs == {}  # the creating run covers update 1

    # A sync that replaced a preliminary month and added one: each range alone, merged into the store.
    instance.arrive(_update(3, "rain", ("2026-01", "2026-01"), ("2026-03", "2026-03")))
    first, second = instance.job(0), instance.job(1)
    assert [first.status, second.status] == [queued, created]  # one refresh at a time
    assert first.process["process_graph"] == _graph("2026-01", "2026-01")
    assert second.process["process_graph"] == _graph("2026-03", "2026-03")
    assert first.merge_publication and second.merge_publication and first.trigger_id == "derive:rain_anomaly"
    instance.arrive(_update(4))
    derivations.consume([instance.log[-1]])  # the same update again
    assert len(fake.jobs) == 3
    fake.set(first.id, finished)
    derivations.on_job_finished(fake.jobs[first.id])
    assert fake.jobs[second.id].status == queued

    fake.set(second.id, OpenEOJobStatus.ERROR)
    derivations.start_waiting()  # the maintenance pass starts what waited behind it
    assert instance.job(2).status == queued
    fake.set(instance.job(2).id, finished)
    instance.arrive(_update(5))
    full = instance.job(3)
    # Month 3 was never written, so the next update recomputes the whole history.
    assert not full.merge_publication and full.process["process_graph"] == _graph("1991-01", "2026-05")
    fake.set(full.id, finished)
    instance.arrive(_update(6))
    assert instance.job(4).merge_publication  # back to the changed range
    fake.set(instance.job(4).id, finished)

    changed = replace(_ANOMALY, arguments={**_ANOMALY.arguments, "variable": "t2m"})
    instance.recipes[0] = changed
    derivations.reconcile()
    assert len(fake.jobs) == 6  # a changed recipe recomputes the whole history at startup
    assert instance.job(5).process["process_graph"] == _graph("1991-01", "2026-06", changed)
    fake.set(instance.job(5).id, finished)
    derivations.reconcile()
    assert len(fake.jobs) == 6
    registered = workflows.get_workflow
    edited = registered("climate_anomaly").model_copy(  # type: ignore[union-attr]
        update={"description": "edited", "process_graph": {**registered("climate_anomaly").process_graph, "note": {}}}  # type: ignore[union-attr]
    )
    monkeypatch.setattr(
        workflows, "get_workflow", lambda name: edited if name == "climate_anomaly" else registered(name)
    )
    instance.arrive(_update(7))
    assert not instance.job(6).merge_publication  # so does a changed workflow, at its next update
    # A workflow edited so it can no longer run the recipe: the update is not acted on, and says why.
    draft = _draft_anomaly()
    monkeypatch.setattr(
        workflows, "get_workflow", lambda name: draft if name == "climate_anomaly" else registered(name)
    )
    instance.arrive(_update(8))
    assert len(fake.jobs) == 7
    assert "rain_anomaly was not refreshed: workflow 'climate_anomaly' does not publish" in caplog.text
    monkeypatch.setattr(derivations.api_config, "is_reader", lambda: True)
    instance.arrive(_update(9))
    assert len(fake.jobs) == 7


def test_an_operator_creates_and_reruns_a_derived_dataset_by_ingesting_it(
    instance: _Instance, monkeypatch: pytest.MonkeyPatch, client: Any, mounted_client_factory: MountedClientFactory
) -> None:
    """`POST /ingestions` runs the recipe, as the data source page does; the dataset then keeps current (CLIM-2072)."""
    from types import SimpleNamespace

    from open_geo_service.ingestions import services as ingestion_services

    fake = instance.openeo
    fixed = Recipe(
        output="rain_anomaly_2020",
        workflow="climate_anomaly",
        arguments={**_ANOMALY.arguments, "temporal_extent": ["2020-01", "2020-12"]},
    )
    templates = {
        recipe.output: {
            "id": recipe.output,
            "produced_by": {
                "workflow": recipe.workflow,
                "arguments": recipe.arguments,
                "refresh_on": recipe.refresh_on,
            },
        }
        for recipe in (_ANOMALY, fixed)
    }
    monkeypatch.setattr(ingestion_services, "get_ingestable_template", templates.get)
    monkeypatch.setattr(openeo_jobs, "store_get_job", fake.jobs.get)
    stored: dict[str, tuple[str, str, bool]] = {}  # each input's coverage, and whether it is published
    reading = threading.Event()
    slow_read = False

    def published() -> dict[str, Any]:
        if slow_read:
            reading.set()
            time.sleep(0.2)  # long enough for an update to arrive while the run reads the coverage
        coverage = {i: SimpleNamespace(start=s, end=e) for i, (s, e, public) in stored.items() if public}
        return {i: SimpleNamespace(coverage=SimpleNamespace(temporal=t)) for i, t in coverage.items()}

    monkeypatch.setattr(ingestion_services, "openeo_collection_artifact", lambda i: published().get(i))
    monkeypatch.setattr(ingestion_services, "dataset_artifacts", lambda i: [SimpleNamespace()] if i in stored else [])
    monkeypatch.setattr(derivations, "_templates", lambda: [{"id": i} for i in ("rain", "rain_normal", *templates)])

    def ingest(dataset_id: str, **body: Any) -> Any:
        return client.post("/ingestions", json={"dataset_id": dataset_id, **body})

    # Every data source it reads must be published, the normal it compares with as much as its input.
    refused = ingest("rain_anomaly")
    assert refused.status_code == 409 and "from 'rain', 'rain_normal', which" in refused.json()["detail"]
    stored["rain"] = ("1991-01", "2026-01", False)
    detail = ingest("rain_anomaly").json()["detail"]
    assert "from 'rain_normal', which" in detail and "'rain', held only as a draft" in detail
    assert fake.jobs == {}
    stored["rain"] = ("1991-01", "2026-01", True)
    stored["rain_normal"] = ("1", "12", True)

    # An update arriving while the run reads its input's coverage waits for the run's job, then queues behind it.
    slow_read = True
    responses: list[Any] = []
    running = threading.Thread(target=lambda: responses.append(ingest("rain_anomaly")))
    running.start()
    assert reading.wait(5)
    instance.arrive(_update(2))
    running.join(5)
    slow_read = False
    [created] = responses
    assert created.status_code == 202, created.text
    first, behind = instance.job(0), instance.job(1)
    assert created.headers["location"] == f"/jobs/{first.id}" == f"/jobs/{created.json()['ingestion_id']}"
    # Over the input's whole coverage, replacing the store, as a full refresh does.
    assert first.status == OpenEOJobStatus.QUEUED and not first.merge_publication
    assert first.process["process_graph"] == _graph("1991-01", "2026-01") and first.trigger_id == "derive:rain_anomaly"
    assert behind.status == OpenEOJobStatus.CREATED and behind.merge_publication

    # A first run that publishes nothing leaves the next attempt to the operator.
    fake.set(first.id, OpenEOJobStatus.ERROR)
    derivations.on_job_finished(fake.jobs[first.id])
    assert list(fake.jobs) == [first.id]
    instance.arrive(_update(3))
    assert list(fake.jobs) == [first.id]
    assert ingest("rain_anomaly").status_code == 202
    assert instance.job(1).status == OpenEOJobStatus.QUEUED and not instance.job(1).merge_publication
    fake.set(instance.job(1).id, OpenEOJobStatus.FINISHED)
    instance.created.add("rain_anomaly")
    derivations.on_job_finished(instance.job(1))

    # Every run covers the whole range.
    for body in ({"start": "2025-06"}, {"end": "2025-12"}, {"overwrite": True}):
        assert "leave start, end and overwrite out" in ingest("rain_anomaly", **body).json()["detail"]
    assert "publishes it" in ingest("rain_anomaly", publish=False).json()["detail"]
    assert "leave start, end and overwrite out" in ingest("rain_anomaly_2020", start="2020-01").json()["detail"]
    mounted = mounted_client_factory("/geoservice").post("/ingestions", json={"dataset_id": "rain_anomaly_2020"})
    assert mounted.status_code == 202 and mounted.headers["location"] == f"/geoservice/jobs/{instance.job(2).id}"
    assert instance.job(2).process["process_graph"] == _graph("2020-01", "2020-12", fixed)
    assert instance.job(2).status == OpenEOJobStatus.QUEUED and not instance.job(2).merge_publication
    assert len(fake.jobs) == 3

    # Its workflow edited since startup to save a draft: refused on the snapshot the run would submit.
    draft = _draft_anomaly()
    real = workflows.get_workflow
    monkeypatch.setattr(workflows, "get_workflow", lambda i: draft if i == "climate_anomaly" else real(i))
    edited = ingest("rain_anomaly")
    assert edited.status_code == 409 and "does not publish" in edited.json()["detail"]
    assert len(fake.jobs) == 3


def test_a_refresh_loads_a_feature_collection_bound_by_id_at_its_current_version(
    instance: _Instance, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from open_geo_service.features import services as feature_services

    refreshed = datetime(2026, 9, 1, 6, tzinfo=UTC)
    monkeypatch.setattr(
        feature_services, "registered_collection", {"districts": SimpleNamespace(created_at=refreshed)}.get
    )
    # The workflow declares the parameter but does not use it; the node the binding adds is what counts.
    anomaly = workflows.get_workflow("climate_anomaly")
    assert anomaly is not None
    declared = [*anomaly.parameters, {"name": "geometries", "schema": {"type": "object", "subtype": "geojson"}}]
    taking_geometries = anomaly.model_copy(update={"parameters": declared})
    real = workflows.get_workflow
    monkeypatch.setattr(workflows, "get_workflow", lambda i: taking_geometries if i == "climate_anomaly" else real(i))
    bound = {**_ANOMALY.arguments, "geometries": {"from_features": "districts"}}
    instance.recipes = [replace(_ANOMALY, arguments=bound)]
    instance.created.add("rain_anomaly")
    instance.arrive(_update(1))

    [job] = instance.openeo.jobs.values()
    assert job.process["process_graph"]["features_districts"] == {
        "process_id": "load_features",
        "arguments": {"id": "districts", "version": refreshed.isoformat()},
    }


def test_updates_handled_at_once_start_one_refresh(instance: _Instance, monkeypatch: pytest.MonkeyPatch) -> None:
    instance.created.add("rain_anomaly")
    creating = threading.Event()
    create = instance.openeo.create_triggered_job

    def slow_create(*args: Any, **kwargs: Any) -> tuple[OpenEOJobRecord, bool]:
        creating.set()
        time.sleep(0.2)  # long enough for the second update to look while the first creates
        return create(*args, **kwargs)

    monkeypatch.setattr(instance.openeo, "create_triggered_job", slow_create)
    first = threading.Thread(target=instance.arrive, args=(_update(1),))
    first.start()
    assert creating.wait(5)
    instance.arrive(_update(2))
    first.join(5)

    assert not first.is_alive()
    assert [job.status for job in instance.openeo.jobs.values()] == [OpenEOJobStatus.QUEUED, OpenEOJobStatus.CREATED]


def test_a_restart_creates_the_range_a_stop_left_uncreated_after_a_later_update(instance: _Instance) -> None:
    instance.created.add("rain_anomaly")
    instance.log.append(_update(2, "rain_anomaly"))
    instance.arrive(_update(3, "rain", ("2026-01", "2026-01"), ("2026-03", "2026-03")))
    left = instance.job(1)
    del instance.openeo.jobs[left.id]  # the process stopped after creating the first range's job
    instance.arrive(_update(4))  # handled before the restart

    derivations.reconcile()
    assert instance.openeo.jobs[left.id].process["process_graph"] == _graph("2026-03", "2026-03")
    assert len(instance.openeo.jobs) == 3
    derivations.reconcile()
    assert len(instance.openeo.jobs) == 3


def test_a_restart_recomputes_up_to_the_newest_update_after_a_missed_one(instance: _Instance) -> None:
    instance.created.add("rain_anomaly")
    instance.log.append(_update(1, "rain_anomaly"))
    instance.log.append(_update(2))  # persisted while the service was down, never handled live
    instance.arrive(_update(3))
    [march] = instance.openeo.jobs.values()
    instance.openeo.set(march.id, OpenEOJobStatus.ERROR)  # month 2 is missing, so month 3 cannot merge

    derivations.reconcile()
    [full] = [job for job in instance.openeo.jobs.values() if job.id != march.id]
    # Update 2 calls for the full refresh, but it reaches month 3, which no other job will write.
    assert not full.merge_publication and full.process["process_graph"] == _graph("1991-01", "2026-03")
    derivations.reconcile()
    assert len(instance.openeo.jobs) == 2


def test_a_refresh_left_unstarted_waits_while_another_runs(instance: _Instance) -> None:
    """A process that stopped between creating and starting a refresh leaves it CREATED; the
    maintenance pass starts it, but not beside a refresh another process queued since."""
    instance.created.add("rain_anomaly")
    start = instance.openeo.start_triggered_job
    instance.openeo.start_triggered_job = lambda job_id: False  # stopped before starting it
    instance.arrive(_update(1))
    [left] = instance.openeo.jobs.values()
    instance.openeo.start_triggered_job = start
    other = left.model_copy(update={"id": "queued-elsewhere", "status": OpenEOJobStatus.QUEUED})
    instance.openeo.jobs[other.id] = other

    derivations.start_waiting()
    assert instance.openeo.jobs[left.id].status == OpenEOJobStatus.CREATED
    instance.openeo.set(other.id, OpenEOJobStatus.FINISHED)
    derivations.start_waiting()
    assert instance.openeo.jobs[left.id].status == OpenEOJobStatus.QUEUED


def test_one_failing_consumer_does_not_keep_events_from_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    received: list[str] = []

    def fail(_: list[JobEvent]) -> None:
        raise RuntimeError("broken")

    monkeypatch.setattr(
        dispatch,
        "_consumers",
        lambda: [("first", fail), ("second", lambda events: received.extend(e.event_id for e in events))],
    )

    dispatch.consume([_update(1)])

    assert received == ["rain-1:0"]


def _temporal_extent(process: dict[str, Any]) -> list[str]:
    """The interval a refresh job's graph fills in, wherever freezing put it."""
    found: list[list[str]] = []

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "temporal_extent" and isinstance(item, list) and all(isinstance(v, str) for v in item):
                    found.append(cast(list[str], item))
                else:
                    visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit(process["process_graph"])
    return found[0]


def test_an_input_update_refreshes_the_derived_dataset_and_its_pipeline_hears_of_it_across_a_restart(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real job service and publication; only the graph's computed result is stubbed.

    Stops where the pipeline runner receives the derived dataset's update: that an update starts
    one run, and that a run delivers once, are `test_a_dataset_update_runs_the_same_path_once`
    and `test_run_once_stores_its_intent_first_and_delivers_once` in test_pipelines.py.
    """
    first_process = request.getfixturevalue("service")
    from open_geo_service.jobs import store as native_store
    from open_geo_service.jobs.models import JobRecord, JobStatus
    from open_geo_service.pipelines import runner
    from open_geo_service.shared.time import utc_now

    recipe = replace(_ANOMALY, output=_DATASET)
    monkeypatch.setattr(derivations, "list_recipes", lambda: [recipe])
    running = [first_process]
    monkeypatch.setattr(openeo_jobs, "get_openeo_job_service", lambda: running[0])
    heard: list[str] = []
    monkeypatch.setattr(
        runner,
        "consume",
        lambda events: heard.extend(e.data["dataset_id"] for e in events if e.type == "dataset.updated"),
    )

    def started(openeo: Any) -> None:
        openeo.set_event_consumer(dispatch.consume)
        openeo.set_finished_listener(derivations.on_job_finished)

    def synced(number: int, *changes: tuple[str, str]) -> JobEvent:
        """The input's update, persisted with its sync job, after the run that created the dataset."""
        event = _update(number, "rain", *changes).model_copy(update={"time": utc_now()})
        native_store.create_job_record(
            JobRecord(
                job_id=f"sync-{number}",
                process_id="sync",
                status=JobStatus.SUCCESSFUL,
                created_at=utc_now(),
                events=[event],
            )
        )
        return event

    def refreshes(expected: int, published: int | None = None) -> list[OpenEOJobRecord]:
        """The finished refreshes, oldest first, once ``expected`` finished and ``published`` (all) published."""
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            done = [
                job
                for job in openeo_jobs.store_list_jobs()
                if job.trigger_id == f"derive:{_DATASET}" and job.status == OpenEOJobStatus.FINISHED
            ]
            if len(done) >= expected and heard.count(_DATASET) >= (expected if published is None else published):
                return sorted(done, key=lambda job: (job.created, job.id))
            time.sleep(0.05)
        pytest.fail(f"expected {expected} finished refreshes of {_DATASET}")

    started(first_process)
    _job("created-by-hand", 1.0, monkeypatch)  # the operator creates the derived dataset once
    first_process._execute("created-by-hand")
    heard.clear()

    dispatch.consume([synced(1)])
    [first] = refreshes(1)
    assert first.process["process_graph"] == workflows.freeze_process_graph(
        {
            "derive": {
                "process_id": "climate_anomaly",
                "arguments": {
                    **recipe.arguments,
                    "output_dataset_id": _DATASET,
                    "temporal_extent": ["2026-01", "2026-01"],
                },
                "result": True,
            }
        }
    )
    # The stubbed result's periods, written into the store the operator created.
    assert [event.data["action"] for event in first.events] == ["merge"]

    first_process.shutdown()
    synced(2)  # while no process runs
    restarted = openeo_jobs.OpenEOJobService()
    running[0] = restarted
    try:
        started(restarted)
        derivations.reconcile()  # at startup
        assert len(refreshes(2)) == 2
        # The pipelines hear the input's update, then each refresh's publication.
        assert heard == ["rain", _DATASET, _DATASET]

        # The input has values up to day 4: a refresh of days 4 and 5 leaves day 5 out as empty.
        available = [np.datetime64("2026-01-04")]

        def computed(process: dict[str, Any], *args: Any, **kwargs: Any) -> SaveResultEnvelope:
            start, end = _temporal_extent(process)
            days = int((np.datetime64(end) - np.datetime64(start)) / np.timedelta64(1, "D")) + 1
            empty = max(0, int((np.datetime64(end) - available[0]) / np.timedelta64(1, "D")))
            cube = _cube(2.0, start=start, periods=days, empty_tail=min(empty, days))
            return SaveResultEnvelope(cube, "ZARR", {"dataset_id": _DATASET, "variable": "precip"})

        monkeypatch.setattr(execution, "run_process_graph", computed)
        dispatch.consume([synced(3, ("2026-01-04", "2026-01-05"))])
        held = refreshes(3)[-1]
        assert held.events[0].data["changes"] == [{"start": "2026-01-04", "end": "2026-01-04"}]
        # The next update lists only day 6; its refresh starts at day 5, after the last stored day.
        available[0] = np.datetime64("2026-01-06")
        dispatch.consume([synced(4, ("2026-01-06", "2026-01-06"))])
        caught_up = refreshes(4)[-1]
        assert _temporal_extent(caught_up.process) == ["2026-01-05", "2026-01-06"]
        assert caught_up.events[0].data["changes"] == [{"start": "2026-01-05", "end": "2026-01-06"}]
        # A refresh with no values at all writes nothing and emits no update.
        dispatch.consume([synced(5, ("2026-01-07", "2026-01-07"))])
        nothing = refreshes(5, published=4)[-1]
        assert nothing.events == [] and heard.count(_DATASET) == 4
        assert get_latest_artifact_for_dataset_or_404(_DATASET).coverage.temporal.end == "2026-01-06"
        refreshed = [job for job in openeo_jobs.store_list_jobs() if job.trigger_id == f"derive:{_DATASET}"]
        assert all(job.status == OpenEOJobStatus.FINISHED for job in refreshed)  # none failed, none recomputed all
    finally:
        restarted.shutdown()
