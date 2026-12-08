import pytest
from fastapi.testclient import TestClient
from starlette.responses import Response

from open_geo_service.ingestions import services as ingestion_services
from open_geo_service.system.schemas import HealthStatus


def test_root_f_json_returns_openeo_capabilities(client: TestClient) -> None:
    response = client.get("/?f=json")
    assert response.status_code == 200
    assert "application/json" in response.headers["content-type"]
    payload = response.json()
    assert payload["api_version"] == "1.2.0"
    assert "backend_version" in payload
    assert "endpoints" in payload


def test_root_accept_json_returns_openeo_capabilities(client: TestClient) -> None:
    response = client.get("/", headers={"accept": "application/json"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["api_version"] == "1.2.0"


def test_root_accept_json_and_html_equal_q_returns_json(client: TestClient) -> None:
    response = client.get("/", headers={"accept": "application/json, text/html"})
    assert response.status_code == 200
    assert "application/json" in response.headers["content-type"]


def test_root_accept_html_higher_q_is_sent_to_the_web_app(client: TestClient) -> None:
    response = client.get("/", headers={"accept": "application/json;q=0.9, text/html;q=1.0"}, follow_redirects=False)
    assert response.status_code == 307 and response.headers["location"] == "/app/"


def test_root_json_contains_openeo_links(client: TestClient) -> None:
    response = client.get("/?f=json")
    payload = response.json()
    rels = [link["rel"] for link in payload["links"]]
    assert "self" in rels
    assert "data" in rels


def test_health_returns_200(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert client.get("/ready").status_code == 200, "the state database can be read"


def test_health_returns_healthy_status(client: TestClient) -> None:
    response = client.get("/health")
    result = HealthStatus.model_validate(response.json())
    assert result.status == "healthy"


def test_icechunk_route_exposes_the_range_headers_to_any_origin(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Set app-wide, so a chunk read from another origin sees them as an asset read does."""
    monkeypatch.setattr(ingestion_services, "serve_icechunk_file", lambda _id, _path: Response(b"{}"))

    response = client.get("/icechunk/dataset-1/repo", headers={"Origin": "https://example.org"})

    exposed = {name.strip().lower() for name in response.headers["access-control-expose-headers"].split(",")}
    assert {"content-range", "content-length", "accept-ranges", "etag"} <= exposed


@pytest.mark.parametrize(
    "request_header", ["Access-Control-Request-Private-Network", "Access-Control-Request-Local-Network-Access"]
)
def test_the_openeo_editor_may_reach_a_local_instance(
    client: TestClient, request_header: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Chrome renamed the opt-in from Private Network Access to Local Network Access.

    Both spellings are answered, because which one a browser sends depends on its version and
    getting it wrong looks identical to the server being unreachable. The hosted editor is
    trusted once added, as the instance serves its own.
    """
    monkeypatch.setenv("GEOSERVICE_PNA_ORIGINS", "https://editor.openeo.org")
    response = client.options(
        "/collections",
        headers={
            "Origin": "https://editor.openeo.org",
            "Access-Control-Request-Method": "GET",
            request_header: "true",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://editor.openeo.org"
    assert response.headers["access-control-allow-private-network"] == "true"
    assert response.headers["access-control-allow-local-network-access"] == "true"
    assert "Origin" in {value.strip() for value in response.headers["vary"].split(",")}
