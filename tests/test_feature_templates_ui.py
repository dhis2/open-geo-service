"""Feature collection templates in the data source API, and fetching them.

Driven through the HTTP surface the web app and a client use: the template listing and detail
routes and `POST /features/{id}/refresh`. A fake provider stands in for Overture or DHIS2 so
nothing leaves the machine.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from open_geo_service import config as api_config
from open_geo_service import storage
from open_geo_service.features import providers as feature_providers
from open_geo_service.features import templates as feature_templates
from open_geo_service.ingestions import services as ingestion_services
from open_geo_service.storage import layout
from tests.conftest import MountedClientFactory, store_records
from tests.test_openeo_vector_collections import _raster_record  # pyright: ignore[reportPrivateUsage]

TEMPLATES = """
- id: demo_regions
  name: Demo regions
  description: Regions for the tests.
  license: ODbL-1.0
  attribution: © Demo contributors
  id_property: code
  source_url: https://example.org/source
  provider: fake
  params:
    release: 2026-09-23.0
    filters:
      subtype: region
- id: orphan_regions
  name: Orphan regions
  id_property: code
  source_url: https://example.org/source
  provider: missing
"""


def _fake_provider(**_: Any) -> dict[str, Any]:
    ring = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0], [0.0, 0.0]]
    return {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"code": "R1"}, "geometry": {"type": "Polygon", "coordinates": [ring]}}
        ],
    }


@pytest.fixture(autouse=True)
def _feature_instance(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    configs = tmp_path / "feature_templates"
    configs.mkdir()
    (configs / "demo.yaml").write_text(TEMPLATES, encoding="utf-8")
    monkeypatch.setattr(feature_templates, "CONFIGS_DIR", configs)
    feature_templates.reset_feature_template_caches()
    # `get_feature_provider` goes through `load_feature_providers`, so this covers both.
    monkeypatch.setattr(feature_providers, "load_feature_providers", lambda: {"fake": _fake_provider})
    monkeypatch.setattr(api_config, "get_data_root", lambda: tmp_path / "data")


def _collection_ids(client: TestClient) -> set[str]:
    return {item["id"] for item in client.get("/features").json()["items"]}


# --- listing -------------------------------------------------------------------------------


def test_the_template_listing_includes_feature_templates_marked_by_kind(client: TestClient) -> None:
    listed = {t["id"]: t for t in client.get("/data-sources").json()}

    assert listed["demo_regions"]["itemType"] == "feature"
    assert listed["demo_regions"]["ingestable"] is True
    assert listed["orphan_regions"]["ingestable"] is False  # names no provider this instance has
    rasters = [t for t in listed.values() if t["itemType"] == "coverage"]
    assert rasters, "raster templates are still listed"


def test_a_feature_template_is_fetchable_by_id_and_reports_whether_it_was_fetched(client: TestClient) -> None:
    before = client.get("/data-sources/demo_regions")
    assert before.status_code == 200
    assert before.json()["itemType"] == "feature" and before.json()["has_data"] is False
    assert before.json()["license"]["obligations"] == ["attribution", "share-alike"]
    assert before.json()["params"]["release"] == "2026-09-23.0"
    assert "ingest" not in before.json(), "a collection is fetched whole, without a date range"

    client.post("/features/demo_regions/refresh")

    assert client.get("/data-sources/demo_regions").json()["has_data"] is True


def test_fetching_is_refused_on_a_reader_and_under_an_id_a_raster_holds(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    store_records([_raster_record("demo_regions")])
    for prefer in ({}, {"Prefer": "respond-async"}):
        response = client.post("/features/demo_regions/refresh", headers=prefer)
        assert response.status_code == 409, response.text
        assert "held by a raster dataset" in response.json()["detail"]
    assert storage.scan(layout.dataset_dir(layout.Kind.VECTOR, "demo_regions")) == []

    monkeypatch.setattr(api_config, "is_reader", lambda: True)
    assert client.post("/features/demo_regions/refresh").status_code == 503


def test_a_provider_refusal_reaches_the_caller_with_its_message(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Overture no longer publishing the pinned release is a 502 saying so, not a bare 500 (CLIM-2273)."""
    from open_geo_service.plugins.vectors import overture

    monkeypatch.setattr(feature_providers, "load_feature_providers", lambda: {"fake": overture.overture_features})
    child = {"rel": "child", "href": "https://stac.overturemaps.org/2026-11-18.0/catalog.json"}
    monkeypatch.setattr(overture, "_catalog", lambda: {"latest": "2026-11-18.0", "links": [child]})

    response = client.post("/features/demo_regions/refresh")

    assert response.status_code == 502
    assert response.json()["detail"].startswith("Overture release '2026-09-23.0' is no longer published")


# --- fetching ------------------------------------------------------------------------------


def test_refresh_fetches_the_collection_synchronously_and_announces_only_a_new_version(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_geo_service.features.services import registered_collections
    from open_geo_service.jobs.events import read_event_log

    earlier = {event.event_id for event in read_event_log().events}

    def updates() -> list[tuple[str, str]]:
        """This test's updates: the job store outlives a test."""
        events = [event for event in read_event_log().events if event.event_id not in earlier]
        return [(event.data["dataset_id"], event.data["action"]) for event in events]

    response = client.post("/features/demo_regions/refresh")

    assert response.status_code == 200
    assert response.json()["id"] == "demo_regions"
    assert "demo_regions" in _collection_ids(client)
    assert updates() == [("demo_regions", "refresh")]
    version = registered_collections()["demo_regions"].created_at

    # The same boundaries again: the same version, and nothing for pipelines to rerun.
    assert client.post("/features/demo_regions/refresh").status_code == 200
    assert registered_collections()["demo_regions"].created_at == version
    assert updates() == [("demo_regions", "refresh")]
    # Unless an earlier attempt of the same job committed the version and died before its event
    # was kept: a record names the file it wrote, so the event is owed, without asking the
    # provider again (here it is down). A file no record names was never committed: the job
    # refreshes as any other, and the same boundaries announce nothing.
    from open_geo_service.features.refresh_jobs import execute_feature_refresh

    def down(**_: Any) -> dict[str, Any]:
        raise ConnectionError("provider down")

    committed = {"feature_version_planned": {"file": str(registered_collections()["demo_regions"].path)}}
    with monkeypatch.context() as patched:
        patched.setattr(feature_providers, "load_feature_providers", lambda: {"fake": down})
        recovered = execute_feature_refresh(collection_id="demo_regions", load_cursor=lambda: committed)
    assert [event.data["action"] for event in recovered.events] == ["refresh"]
    unregistered = Path(str(registered_collections()["demo_regions"].path)).with_name("never-registered.parquet")
    uncommitted = {"feature_version_planned": {"file": str(unregistered)}}
    assert execute_feature_refresh(collection_id="demo_regions", load_cursor=lambda: uncommitted).events == []
    assert registered_collections()["demo_regions"].created_at == version

    def moved(**_: Any) -> dict[str, Any]:
        collection = _fake_provider()
        collection["features"][0]["geometry"]["coordinates"][0][2] = [1.0, 2.0]
        return collection

    # An attempt whose registration failed: the earlier record is restored, listing the attempt's
    # file as replaced for readers that resolved it. That is no commit, so nothing is owed.
    def refused(**_: Any) -> Any:
        raise RuntimeError("registration failed")

    saved: list[dict[str, Any]] = []
    with monkeypatch.context() as patched:
        patched.setattr(feature_providers, "load_feature_providers", lambda: {"fake": moved})
        patched.setattr(ingestion_services, "create_feature_artifact", refused)
        with pytest.raises(RuntimeError):
            execute_feature_refresh(collection_id="demo_regions", save_cursor=saved.append)
    rolled_back = saved[-1]
    assert registered_collections()["demo_regions"].created_at == version
    assert execute_feature_refresh(collection_id="demo_regions", load_cursor=lambda: rolled_back).events == []

    monkeypatch.setattr(feature_providers, "load_feature_providers", lambda: {"fake": moved})
    assert client.post("/features/demo_regions/refresh").status_code == 200
    assert registered_collections()["demo_regions"].created_at > version
    assert updates() == [("demo_regions", "refresh")] * 2

    # A record from before checksums were recorded is written once more, though nothing changed.
    stored = registered_collections()["demo_regions"]
    assert stored.features is not None and stored.features.data_checksum is not None
    old = stored.model_copy(update={"features": stored.features.model_copy(update={"data_checksum": None})})
    ingestion_services._mutate_records(
        lambda records: records.__setitem__(
            slice(None), [old if r.artifact_id == old.artifact_id else r for r in records]
        )
    )
    assert client.post("/features/demo_regions/refresh").status_code == 200
    rewritten = registered_collections()["demo_regions"].features
    assert rewritten is not None and rewritten.data_checksum is not None


def test_refresh_can_run_as_a_background_job(client: TestClient, mounted_client_factory: MountedClientFactory) -> None:
    mounted = mounted_client_factory("/geoservice").post(
        "/features/demo_regions/refresh", headers={"Prefer": "respond-async"}
    )
    assert mounted.headers["Location"].startswith("/geoservice/ingestions/jobs/")
    assert mounted.json()["href"] == mounted.headers["Location"]
    response = client.post("/features/demo_regions/refresh", headers={"Prefer": "respond-async"})

    assert response.status_code == 202
    location = response.headers["Location"]
    assert location.startswith("/ingestions/jobs/")
    status = "accepted"
    for _ in range(100):
        status = client.get(location).json()["status"]
        if status not in ("accepted", "queued", "running"):
            break
        time.sleep(0.05)
    assert status in ("successful", "completed", "finished")
    assert "demo_regions" in _collection_ids(client)


def test_refresh_refuses_before_queueing_an_unknown_or_unfetchable_template(client: TestClient) -> None:
    assert client.post("/features/nowhere/refresh").status_code == 404
    assert client.post("/features/orphan_regions/refresh", headers={"Prefer": "respond-async"}).status_code == 400


# --- review follow-ups ---------------------------------------------------------------------


def test_an_id_declared_in_both_registries_is_listed_once_and_cannot_be_fetched_as_features(
    client: TestClient, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    raster_id = next(t["id"] for t in client.get("/data-sources").json() if t["itemType"] == "coverage")
    (tmp_path / "feature_templates" / "clash.yaml").write_text(
        f"- id: {raster_id}\n  name: Clash\n  id_property: code\n  provider: fake\n"
        "  source_url: https://example.org/source\n",
        encoding="utf-8",
    )
    feature_templates.reset_feature_template_caches()

    listed = [t for t in client.get("/data-sources").json() if t["id"] == raster_id]

    assert [t["itemType"] for t in listed] == ["coverage"]
    assert any(raster_id in record.getMessage() for record in caplog.records)
    assert client.post(f"/features/{raster_id}/refresh").status_code == 409


def test_a_listing_loads_the_provider_registry_once(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def counting() -> dict[str, Any]:
        calls.append(1)
        return {"fake": _fake_provider}

    monkeypatch.setattr(feature_providers, "load_feature_providers", counting)

    client.get("/data-sources")
    assert len(calls) == 1
