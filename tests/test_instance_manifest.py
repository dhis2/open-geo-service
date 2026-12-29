"""An instance manifest: export what an instance holds and runs, and apply it to another (CLIM-2370).

The end-to-end cases run the commands against the app through its API, as an operator does:
real ingestion jobs, a derived dataset computed by its recipe, and a stored sync schedule.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from open_geo_service import config as api_config
from open_geo_service.cli import main
from open_geo_service.extents import services as extent_services
from open_geo_service.instance_manifest.apply import apply
from open_geo_service.instance_manifest.export import export
from open_geo_service.instance_manifest.instance import Instance, InstanceError
from open_geo_service.instance_manifest.manifest import DatasetEntry, Manifest, ScheduleEntry, dump, read
from open_geo_service.openeo.schemas import WorkflowRecord
from open_geo_service.pipelines.schemas import PipelineSpec
from tests.test_authentication import OPERATOR_SECRET, _turn_on  # pyright: ignore[reportPrivateUsage]

# A fetched monthly source, and a normal its recipe computes from it.
_TEMPLATES = """\
- id: temperature_monthly
  name: Monthly temperature
  description: A test source of monthly temperature.
  variable: tas
  units: degC
  period_type: monthly
  license: CC-BY-4.0
  source_url: https://example.org/source
  sync: {kind: temporal}
  ingestion: {plugin: tests.test_climate_normals.MonthlyTemperaturePlugin}
- id: temperature_monthly_normal
  name: Monthly temperature normal
  description: The mean temperature of each calendar month.
  variable: tas
  units: degC
  period_type: climatology
  sync: {kind: static}
  license: CC-BY-4.0
  produced_by:
    workflow: climate_normal
    arguments:
      dataset_id: temperature_monthly
      variable: tas
      temporal_extent: ["2019-12-01", "2020-12-31"]
      frequency: month
"""


@pytest.fixture
def templates(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "rasters").mkdir()
    (tmp_path / "rasters" / "temperature.yaml").write_text(_TEMPLATES, encoding="utf-8")
    config = api_config.get_config()
    monkeypatch.setattr(api_config, "get_config", lambda: {**config, "plugins_dir": str(tmp_path)})
    monkeypatch.setattr(
        extent_services, "get_extent_or_404", lambda: {"bbox": [-11.75, 8.25, -11.25, 8.75], "country_code": "SLE"}
    )


def _on_app(client: TestClient, *, token: str | None = None) -> Instance:
    """The instance over a real ``httpx.Client`` answered by the app, headers and all.

    ``TestClient`` is built on ``httpx2`` when the MCP SDK is installed, so the app is reached
    through a transport rather than passed in.
    """

    def forward(request: httpx.Request) -> httpx.Response:
        headers = {key: value for key, value in request.headers.items() if key not in ("host", "content-length")}
        answer = client.request(request.method, str(request.url), content=request.content, headers=headers)
        kept = {key: value for key, value in answer.headers.items() if key in ("content-type", "location")}
        return httpx.Response(answer.status_code, headers=kept, content=answer.content)

    return Instance("http://testserver", token=token, http=httpx.Client(transport=httpx.MockTransport(forward)))


_MANIFEST = Manifest(
    # The normal first: it waits for the source it is computed from. The synced source has no
    # end, as in a starter manifest: it is ingested up to the latest period the source has.
    datasets=[
        DatasetEntry(id="temperature_monthly_normal"),
        DatasetEntry(id="temperature_monthly", start="2019-12"),
    ],
    schedules=[ScheduleEntry(dataset_id="temperature_monthly", cron="0 6 * * *")],
)


def test_apply_makes_an_empty_instance_hold_what_the_manifest_lists(client: TestClient, templates: None) -> None:
    instance = _on_app(client)
    lines: list[str] = []

    failed = apply(_MANIFEST, instance, report=lines.append, poll=0.1)

    assert failed == []
    ingests = [line for line in lines if line.startswith("Ingest")]
    assert ingests == [
        "Ingest temperature_monthly from 2019-12 to its latest period",
        "Ingest temperature_monthly_normal",
    ]
    datasets = {item["dataset_id"]: item for item in client.get("/datasets").json()["items"]}
    assert datasets["temperature_monthly"]["extent"]["temporal"] == {"start": "2019-12", "end": "2020-12"}
    assert "temperature_monthly_normal" in datasets
    schedule = client.get("/schedules/sync/temperature_monthly").json()
    assert schedule["cron"] == "0 6 * * *"

    # What it holds is what the manifest says, and applying it again changes nothing.
    exported = export(instance)
    assert sorted(exported.datasets, key=lambda entry: entry.id) == sorted(
        _MANIFEST.datasets, key=lambda entry: entry.id
    )
    assert exported.schedules == _MANIFEST.schedules
    again: list[str] = []
    assert apply(exported, instance, report=again.append, poll=0.1) == []
    assert again == ["Nothing to change: the instance matches the manifest."]

    # Held data is left alone, and the periods it lacks are named, whatever form they are written in.
    longer = Manifest(datasets=[DatasetEntry(id="temperature_monthly", start="1990-01-01", end="2020-12-31")])
    lines.clear()
    assert apply(longer, instance, report=lines.append) == []
    assert lines == [
        "Left temperature_monthly as it is: it holds 2019-12 to 2020-12, "
        "and the manifest asks for 1990-01-01 to 2020-12-31",
        "Nothing to change, but the instance lacks the periods named above.",
    ]
    shorter = Manifest(datasets=[DatasetEntry(id="temperature_monthly", start="2020-01", end="2020-06")])
    lines.clear()
    assert apply(shorter, instance, report=lines.append) == []
    assert lines == ["Nothing to change: the instance matches the manifest."]


def test_a_dry_run_changes_nothing(client: TestClient, templates: None) -> None:
    lines: list[str] = []

    assert apply(_MANIFEST, _on_app(client), dry_run=True, report=lines.append) == []

    assert "Would ingest temperature_monthly from 2019-12 to its latest period" in lines
    assert "Would schedule a sync of temperature_monthly at '0 6 * * *'" in lines
    assert client.get("/datasets").json()["items"] == []
    assert client.get("/schedules").json()["schedules"] == []


def test_a_changed_schedule_is_updated_in_place(client: TestClient, templates: None) -> None:
    instance = _on_app(client)
    assert apply(Manifest(datasets=_MANIFEST.datasets[1:]), instance, report=lambda _: None, poll=0.1) == []
    assert client.post("/schedules/sync", json={"dataset_id": "temperature_monthly", "cron": "0 5 * * *"}).is_success

    assert apply(_MANIFEST, instance, report=lambda _: None) == []

    stored = client.get("/schedules/sync/temperature_monthly").json()
    assert (stored["cron"], stored["enabled"]) == ("0 6 * * *", True)


def test_a_derived_dataset_whose_input_never_comes_is_reported(client: TestClient, templates: None) -> None:
    manifest = Manifest(datasets=[DatasetEntry(id="temperature_monthly_normal")])

    failed = apply(manifest, _on_app(client), report=lambda _: None)

    assert failed == ["Compute temperature_monthly_normal: the datasets it is computed from are not all there"]


def test_a_failed_ingestion_is_reported_and_the_rest_still_runs(client: TestClient, templates: None) -> None:
    manifest = Manifest(
        datasets=[DatasetEntry(id="no_such_source", start="2020-01"), _MANIFEST.datasets[1]],
    )

    failed = apply(manifest, _on_app(client), report=lambda _: None, poll=0.1)

    assert len(failed) == 1 and failed[0].startswith("Ingest no_such_source from 2020-01")
    assert [item["dataset_id"] for item in client.get("/datasets").json()["items"]] == ["temperature_monthly"]


# Pipelines and access policies need a destination and sign-in the app does not have here, so
# their comparison is checked against a recorded instance.


def _recording(routes: dict[tuple[str, str], Callable[[httpx.Request], httpx.Response]]) -> tuple[Instance, list[str]]:
    calls: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}")
        handler = routes.get((request.method, request.url.path))
        return handler(request) if handler else httpx.Response(404, json={"detail": "not found"})

    return Instance("http://ogs.example", http=httpx.Client(transport=httpx.MockTransport(answer))), calls


_SPEC = PipelineSpec.model_validate(
    {
        "id": "rain-to-dhis2",
        "workflow": {"id": "aggregate_to_dhis2_json", "arguments": {"dataset_id": "rain"}},
        "destination": {"plugin": "dhis2", "settings": {"connection": "main"}},
        "delivery": {"mode": "live"},
    }
)


def _ok(body: Any) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _: httpx.Response(200, json=body)


def test_a_stored_pipeline_this_version_cannot_read_is_reported_and_the_rest_still_runs() -> None:
    other = _SPEC.model_copy(update={"id": "other"})
    instance, calls = _recording(
        {
            ("GET", "/pipelines/rain-to-dhis2"): _ok({"spec": {"delivery": "old shape"}, "revision": 1}),
            ("POST", "/pipelines"): _ok({"approved": True}),
        }
    )

    failed = apply(Manifest(pipelines=[_SPEC, other]), instance, report=lambda _: None)

    assert len(failed) == 1 and failed[0].startswith("Save pipeline rain-to-dhis2")
    assert "POST /pipelines" in calls


def test_export_leaves_a_forecasts_range_open_and_keeps_an_unsynced_datasets_end() -> None:
    def published(dataset_id: str, start: str, end: str) -> dict[str, Any]:
        return {
            "dataset_id": dataset_id,
            "itemType": "coverage",
            "publication": {"status": "published"},
            "extent": {"temporal": {"start": start, "end": end}},
        }

    listing = [published("rain_forecast", "2026-12-01", "2026-12-15"), published("rain", "1990-01", "2026-11")]
    open_policy = {"mode": "unrestricted", "readers": []}
    instance, _ = _recording(
        {
            ("GET", "/process_graphs"): _ok({"processes": []}),
            ("GET", "/datasets"): _ok({"items": listing, "restricted": []}),
            ("GET", "/features"): _ok({"items": []}),
            ("GET", "/datasets/rain_forecast/access"): _ok(open_policy),
            ("GET", "/datasets/rain/access"): _ok(open_policy),
            ("GET", "/data-sources/rain_forecast"): _ok({"ingest": {"direction": "future"}}),
            ("GET", "/data-sources/rain"): _ok({"ingest": {"direction": "past"}}),
            ("GET", "/schedules"): _ok({"schedules": []}),
            ("GET", "/pipelines"): _ok({"items": []}),
        }
    )

    assert export(instance).datasets == [
        DatasetEntry(id="rain_forecast"),
        DatasetEntry(id="rain", start="1990-01", end="2026-11"),
    ]


def test_export_says_so_when_it_cannot_write_its_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from open_geo_service.instance_manifest import export as export_module

    monkeypatch.setattr(export_module, "export", lambda *_, **__: Manifest())

    with pytest.raises(SystemExit) as exited:
        main(["export", "--url", "http://127.0.0.1:1", "-o", str(tmp_path / "missing" / "instance.yaml")])

    assert exited.value.code == 1
    assert "geoservice export:" in capsys.readouterr().err


def test_a_pipeline_is_created_changed_or_left_alone() -> None:
    stored = {"spec": _SPEC.model_dump(mode="json"), "revision": 4, "approved": True}
    instance, calls = _recording({("GET", "/pipelines/rain-to-dhis2"): _ok(stored)})
    assert apply(Manifest(pipelines=[_SPEC]), instance, report=lambda _: None) == []
    assert calls == ["GET /pipelines/rain-to-dhis2"]

    sent: list[Any] = []

    def save(request: httpx.Request) -> httpx.Response:
        sent.append(httpx.Response(200, content=request.content).json())
        return httpx.Response(200, json={"approved": False})

    changed = _SPEC.model_copy(update={"name": "Rain to DHIS2"})
    instance, calls = _recording(
        {("GET", "/pipelines/rain-to-dhis2"): _ok(stored), ("PUT", "/pipelines/rain-to-dhis2"): save}
    )
    lines: list[str] = []
    assert apply(Manifest(pipelines=[changed]), instance, report=lines.append) == []
    assert sent[0]["revision"] == 4 and sent[0]["name"] == "Rain to DHIS2"
    assert "  rain-to-dhis2 is live but delivers nothing until a dry run passes on this instance" in lines

    instance, calls = _recording({("POST", "/pipelines"): save})
    assert apply(Manifest(pipelines=[_SPEC]), instance, report=lambda _: None) == []
    assert calls == ["GET /pipelines/rain-to-dhis2", "POST /pipelines"]


def test_access_is_set_only_where_it_differs() -> None:
    policies = {"open": {"mode": "unrestricted", "readers": []}, "closed": {"mode": "unrestricted", "readers": []}}
    routes: dict[tuple[str, str], Callable[[httpx.Request], httpx.Response]] = {
        ("GET", f"/datasets/{name}/access"): _ok(policy) for name, policy in policies.items()
    }
    routes[("PUT", "/datasets/closed/access")] = _ok({"mode": "restricted", "readers": ["token:moh"]})
    instance, calls = _recording(routes)
    manifest = Manifest.model_validate(
        {"access": {"open": {"mode": "unrestricted"}, "closed": {"mode": "restricted", "readers": ["token:moh"]}}}
    )

    assert apply(manifest, instance, report=lambda _: None) == []

    assert "PUT /datasets/closed/access" in calls and "PUT /datasets/open/access" not in calls


def test_the_manifest_file_round_trips(tmp_path: Path) -> None:
    manifest = _MANIFEST.model_copy(update={"pipelines": [_SPEC], "features": ["districts"]})
    path = tmp_path / "instance.yaml"
    path.write_text(dump(manifest), encoding="utf-8")

    assert read(path) == manifest
    assert "\nversion: 1\n" in path.read_text(encoding="utf-8")
    assert path.read_text(encoding="utf-8").startswith("# Open Geo Service instance manifest")


_ADD = {"add": {"process_id": "add", "arguments": {"x": 1, "y": 2}, "result": True}}


def test_stored_workflows_are_exported_and_stored_again(client: TestClient, tmp_path: Path) -> None:
    instance = _on_app(client)
    assert client.put("/process_graphs/three", json={"summary": "Three", "process_graph": _ADD}).status_code == 200

    listed = {item["id"]: item["stored"] for item in client.get("/process_graphs").json()["processes"]}
    assert listed["three"] is True and listed["climate_normal"] is False
    exported = export(instance)
    assert [record.id for record in exported.workflows] == ["three"]

    # Through the file, onto an instance that no longer has it.
    path = tmp_path / "instance.yaml"
    path.write_text(dump(exported), encoding="utf-8")
    assert client.delete("/process_graphs/three").status_code == 204
    lines: list[str] = []
    assert apply(read(path), instance, report=lines.append) == []
    assert lines == ["Store workflow three"]
    assert client.get("/process_graphs/three").json()["summary"] == "Three"
    again: list[str] = []
    assert apply(read(path), instance, report=again.append) == []
    assert again == ["Nothing to change: the instance matches the manifest."]


def test_a_stored_workflow_that_replaces_a_plugin_workflow_is_put_back(client: TestClient) -> None:
    manifest = Manifest(workflows=[WorkflowRecord(id="climate_normal", process_graph=_ADD)])
    lines: list[str] = []

    assert apply(manifest, _on_app(client), report=lines.append) == []

    assert lines == ["Store workflow climate_normal, in place of the plugin workflow of that id"]
    listed = {item["id"]: item for item in client.get("/process_graphs").json()["processes"]}
    assert listed["climate_normal"]["stored"] is True
    assert listed["climate_normal"]["process_graph"] == _ADD


@pytest.mark.parametrize("text", ["datasets: [{name: x}]\n", "version: 2\n"])
def test_apply_refuses_a_file_that_is_not_a_manifest(
    text: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "instance.yaml"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(SystemExit) as exited:
        main(["apply", str(path), "--url", "http://127.0.0.1:1"])

    assert exited.value.code == 2
    assert "is not a manifest" in capsys.readouterr().err


def test_a_derived_dataset_its_template_has_no_recipe_for_is_reported_as_such(
    client: TestClient, derived_templates: dict[str, str]
) -> None:
    manifest = Manifest(datasets=[DatasetEntry(id=derived_templates["normal"])])

    failed = apply(manifest, _on_app(client), report=lambda _: None)
    assert len(failed) == 1 and "names only its workflow" in failed[0]

    # A dry run says so too, rather than promising an ingest the real run refuses.
    lines: list[str] = []
    failed = apply(manifest, _on_app(client), dry_run=True, report=lines.append)
    assert len(failed) == 1 and "names only its workflow" in failed[0]
    assert not any(line.startswith("Would ingest") for line in lines)


def test_unquoted_periods_are_read_as_written(tmp_path: Path) -> None:
    path = tmp_path / "instance.yaml"
    path.write_text("datasets:\n  - {id: daily, start: 1990-01-01, end: 2026-11-30}\n  - {id: yearly, start: 2015}\n")

    entries = read(path).datasets

    assert [(entry.start, entry.end) for entry in entries] == [("1990-01-01", "2026-11-30"), ("2015", None)]


# What the review of the first version found (PR #754).


def _status(code: int, body: Any = None) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _: httpx.Response(code, json=body if body is not None else {"detail": f"status {code}"})


@pytest.mark.parametrize("access", [_status(503), _ok({"mode": "unknown"})], ids=["refused", "unreadable"])
def test_a_dataset_whose_restriction_could_not_be_set_is_neither_ingested_nor_scheduled(
    access: Callable[[httpx.Request], httpx.Response],
) -> None:
    instance, calls = _recording(
        {
            ("GET", "/datasets/district_rainfall/access"): access,
            ("PUT", "/datasets/district_rainfall/access"): _status(503),
            ("GET", "/datasets"): _ok({"items": [], "restricted": []}),
            ("GET", "/schedules"): _ok({"schedules": []}),
        }
    )
    manifest = Manifest.model_validate(
        {
            "access": {"district_rainfall": {"mode": "restricted", "readers": ["token:moh"]}},
            "datasets": [{"id": "district_rainfall", "start": "2020-01"}],
            "schedules": [{"dataset_id": "district_rainfall", "cron": "0 6 * * *"}],
        }
    )

    failed = apply(manifest, instance, report=lambda _: None)

    assert "POST /ingestions" not in calls and "POST /schedules/sync" not in calls
    assert sum("could not be restricted first" in failure for failure in failed) == 2


def test_a_failed_lookup_fails_its_dataset_and_the_rest_still_runs() -> None:
    instance, calls = _recording(
        {
            ("GET", "/datasets"): _ok({"items": [], "restricted": []}),
            ("GET", "/data-sources/broken"): _status(500),
            ("GET", "/data-sources/fine"): _ok({}),
            ("POST", "/ingestions"): _ok({"status": "completed"}),
            ("GET", "/schedules"): _ok({"schedules": []}),
            ("POST", "/schedules/sync"): _ok({}),
        }
    )
    manifest = Manifest.model_validate(
        {
            "datasets": [{"id": "broken", "start": "2020-01"}, {"id": "fine", "start": "2020-01"}],
            "schedules": [{"dataset_id": "fine", "cron": "0 6 * * *"}],
        }
    )

    failed = apply(manifest, instance, report=lambda _: None)

    assert len(failed) == 1 and failed[0].startswith("Ingest broken")
    assert calls.count("POST /ingestions") == 1 and "POST /schedules/sync" in calls


def test_an_instance_that_cannot_be_reached_is_an_instance_error() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    instance = Instance("http://ogs.example", http=httpx.Client(transport=httpx.MockTransport(refuse)))

    with pytest.raises(InstanceError, match="could not be completed"):
        export(instance)


def test_export_keeps_a_feature_collections_restriction_and_leaves_out_what_cannot_be_recreated() -> None:
    restricted = {"mode": "restricted", "readers": ["token:moh"]}
    open_policy = {"mode": "unrestricted", "readers": []}
    derived = {
        "dataset_id": "job_output",
        "source_dataset_id": "job_output",
        "itemType": "coverage",
        "publication": {"status": "published"},
    }
    instance, _ = _recording(
        {
            ("GET", "/process_graphs"): _ok({"processes": []}),
            ("GET", "/datasets"): _ok({"items": [derived], "restricted": []}),
            ("GET", "/features"): _ok({"items": [{"id": "districts"}]}),
            ("GET", "/datasets/districts/access"): _ok(restricted),
            ("GET", "/datasets/job_output/access"): _ok(open_policy),
            ("GET", "/data-sources/districts"): _ok({"id": "districts"}),
            ("GET", "/data-sources/job_output"): _ok({"recipe": {"workflow": None}}),
            ("GET", "/schedules"): _ok({"schedules": []}),
            ("GET", "/pipelines"): _ok({"items": []}),
        }
    )
    left_out: list[str] = []

    manifest = export(instance, report=left_out.append)

    assert manifest.features == ["districts"]
    assert manifest.access["districts"].readers == ["token:moh"]
    assert manifest.datasets == []
    assert left_out == [
        "Left out job_output: derived, and no recipe here can compute it (its template names no workflow)"
    ]


def test_a_failed_derived_job_says_why_from_its_logs() -> None:
    instance, _ = _recording(
        {
            ("GET", "/jobs/abc"): _ok({"id": "abc", "status": "error"}),
            ("GET", "/jobs/abc/logs"): _ok({"logs": [{"level": "error", "message": "input has no 1991 data"}]}),
        }
    )

    with pytest.raises(InstanceError, match="input has no 1991 data"):
        instance.wait("http://ogs.example/jobs/abc", poll=0)


def test_a_job_whose_status_cannot_be_read_for_a_while_is_still_waited_for() -> None:
    def drop(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    answers = [
        _ok({"status": "running"}),
        _status(502),
        drop,
        _ok({"status": "running"}),
        _ok({"status": "successful"}),
    ]
    checks = iter(answers)
    instance, calls = _recording(
        {
            ("GET", "/datasets"): _ok({"items": [], "restricted": []}),
            ("GET", "/data-sources/rain"): _ok({}),
            ("POST", "/ingestions"): lambda _: httpx.Response(202, headers={"location": "/jobs/abc"}),
            ("GET", "/jobs/abc"): lambda request: next(checks)(request),
        }
    )

    assert apply(Manifest(datasets=[DatasetEntry(id="rain")]), instance, report=lambda _: None, poll=0) == []
    assert calls.count("GET /jobs/abc") == len(answers) and calls.count("POST /ingestions") == 1


def test_a_job_is_given_up_on_when_its_status_stays_unreadable_or_is_refused() -> None:
    instance, calls = _recording({("GET", "/jobs/abc"): _status(502)})
    with pytest.raises(InstanceError, match="may still be running"):
        instance.wait("http://ogs.example/jobs/abc", poll=0.01, patience=0.05)
    assert len(calls) > 1

    instance, calls = _recording({})  # 404: asking again would not help
    with pytest.raises(InstanceError, match="answered 404"):
        instance.wait("http://ogs.example/jobs/abc", poll=0)
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("environment", "address"),
    [
        ({}, "http://127.0.0.1:9000"),
        ({"PORT": "8080", "ROOT_PATH": "/geo"}, "http://127.0.0.1:8080"),
        ({"GEOSERVICE_BASE_URL": "https://ogs.example", "ROOT_PATH": "/geo"}, "https://ogs.example/geo"),
        ({"GEOSERVICE_BASE_URL": "https://ogs.example/nepal/", "ROOT_PATH": "/geo"}, "https://ogs.example/nepal"),
    ],
)
def test_apply_names_the_instance_it_changes_first(
    environment: dict[str, str],
    address: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("PORT", raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    path = tmp_path / "instance.yaml"
    path.write_text("version: 1\n", encoding="utf-8")  # empty, so nothing is requested

    with pytest.raises(SystemExit) as exited:
        main(["apply", str(path)])

    assert exited.value.code == 0
    assert capsys.readouterr().out.splitlines()[0] == f"Applying {path} to {address}"


@pytest.mark.parametrize("require_for_read", [False, True])
def test_export_warns_when_the_instance_needs_sign_in_for_every_read(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, require_for_read: bool
) -> None:
    _turn_on(monkeypatch, require_for_read=require_for_read)
    lines: list[str] = []

    export(_on_app(client, token=OPERATOR_SECRET), report=lines.append)

    assert [line for line in lines if "authentication.require_for_read" in line] == lines
    assert len(lines) == (1 if require_for_read else 0)
