import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.staticfiles import StaticFiles

from open_geo_service.openeo import editor_page
from open_geo_service.system import app as app_files
from open_geo_service.system import templates as system_templates

from .conftest import MountedClientFactory


def test_the_shared_navigation_marks_the_current_page_and_carries_the_mount() -> None:
    nav = str(system_templates.page_nav("/geoservice", "map"))

    assert 'href="/geoservice/map"' in nav, "every link resolves under the mount prefix"
    assert 'aria-current="page"' in nav
    # The openEO editor is an application of its own, so it opens in a new tab and is set apart.
    assert 'target="_blank" rel="noopener"' in nav
    assert '<li class="gap">' in nav


def test_the_navigation_links_only_where_this_instance_serves_a_page() -> None:
    """The rail grows as the pages it names arrive; a link to a 404 is worse than no link."""
    nav = str(system_templates.page_nav("", "map"))

    for path in ('href="/map"', 'href="/openeo/"'):
        assert path in nav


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
    # Any address under /app/ that names no file is one of its pages; a missing file is still missing.
    assert "./assets/app.js" in client.get("/app/data-sources/chirps3_precipitation_daily").text
    assert client.get("/app/assets/missing.js").status_code == 404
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


def test_the_openeo_editor_is_served_by_the_instance_and_connected_to_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mounted_client_factory: MountedClientFactory
) -> None:
    """The editor's files come from the instance, under its mount prefix, with no other site involved.

    A stand-in build, as `openeo-editor/build.sh` lays one out: what the build puts in it is the
    build's own concern.
    """
    monkeypatch.setattr(editor_page, "EDITOR_DIR", tmp_path)
    monkeypatch.setattr(editor_page, "_files", StaticFiles(directory=tmp_path))
    client = mounted_client_factory("/geoservice")

    moved = client.get("/openeo?discover=1", follow_redirects=False)
    assert moved.status_code == 307
    assert moved.headers["location"] == "/geoservice/openeo/?discover=1", "relative files resolve under the slash"

    unbuilt = client.get("/openeo/")
    assert unbuilt.status_code == 503 and "make build-openeo-editor" in unbuilt.text
    (tmp_path / "js").mkdir()
    (tmp_path / "index.html").write_text('<html><head><script src="./instance.js"></script></head></html>')
    (tmp_path / "js" / "app.1234.js").write_text("editor")

    page = client.get("/openeo/")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert client.get("/openeo/js/app.1234.js").text == "editor"

    settings = client.get("/openeo/instance.js")
    assert settings.headers["content-type"].startswith("text/javascript")
    values = json.loads(settings.text.removeprefix("window.geoserviceEditor = ").rstrip(";\n"))
    assert values["serverUrl"] == "http://testserver/geoservice"
    # The test instance's extent, Sierra Leone: its centre as latitude and longitude, and the whole country.
    assert values["mapLocation"] == pytest.approx([8.45, -11.8])
    assert values["mapZoom"] == 6
    # With authentication off there is no one to sign in, so the editor skips its sign-in.
    assert values["skipLogin"] is True and values["authentication"] is False and values["credential"] == "local"

    assert client.get("/openeo/missing.js").status_code == 404


def test_the_map_viewer_wears_the_shared_chrome(client: TestClient) -> None:
    response = client.get("/map")

    assert response.status_code == 200
    assert '<svg class="logo"' in response.text, "the mark is inline, so the page needs no asset"
    assert 'class="rail"' in response.text
    # The stylesheet is inlined rather than linked: the page must work with no outside request.
    assert "--theme-primary600" in response.text
    assert "{{" not in response.text, "no unrendered placeholder reaches the browser"


def test_the_header_is_a_way_back_to_the_landing_page(client: TestClient) -> None:
    """The mark and the instance name link home, as the title did before the header was shared."""
    body = client.get("/map").text

    assert '<a class="home" href="/app/">' in body
    assert body.index('<a class="home"') < body.index('<svg class="logo"'), "the mark is inside the link"


def test_the_map_viewer_opens_framed_on_the_instance_extent(client: TestClient) -> None:
    """The extent is read *before* the map is built, so the view never starts global.

    Fitting after construction showed a world view that then moved — which reads as the map
    wandering off while a dataset is already being requested.
    """
    body = client.get("/map").text

    assert "const bounds = await extentBounds();" in body
    assert "...(bounds ? { bounds } : { center: [20, 20], zoom: 1.5 })" in body
    # No animation: the opening view is the destination, not somewhere to travel to.
    assert "animate: false" in body
    assert "fitToExtent" not in body, "the post-build fit is what this replaces"


def test_the_map_viewer_reads_and_writes_the_dataset_in_the_address(client: TestClient) -> None:
    """`/map?dataset=<id>` opens on one dataset, and choosing one writes the parameter back."""
    body = client.get("/map", params={"dataset": "chirps3_precipitation_daily"}).text

    assert 'new URLSearchParams(window.location.search).get("dataset")' in body
    assert 'url.searchParams.set("dataset", id)' in body
    # Each option carries its collection id, which is what a deep link names.
    assert "opt.dataset.id = col.id;" in body


def test_the_map_panel_links_to_the_dataset_page(client: TestClient) -> None:
    """The other half of the round trip: the dataset page links to the map, and the map back."""
    body = client.get("/map").text

    assert 'id="dataset-link"' in body
    assert "datasetLink.href = `/app/datasets/${encodeURIComponent(id)}`" in body


def test_an_unpublished_dataset_in_the_address_is_reported_not_ignored(client: TestClient) -> None:
    body = client.get("/map").text

    assert "is not published, so it cannot be shown on the map" in body


def test_the_map_viewer_lists_vector_datasets_and_draws_their_tiles(client: TestClient) -> None:
    """Published vector datasets are drawn with the style their STAC `style` asset names."""
    body = client.get("/map").text

    assert 'import { Protocol as PMTilesProtocol } from "https://esm.sh/pmtiles@' in body
    assert "parquetReadObjects" not in body
    # Listed from /collections like the rasters, so the same publication gate applies to both.
    assert 'fetch("/datasets"' not in body
    assert "publication?.status" not in body
    assert 'if (collection.assets?.data?.type === "application/vnd.apache.parquet") {' in body
    assert "const styleHref = collection.assets?.style?.href;" in body
    # The style's source carries the attribution; vectors have no units.
    assert "fetch(`/features/${encodeURIComponent(collection.id)}`)" in body
    assert "for (const [id, source] of Object.entries(style.sources)) map.addSource(id, source);" in body
    assert 'metaSource.textContent = providers.join(", ") || "—";' in body
    assert "showUnits(null);" in body
    assert 'map.on("click", id, showFeatureName);' in body


def test_the_map_viewer_draws_each_class_in_its_own_colour(client: TestClient) -> None:
    """A dataset with STAC classes gets one colormap entry per code and a legend of labels."""
    body = client.get("/map").text

    assert 'const classes = icechunk["classification:classes"] ?? [];' in body
    assert "c.color_hint ? `#${c.color_hint}` : CLASS_PALETTE[i % CLASS_PALETTE.length]" in body
    assert "return { cm, clim: [lo - 0.5, hi + 0.5] };" in body
    assert "if (classes.length) updateClassLegend(classes, colors);" in body


def test_the_map_viewer_reads_a_raster_from_its_icechunk_repository(client: TestClient) -> None:
    """The browser reads the repository's files itself; `/zarr` is left to GDAL clients (CLIM-1580)."""
    body = client.get("/map").text

    assert "const icechunk = collection.assets?.icechunk;" in body
    assert 'await IcechunkStore.open(icechunk.href, { branch: "main" })' in body
    assert "assets?.zarr" not in body and "source: zarr.href" not in body


def test_the_map_viewer_draws_the_colours_the_server_resolved(client: TestClient) -> None:
    """chroma-js knows fewer colormaps than matplotlib, so a name it lacked silently drew viridis."""
    body = client.get("/map").text

    assert "Object.values(renders.colormap)" in body
    assert "colormap_name" not in body


def test_a_selection_made_while_tiles_load_still_runs(client: TestClient) -> None:
    """`isStyleLoaded()` is false while basemap tiles load, long after `load` fired once."""
    body = client.get("/map").text

    assert "if (!map || mapUnavailable || mapLoaded) {" in body
    assert "mapLoaded = true;" in body
    assert "isStyleLoaded()" not in body.split("function whenMapReady")[1].split("}")[0]


def test_a_dataset_missing_from_the_catalogue_is_explained_by_its_record(client: TestClient) -> None:
    """The page asks the dataset's own record why it is missing: unpublished, or not there at all."""
    body = client.get("/map").text

    assert "fetch(`/datasets/${encodeURIComponent(requested)}`" in body
    # Published vector datasets are listed now (CLIM-1234), so none is turned away as a vector.
    assert "shows raster datasets only" not in body
    assert "} else if (!hasStacCollection(record)) {" in body
    # Only a 404 means the dataset does not exist; any other failure says nothing about it.
    assert "res.status === 404" in body
    assert 'lookup === "missing"' in body and "was not found." in body
    assert "Could not check dataset" in body
    # A late answer must not overwrite the status the reader has since moved to: a dataset they
    # chose, or the empty choice after one (which moves loadGeneration on, as every change does).
    assert "const generation = loadGeneration;" in body
    assert "if (generation !== loadGeneration || selectEl.value) return;" in body


def test_a_chosen_dataset_waits_for_the_style_as_a_deep_link_does(client: TestClient) -> None:
    """`initMap` returns once the map is constructed, not once its style has loaded.

    The catalogue can populate first, so a selection made straight away would reach
    `addLayer` mid-load, which MapLibre rejects. Both paths go through the same guard.
    """
    body = client.get("/map").text

    assert "whenMapReady(() => loadDataset(e.target.value));" in body
    assert "whenMapReady(() => loadDataset(option.value));" in body


def test_only_the_latest_selection_survives_the_wait_for_the_style(client: TestClient) -> None:
    """One listener, not one per selection.

    Registering a callback per selection meant two choices made before the style loaded both
    ran on `load`, each clearing and then racing to add the same layer id.
    """
    body = client.get("/map").text

    assert "let pendingWhenReady = null;" in body
    assert "if (alreadyWaiting) return;" in body
    # Emptying the selection cancels a load still waiting, rather than letting it arrive later.
    assert "pendingWhenReady = null;\n          clearDataset();" in body


def test_a_superseded_load_does_not_reach_the_map(client: TestClient) -> None:
    """The guard after the style has loaded, where `whenMapReady` no longer helps.

    Two selections in quick succession both run: whichever finishes last adds the shared
    `zarr-layer`, so without this the map can settle on the dataset that was not chosen.
    """
    body = client.get("/map").text

    assert "const generation = ++loadGeneration;" in body
    assert "const superseded = () => generation !== loadGeneration;" in body
    # Checked after every await, and again at the step that would actually go wrong.
    assert body.count("if (superseded()) return;") >= 4
    # Emptying the selection supersedes an in-flight load too, not only a pending one.
    assert "loadGeneration++;" in body


def test_map_viewer_initializes_at_latest_timestep(client: TestClient) -> None:
    response = client.get("/map")

    assert response.status_code == 200
    # The viewer renders one control per non-spatial dimension...
    assert "function renderDimControls()" in response.text
    # ...and a slider-type dimension (e.g. time) defaults to its last index (latest step).
    assert 'control === "slider" ? Math.max(0, count - 1) : 0' in response.text
