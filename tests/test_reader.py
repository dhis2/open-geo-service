"""Tests for a reader server, `role: reader` (CLIM-2104)."""

from __future__ import annotations

import re
from collections.abc import Generator, Iterator

import pytest
from fastapi.testclient import TestClient

from open_geo_service import config as api_config
from open_geo_service.main import service
from open_geo_service.reader import refuses
from open_geo_service.storage import writer_lease

from .conftest import MountedClientFactory

# The mutating surface, written with the app's own path templates. Every route the app serves
# is in the route table (tests/test_authentication.py); these are requested over HTTP below.
_MUTATING_ROUTES = [
    ("POST", "/ingestions"),
    ("DELETE", "/ingestions/jobs/{job_id}"),
    ("POST", "/exports/{export_id}"),
    ("POST", "/features/{collection_id}/refresh"),
    ("POST", "/jobs"),
    ("PATCH", "/jobs/{job_id}"),
    ("DELETE", "/jobs/{job_id}"),
    ("POST", "/jobs/{job_id}/results"),
    ("DELETE", "/jobs/{job_id}/results"),
    ("POST", "/schedules/sync"),
    ("PUT", "/schedules/sync/{dataset_id}"),
    ("POST", "/schedules/sync/{dataset_id}/pause"),
    ("POST", "/schedules/sync/{dataset_id}/resume"),
    ("DELETE", "/schedules/sync/{dataset_id}"),
    ("POST", "/pipelines"),
    ("PUT", "/pipelines/{pipeline_id}"),
    ("DELETE", "/pipelines/{pipeline_id}"),
    ("POST", "/pipelines/{pipeline_id}/validate"),
    ("POST", "/pipelines/{pipeline_id}/dry-run"),
    ("POST", "/pipelines/{pipeline_id}/runs"),
    ("POST", "/pipelines/{pipeline_id}/runs/{run_id}/deliver"),
    ("POST", "/pipelines/{pipeline_id}/runs/{run_id}/retry"),
    ("POST", "/pipelines/{pipeline_id}/runs/{run_id}/redeliver"),
    ("POST", "/pipelines/{pipeline_id}/runs/{run_id}/acknowledge"),
    ("POST", "/pipelines/{pipeline_id}/mode/{mode}"),
    ("POST", "/pipelines/lookups/{plugin_id}/{lookup}"),
    ("PUT", "/process_graphs/{process_graph_id}"),
    ("DELETE", "/process_graphs/{process_graph_id}"),
    ("POST", "/sync/{dataset_id}"),
]

# Mutating routes a reader deliberately leaves open.
# /mcp: MCP sends every message as a POST; its tools reach the API through this policy (CLIM-851).
_OPEN_WRITES = {("POST", "/result"), ("POST", "/mcp"), ("DELETE", "/mcp")}


def _concrete(path: str) -> str:
    """Substitute path templates so a declared route can be requested over HTTP."""
    return re.sub(r"\{[^}]+\}", "abc", path)


# Reads a casual visitor must keep. Status is not asserted — only that the request is not
# refused by a reader, since several depend on ingested data this test suite lacks.
_PUBLIC_READS = [
    "/",
    "/health",
    "/info",
    "/collections",
    "/processes",
    "/process_graphs",
    "/file_formats",
    "/extent",
    "/datasets",
    "/stac/catalog.json",
    "/map",
    "/openeo",
    "/.well-known/openeo",
]


@pytest.fixture
def reader() -> Iterator[None]:
    """Make the server a reader for the duration of a test, beside a writer that has set its database up."""
    writer_lease.ensure_held()  # as the writer beside it, which sets the database up
    original = api_config.get_config
    api_config.get_config = lambda: {**original(), "role": "reader"}  # type: ignore[assignment]
    try:
        yield
    finally:
        api_config.get_config = original  # type: ignore[assignment]


@pytest.fixture
def reader_client(reader: None) -> Generator[TestClient, None, None]:
    from open_geo_service.jobs.service import reset_job_service
    from open_geo_service.openeo.jobs import reset_openeo_job_service

    with TestClient(service) as client:
        yield client
    # The lifespan shuts the job services down; later tests in this process need live ones.
    reset_job_service()
    reset_openeo_job_service()


# --- the policy as a pure function ---------------------------------------------------


@pytest.mark.parametrize(("method", "path"), _MUTATING_ROUTES)
def test_policy_blocks_every_mutating_route(method: str, path: str) -> None:
    assert refuses(method, _concrete(path))


def test_policy_allows_synchronous_result_execution() -> None:
    """POST /result is a POST only because the graph travels in the body."""
    assert not refuses("POST", "/result")
    assert not refuses("POST", "/result/")  # trailing slash is the same rule


def test_policy_closes_jobs_and_delivery_for_reads_too() -> None:
    """Every route above the public tier, reads included: the jobs and deliveries are the writer's."""
    assert refuses("GET", "/jobs")
    assert refuses("GET", "/jobs/abc/results/result.zarr/zarr.json")
    assert refuses("GET", "/exports/rainfall-monthly/jobs/abc")


@pytest.mark.parametrize("path", _PUBLIC_READS)
def test_policy_allows_public_reads(path: str) -> None:
    assert not refuses("GET", path)


def test_policy_allows_data_endpoints() -> None:
    assert not refuses("GET", "/icechunk/some_dataset/refs/branch.main/ref.json")
    assert not refuses("GET", "/stac/rasters/some_dataset/collection.json")


def test_policy_never_blocks_cors_preflight() -> None:
    """A rejected preflight surfaces as an opaque CORS error instead of a readable refusal."""
    assert not refuses("OPTIONS", "/ingestions")
    assert not refuses("OPTIONS", "/jobs")


def test_declared_expectations_match_the_policy() -> None:
    """Every route declared blocked is blocked, and every route declared open is open."""
    assert [(m, p) for m, p in _MUTATING_ROUTES if not refuses(m, p)] == []
    assert [(m, p) for m, p in _OPEN_WRITES if refuses(m, p)] == []


# --- enforcement over HTTP -----------------------------------------------------------


@pytest.mark.parametrize(("method", "path"), _MUTATING_ROUTES)
def test_mutating_routes_are_refused_with_503(reader_client: TestClient, method: str, path: str) -> None:
    response = reader_client.request(method, _concrete(path), json={})
    assert response.status_code == 503, response.text
    body = response.json()
    assert (body["id"], body["code"]) == ("reader", "ServiceUnavailable")
    # The message should name what the caller can do instead.
    assert "/result" in body["message"]
    assert "/icechunk" in body["message"] and "/zarr" not in body["message"]


@pytest.mark.parametrize("path", ["/health", "/info", "/collections", "/processes"])
def test_public_reads_still_work(reader_client: TestClient, path: str) -> None:
    assert reader_client.get(path).status_code == 200


def test_refusal_carries_cors_headers(reader_client: TestClient) -> None:
    """CORS must wrap the refusal, or a browser sees a network error rather than the 503."""
    response = reader_client.post("/ingestions", json={}, headers={"Origin": "https://example.org"})
    assert response.status_code == 503
    assert response.headers.get("access-control-allow-origin") == "*"


def test_preflight_for_a_blocked_route_still_succeeds(reader_client: TestClient) -> None:
    response = reader_client.options(
        "/ingestions",
        headers={
            "Origin": "https://example.org",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "*"


def test_info_and_account_advertise_the_reader(reader_client: TestClient) -> None:
    assert reader_client.get("/info").json()["role"] == "reader"
    assert reader_client.get("/account").json()["actions_closed"] == "reader"


def _capabilities(client: TestClient) -> dict[str, list[str]]:
    """Return the openEO capabilities endpoint map.

    The capabilities document is served by ``GET /`` under content negotiation — ``?f=json``
    selects it over the HTML landing page. Note ``/openeo`` is *not* it: that route redirects
    to the hosted openEO web editor.
    """
    response = client.get("/", params={"f": "json"})
    assert response.status_code == 200
    return {e["path"]: e["methods"] for e in response.json()["endpoints"]}


def test_capabilities_omit_the_write_endpoints(reader_client: TestClient) -> None:
    endpoints = _capabilities(reader_client)
    assert "/jobs" not in endpoints
    assert "/jobs/{job_id}" not in endpoints
    assert "/jobs/{job_id}/logs" not in endpoints
    assert "/jobs/{job_id}/results" not in endpoints
    assert endpoints["/process_graphs/{process_graph_id}"] == ["GET"]
    assert endpoints["/result"] == ["POST"]
    assert endpoints["/collections"] == ["GET"]


# --- a writer, the default, refuses nothing ---------------------------------------


def test_a_writer_by_default() -> None:
    assert api_config.is_reader() is False


def test_a_writer_does_not_refuse(client: TestClient) -> None:
    """On a writer, a mutating route reaches its handler (and fails on its own terms)."""
    response = client.post("/ingestions", json={})
    assert response.status_code != 503


def test_a_writers_capabilities_keep_the_write_endpoints(client: TestClient) -> None:
    endpoints = _capabilities(client)
    assert endpoints["/jobs"] == ["GET", "POST"]
    assert endpoints["/jobs/{job_id}"] == ["GET", "PATCH", "DELETE"]
    assert endpoints["/process_graphs/{process_graph_id}"] == ["GET", "PUT", "DELETE"]


def test_info_reports_a_writer_by_default(client: TestClient) -> None:
    assert client.get("/info").json()["role"] == "writer"


def test_the_api_document_marks_what_a_reader_closes(client: TestClient) -> None:
    """Marked on a writer too, so the API page can say what a reader would refuse."""
    paths = client.get("/openapi.json").json()["paths"]
    assert paths["/ingestions"]["post"]["x-closed-on-reader"] is True
    assert paths["/jobs/{job_id}"]["get"]["x-closed-on-reader"] is True
    assert "x-closed-on-reader" not in paths["/result"]["post"]
    assert "x-closed-on-reader" not in paths["/datasets"]["get"]


# --- config parsing -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("setting", "error"),
    [
        ({"role": "Reader"}, "must be writer or reader"),
        # Ignored, the setting it replaced would open every route it used to close.
        ({"read_only": True}, "read_only in GEOSERVICE_CONFIG was removed"),
        ({"read_only": False}, "read_only in GEOSERVICE_CONFIG was removed"),
    ],
)
def test_refuses_an_unknown_role_and_the_removed_setting(
    monkeypatch: pytest.MonkeyPatch, setting: dict[str, object], error: str
) -> None:
    original = api_config.get_config
    monkeypatch.setattr(api_config, "get_config", lambda: {**original(), **setting})
    with pytest.raises(ValueError, match=error):
        api_config.is_reader()
    with pytest.raises(ValueError, match=error), TestClient(service):
        pass


@pytest.mark.parametrize("root_path", ["/geoservice", "/geoservice/"])
def test_a_reader_refuses_under_a_mount_prefix(
    reader: None, mounted_client_factory: MountedClientFactory, root_path: str
) -> None:
    """The policy matches route paths as the app declares them, so the prefix must come off.

    Matched unstripped, `/geoservice/stac/catalog.json` matches no listed route, and an unlisted
    route is closed. The trailing-slash case is the same failure one step later: uvicorn joins
    `root_path + path` verbatim, so `/geoservice/` yields `/geoservice//stac/...`, which Starlette
    still routes to `/stac/...`.
    """
    mounted = mounted_client_factory(root_path)

    assert mounted.post("/sync/abc", json={}).status_code == 503
    assert mounted.get("/jobs").status_code == 503
    assert mounted.get("/stac/catalog.json").status_code != 503


def test_a_configured_base_url_path_cannot_bypass_a_reader(reader: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """The policy reads the ASGI path, never the path of `GEOSERVICE_BASE_URL`.

    That path is a statement about the public origin, not about the incoming path. Stripping
    it would let a base URL of `https://public.example/jobs` take `/jobs` off the real route.
    """
    monkeypatch.setenv("GEOSERVICE_BASE_URL", "https://public.example/jobs")
    client = TestClient(service)

    assert client.get("/jobs").status_code == 503
    assert client.post("/sync/abc", json={}).status_code == 503
