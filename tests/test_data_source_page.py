"""The data source JSON the web app's data source page reads, and the ingest form it offers (CLIM-940).

A data source shares its URL with the web app's page: `GET /data-sources/{id}` answers JSON by
default and the page to a browser, on the same terms as `/datasets/{id}`.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient

from open_geo_service.data_registry import routes as data_registry_routes
from open_geo_service.ingestions.ingest_range import ingest_defaults, period_value

# What a browser sends: `text/html` ahead of anything else.
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"


def _ingestable(template_id: str, **fields: Any) -> dict[str, Any]:
    return {"id": template_id, "name": template_id, "ingestion": {"plugin": "some.Plugin"}, **fields}


TODAY = date(2026, 9, 17)


class _FrozenDate(date):
    """`date` with today pinned, so a prefilled value is the same on every run."""

    @classmethod
    def today(cls) -> date:
        return TODAY


@pytest.mark.parametrize(
    ("direction", "extents", "expected"),
    [
        (None, {}, {"start": "2025-09-17", "end": "2026-09-17", "start_required": True}),
        ("future", {}, {"start": "", "end": "", "start_required": False}),
        ("spanning", {"temporal": {"end": "2030"}}, {"start": "2025-09-17", "end": "2030", "start_required": True}),
    ],
)
def test_the_ingest_form_is_prefilled_for_the_direction_of_the_source(
    direction: str | None, extents: dict[str, Any], expected: dict[str, Any]
) -> None:
    template = _ingestable(
        "src", period_type="daily", extents=extents, **({"temporal_direction": direction} if direction else {})
    )

    defaults = ingest_defaults(template, TODAY)

    assert {key: defaults[key] for key in expected} == expected


def test_the_ingest_form_prefills_dates_in_the_format_it_states(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The field takes a period identifier, so a monthly source must not be prefilled with a day.

    The date is frozen rather than derived from today: computing the expected value with
    `replace(year=...)` raises on 29 February, so the test failed on the one day of the year
    whose handling it was meant to cover.
    """
    monkeypatch.setattr(data_registry_routes, "date", _FrozenDate)

    body = client.get("/data-sources/era5land_temperature_monthly").json()

    assert body["ingest"]["start"] == "2025-09"
    assert body["ingest"]["format_hint"] == "YYYY-MM"
    # A licence declared by name, without an SPDX identifier, is labelled by that name.
    assert body["license"]["label"] == "Licence to Use Copernicus Products"


@pytest.mark.parametrize(
    ("today", "expected_start"),
    [
        (date(2026, 3, 31), "2025-03-31"),
        (date(2026, 12, 31), "2025-12-31"),
        (date(2026, 1, 29), "2025-01-29"),
        # The one date the previous year does not have.
        (date(2024, 2, 29), "2023-02-28"),
    ],
)
def test_the_default_start_keeps_the_day_except_where_it_cannot(today: date, expected_start: str) -> None:
    """Clamping every date to the 28th moved the default back by up to three days a month.

    For a daily or dekadal source those are real extra periods to fetch, so only 29 February —
    which the previous year genuinely lacks — falls back.
    """
    assert ingest_defaults(_ingestable("chirps_daily", period_type="daily"), today)["start"] == expected_start


@pytest.mark.parametrize(
    ("value", "period", "expected"),
    [
        ("2026-09-17", "yearly", "2026"),
        ("2026-09-17", "monthly", "2026-09"),
        ("2026-09-17", "daily", "2026-09-17"),
        ("2026-09-17", "hourly", "2026-09-17T00"),
        # Not a prefix of the date it falls in, which is why trimming the string was wrong.
        ("2026-09-17", "weekly", "2026-W38"),
        ("2026-09-17", "dekadal", "2026-09-11"),
        ("2026-09-17", "climatology", "2026-09-17"),
        ("", "monthly", ""),
        ("2030", "monthly", "2030"),
    ],
)
def test_a_prefilled_date_becomes_the_sources_own_period(value: str, period: str, expected: str) -> None:
    assert period_value(value, period) == expected


def test_syncing_an_unknown_dataset_is_refused(client: TestClient) -> None:
    response = client.post("/sync/not_a_dataset", json={})

    assert response.status_code == 404, response.text


def test_the_template_list_answers_every_template(client: TestClient, derived_templates: dict[str, str]) -> None:
    """The JSON lists every template and flags `ingestable`; a workflow output is listed too."""
    listing = client.get("/data-sources")

    assert listing.headers["content-type"].startswith("application/json")
    ids = {template["id"] for template in listing.json()}
    assert {"chirps3_precipitation_daily", derived_templates["normal"]} <= ids


@pytest.mark.parametrize("collection", ["/datasets", "/data-sources", "/processes"])
def test_the_trailing_slash_form_redirects_to_the_canonical_path(client: TestClient, collection: str) -> None:
    """Stated, because a client that does not follow redirects sees only an empty 307.

    Each of these collections is registered at the slashless path, so `/data-sources/`
    answers 307 rather than the listing. That is ordinary FastAPI behaviour and the same for
    all three, but it changed for `/data-sources` when its page moved onto the JSON's URL,
    and it broke an instance health check calling `curl -sf` with the old trailing slash.

    The redirect is what broke it, not `-f`: a 307 carries no body, and curl does not follow
    one without `-L`, so the check read an empty response and failed parsing it. `-f` never
    came into it — it acts on 4xx and 5xx, and leaves a 307 reporting success. Worth being
    exact about, because the obvious reading sends the next person after the wrong flag.
    """
    redirect = client.get(f"{collection}/?q=1", follow_redirects=False)

    assert redirect.status_code == 307
    # A path, not a URL: it keeps the scheme and host the client used (CLIM-1975).
    assert redirect.headers["location"] == f"{collection}?q=1"
    assert client.get(f"{collection}/").status_code == 200, "and it still resolves when followed"


@pytest.mark.parametrize("path", ["/dataset-templates", "/dataset-templates/chirps3_precipitation_daily"])
def test_the_old_dataset_templates_paths_are_gone(client: TestClient, path: str) -> None:
    """Renamed to /data-sources outright (CLIM-1133): no alias, and no redirect to follow."""
    for headers in ({}, {"Accept": BROWSER_ACCEPT}):
        response = client.get(path, headers=headers, follow_redirects=False)

        assert response.status_code == 404, (path, headers)


def test_an_unknown_template_is_a_404(client: TestClient) -> None:
    assert client.get("/data-sources/does_not_exist").status_code == 404


def test_a_workflow_output_without_a_recipe_is_described_but_not_ingestable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, derived_templates: dict[str, str]
) -> None:
    """It names only its workflow, or none when an openEO job wrote its template, so its page has nothing to run."""
    from open_geo_service.data_registry.services import datasets

    # As an openEO job writes it when it publishes a dataset with `save_result`.
    saved = {"id": "rain_hotspots", "name": "Rain hotspots", "variable": "precip", "sync": {"kind": "static"}}
    templates = datasets.list_datasets()
    monkeypatch.setattr(datasets, "list_datasets", lambda: [*templates, saved])

    for template_id, recipe in [
        (derived_templates["normal"], {"workflow": "climate_normal", "registered": True}),
        ("rain_hotspots", {"workflow": None, "registered": False}),
    ]:
        listed = client.get(f"/data-sources/{template_id}")
        assert listed.status_code == 200
        assert listed.json()["ingestable"] is False
        assert listed.json()["recipe"] == recipe
        assert "ingest" not in listed.json()


def test_a_derived_source_answers_its_recipe_and_what_it_cannot_load_yet(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, derived_templates: dict[str, str]
) -> None:
    """What its page shows, and the inputs `POST /ingestions` would refuse it for (CLIM-2072)."""
    from types import SimpleNamespace

    from open_geo_service.ingestions import services as ingestion_services

    observed, normal, anomaly = (
        "chirps3_precipitation_monthly",
        derived_templates["normal"],
        derived_templates["anomaly"],
    )
    published: dict[str, Any] = {}
    held: dict[str, Any] = {}
    tables: dict[str, Any] = {}
    # Each input is looked up on its own, so a dataset's storage is never read for another's recipe.
    monkeypatch.setattr(ingestion_services, "openeo_collection_artifact", published.get)
    monkeypatch.setattr(ingestion_services, "published_table_artifact", tables.get)
    monkeypatch.setattr(ingestion_services, "dataset_artifacts", lambda i: held.get(i, []))

    def recipe() -> dict[str, Any]:
        source = client.get(f"/data-sources/{anomaly}").json()
        assert source["ingestable"] is True and "ingest" not in source
        return source["recipe"]

    waiting = recipe()
    assert waiting["workflow"] == "climate_anomaly" and waiting["input"] == observed
    assert waiting["reads"] == [observed, normal]
    assert waiting["missing"] == {"absent": [observed, normal], "drafts": []}
    values = {p["name"]: (p["value"], p["source"]) for p in waiting["parameters"]}
    assert values["observed_dataset_id"] == (observed, "recipe") and values["variable"] == ("precip", "recipe")
    assert values["temporal_extent"] == (None, "input")  # every run covers the input's whole range
    assert values["method"] == ("absolute", "default")
    assert "output_dataset_id" not in values

    def status() -> str:
        """`status` on the list, for every derived data source, and nothing on a fetched one; the same on its page."""
        listed = {s["id"]: s for s in client.get("/data-sources").json()}
        assert "status" not in listed[observed]
        assert listed[normal]["status"] == "missing_recipe"  # its template names only its workflow
        assert client.get(f"/data-sources/{anomaly}").json()["status"] == listed[anomaly]["status"]
        return listed[anomaly]["status"]

    assert status() == "waiting_for_input"
    held[observed] = [SimpleNamespace()]  # a draft: held, but not what a workflow loads
    assert recipe()["missing"] == {"absent": [normal], "drafts": [observed]}
    published.update({observed: SimpleNamespace(), normal: SimpleNamespace()})
    assert recipe()["missing"] == {"absent": [], "drafts": []}
    assert status() == "ready"

    # The inputs are what the workflow loads, not only what the recipe passes: here a raster named
    # by a parameter default, and a table named in the graph itself, each loadable by its own rule.
    # The observed dataset is no longer loaded, but it still gives each run its range.
    from open_geo_service.openeo import workflows

    workflow = workflows.get_workflow("climate_anomaly")
    assert workflow is not None
    extended = workflow.model_copy(
        update={
            "parameters": [*workflow.parameters, {"name": "mask_id", "schema": {"type": "string"}, "default": "mask"}],
            "process_graph": {
                **workflow.process_graph,
                "observed": {"process_id": "load_collection", "arguments": {"id": {"from_parameter": "mask_id"}}},
                "cases": {"process_id": "load_table", "arguments": {"id": "cases", "geometries": None}},
            },
        }
    )
    real = workflows.get_workflow
    monkeypatch.setattr(workflows, "get_workflow", lambda i: extended if i == "climate_anomaly" else real(i))
    assert recipe()["reads"] == [observed, "mask", normal, "cases"]
    held["cases"] = [SimpleNamespace()]  # a draft table: `load_table` reads only a published one
    assert recipe()["missing"] == {"absent": ["mask"], "drafts": ["cases"]}
    assert status() == "waiting_for_input"
    published["mask"], tables["cases"] = SimpleNamespace(), SimpleNamespace()
    assert status() == "ready"
    del published[observed]
    assert recipe()["missing"] == {"absent": [], "drafts": [observed]}

    # A workflow that can no longer run the recipe, as `POST /ingestions` refuses it: one source is
    # marked, with the reason on its page, and the others list as before.
    looping = extended.model_copy(
        update={"id": "helper", "process_graph": {"self": {"process_id": "helper", "arguments": {}, "result": True}}}
    )
    calls_helper = {**extended.process_graph, "step": {"process_id": "helper", "arguments": {}}}
    saving = extended.process_graph["save"]["arguments"]["options"]
    edited = {
        "loop": (extended.model_copy(update={"process_graph": calls_helper}), "calls itself"),
        "draft": (_saving_with(extended, {**saving, "publish": False}), "does not publish"),
        "options not an object": (_saving_with(extended, list(saving.items())), "does not publish"),
    }
    for broken, reason in edited.values():
        workflows_by_id = {"climate_anomaly": broken, "helper": looping}
        monkeypatch.setattr(workflows, "get_workflow", lambda i, w=workflows_by_id: w.get(i) or real(i))
        shown = recipe()
        assert reason in shown["problem"] and shown["missing"] == {"absent": [], "drafts": []}
        assert status() == "invalid_workflow"


def _saving_with(workflow: Any, options: Any) -> Any:
    """``workflow`` with its result saved with ``options``, as an edit through `PUT /process_graphs` may leave it."""
    save = workflow.process_graph["save"]
    graph = {**workflow.process_graph, "save": {**save, "arguments": {**save["arguments"], "options": options}}}
    return workflow.model_copy(update={"process_graph": graph})
