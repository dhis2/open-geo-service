import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.staticfiles import StaticFiles

from open_geo_service.system import app as app_files

from .conftest import MountedClientFactory


def test_the_web_app_is_served_under_app_and_the_api_answers_json_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mounted_client_factory: MountedClientFactory
) -> None:
    """The API never depends on the app: unbuilt, a page says how to build it and nothing else changes."""
    monkeypatch.setattr(app_files, "APP_DIR", tmp_path)
    monkeypatch.setattr(app_files, "_files", StaticFiles(directory=tmp_path))
    client = mounted_client_factory("/geoservice")
    browser = {"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}

    unbuilt = client.get("/app/datasets", headers=browser)
    assert unbuilt.status_code == 503 and "make build-app" in unbuilt.text

    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text('<html><head></head><script src="./assets/app.js"></script></html>')
    (tmp_path / "assets" / "app.js").write_text("app")
    # The instance's address opens the app; `/app` gains the slash its relative files need.
    for address, target in (("/", "/geoservice/app/"), ("/app", "/geoservice/app/")):
        moved = client.get(address, headers=browser, follow_redirects=False)
        assert moved.status_code == 307 and moved.headers["location"] == target, address
    page = client.get("/app/", headers=browser).text
    assert "./assets/app.js" in page and '<base href="/geoservice/app/">' in page
    assert '<meta name="geoservice-mount" content="/geoservice">' in page
    assert '<meta name="geoservice-app-base" content="/geoservice/app">' in page
    assert client.get("/app/assets/app.js").text == "app"
    # Any address under /app/ outside the build's files is a page, a dotted id too; a missing file is a 404.
    assert "./assets/app.js" in client.get("/app/data-sources/chirps3_precipitation_daily").text
    assert "./assets/app.js" in client.get("/app/workflows/rain.v2").text
    assert client.get("/app/assets/missing.js").status_code == 404
    assert client.get("/app/missing.md").status_code == 404
    # The API answers a browser with the same JSON as any client.
    for address in ("/datasets", "/data-sources", "/processes/load_collection", "/schedules", "/pipelines"):
        response = client.get(address, headers=browser)
        assert response.headers["content-type"].startswith("application/json"), address
    for page_only in ("/api", "/workflows", "/pipelines/new/edit"):
        assert client.get(page_only, headers=browser).status_code == 404, page_only


def test_the_web_apps_copy_of_the_openapi_document_is_current(client: TestClient) -> None:
    """The web app's types are generated from `app/openapi.json`, so a route change must update it."""
    committed = json.loads((Path(__file__).parent.parent / "app" / "openapi.json").read_text())
    assert committed == client.get("/openapi.json").json(), "run `make app-api-types` and commit the result"


def test_the_map_viewers_former_address_leads_to_the_app(mounted_client_factory: MountedClientFactory) -> None:
    """Links to `/map?dataset=<id>` made before the map moved into the web interface still open it."""
    client = mounted_client_factory("/geoservice")

    moved = client.get("/map", params={"dataset": "chirps3_precipitation_daily"}, follow_redirects=False)
    assert moved.status_code == 307
    assert moved.headers["location"] == "/geoservice/app/map?dataset=chirps3_precipitation_daily"
    assert client.get("/map", follow_redirects=False).headers["location"] == "/geoservice/app/map"
