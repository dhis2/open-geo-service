import json
import math
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch
from urllib.parse import urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from open_geo_service.client import GeoService

# ── the published catalog both clients read (CLIM-2346) ────────────────────────

FIXTURE = Path(__file__).parent / "fixtures" / "published-catalog"
EXPECTED: dict[str, Any] = json.loads((FIXTURE / "expected.json").read_text())


class _CatalogServer:
    """Serves each catalog of the fixture at its own origin, as an instance and a bucket are.

    The instance at ``127.0.0.1``, the Portolan catalog at ``localhost``: two origins, so a token
    sent to the wrong one shows. Addresses in the documents are rewritten to these, a restricted
    file is refused without the token, and every request is recorded with its Authorization.
    """

    def __init__(self, port: int) -> None:
        self.roots = {
            "instance": f"http://127.0.0.1:{port}/instance",
            "portolan": f"http://localhost:{port}/portolan",
        }
        self.requests: list[tuple[str, str | None]] = []

    def local(self, text: str) -> str:
        for name, root in self.roots.items():
            text = text.replace(EXPECTED[name]["root"], root)
        return text


def _handler(server: _CatalogServer) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            host = self.headers.get("Host", "")
            authorization = self.headers.get("Authorization")
            server.requests.append((f"http://{host}{self.path}", authorization))
            if self.path.startswith("/moved/"):
                self.send_response(301)
                self.send_header("Location", self.path.removeprefix("/moved"))
                self.send_header("Content-Length", "0")
                self.end_headers()
                return None
            name, _, path = urlparse(self.path).path.lstrip("/").partition("/")
            file = FIXTURE / name / path
            catalog = EXPECTED.get(name, {})
            if path in catalog.get("restricted", []) and authorization != catalog.get("token"):
                return self._send(401, b'{"detail": "Sign in to read this dataset"}', "application/json")
            if not file.is_file():
                return self._send(404, b"", "text/plain")
            body = file.read_bytes()
            if file.suffix == ".json":
                return self._send(200, server.local(body.decode()).encode(), "application/json")
            first, _, last = self.headers.get("Range", "").removeprefix("bytes=").partition("-")
            if first:
                end = min(int(last) + 1 if last else len(body), len(body))
                content_range = f"bytes {first}-{end - 1}/{len(body)}"
                return self._send(206, body[int(first) : end], "application/octet-stream", content_range)
            return self._send(200, body, "application/octet-stream")

        def _send(self, status: int, body: bytes, content_type: str, content_range: str | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            if content_range:
                self.send_header("Content-Range", content_range)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - the name the base class gives it
            pass

    return Handler


@pytest.fixture
def catalog_server() -> Iterator[_CatalogServer]:
    http = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    served = _CatalogServer(http.server_address[1])
    http.RequestHandlerClass = _handler(served)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    yield served
    http.shutdown()
    http.server_close()


def _plain(values: Any) -> list[Any]:
    """A column as JSON reads it: NaN and NA as None."""
    return [None if value is None or (isinstance(value, float) and math.isnan(value)) else value for value in values]


def test_reads_the_published_catalog_as_the_javascript_library_does(catalog_server: _CatalogServer) -> None:
    """The fixture `client.test.ts` reads too: the same datasets, values, rows and features."""
    pytest.importorskip("xarray")
    pytest.importorskip("geopandas")
    for name in ("instance", "portolan"):
        expected = EXPECTED[name]
        token = expected.get("token")
        service = GeoService(
            catalog_server.local(expected["address"]), headers={"Authorization": token} if token else None
        )

        assert service.datasets() == json.loads(catalog_server.local(json.dumps(expected["datasets"])))
        for dataset_id, titles in expected.get("tables", {}).items():
            assert [table["title"] for table in service.tables(dataset_id)] == titles
        for dataset_id, variants in expected.get("variants", {}).items():
            found = [{key: v[key] for key in ("title", "period", "statistic")} for v in service.variants(dataset_id)]
            assert found == variants
        for dataset_id, points in expected.get("values", {}).items():
            with service.open_dataset(dataset_id) as raster:
                variable = raster[next(iter(raster.data_vars))]
                for point in points:
                    lon, lat = point["lon_lat"]
                    cell = variable.isel(t=point.get("step", -1)).sel(x=lon, y=lat, method="nearest")
                    assert _plain([float(cell)]) == [point["value"]], (dataset_id, point)
        for dataset_id, columns in expected["rows"].items():
            rows = service.rows(dataset_id)
            for column, values in columns.items():
                assert _plain(rows[column].tolist()) == values, (dataset_id, column)
        for dataset_id, columns in expected["features"].items():
            features = service.features(dataset_id)
            assert features.geometry.notna().all()
            for column, values in columns.items():
                assert features[column].tolist() == values

    # The token went with every request to the instance, and never to the bucket.
    instance, bucket = catalog_server.roots["instance"], catalog_server.roots["portolan"]
    assert {auth for url, auth in catalog_server.requests if url.startswith(instance)} == {
        EXPECTED["instance"]["token"]
    }
    assert {auth for url, auth in catalog_server.requests if url.startswith(bucket)} == {None}
    # Without it, a restricted dataset is refused, with the server's reason.
    reader = GeoService(catalog_server.local(EXPECTED["instance"]["address"]))
    with pytest.raises(httpx.HTTPStatusError, match="Sign in to read this dataset") as refused:
        reader.rows("rain_by_district")
    assert refused.value.response.status_code == 401
    # Renewed headers replace the old.
    reader.set_headers({"Authorization": EXPECTED["instance"]["token"]})
    assert len(reader.rows("rain_by_district")) == len(EXPECTED["instance"]["rows"]["rain_by_district"]["period"])
    with pytest.raises(LookupError, match='no published dataset "missing"'):
        reader.dataset("missing")
    # A catalog whose address redirects; a dataset given by its entry in the listing.
    moved = GeoService(catalog_server.local(EXPECTED["portolan"]["address"]).replace("/portolan/", "/moved/portolan/"))
    rainfall = next(entry for entry in moved.datasets() if entry["id"] == "rainfall")
    assert _plain(moved.rows(rainfall)["rainfall"].tolist()) == EXPECTED["portolan"]["rows"]["rainfall"]["rainfall"]


def test_reading_data_without_its_extra_names_the_extra() -> None:
    from open_geo_service.client import rasters, tables

    with patch("importlib.util.find_spec", return_value=None):
        with pytest.raises(ModuleNotFoundError, match=r"open-geo-service\[xarray\]"):
            rasters.open_icechunk("http://localhost/data.icechunk/", {}, {})
        with pytest.raises(ModuleNotFoundError, match=r"open-geo-service\[tables\]"):
            tables.read_rows(b"", {})


# ── the openEO calls ───────────────────────────────────────────────────────────


def _make_response(
    json_body: dict | list | None = None,
    *,
    status_code: int = 200,
    content: bytes | None = None,
    content_type: str = "application/json",
) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_body
    resp.content = content if content is not None else b""
    resp.headers = {"content-type": content_type}
    resp.raise_for_status.return_value = None
    return resp


def _make_service(base_url: str = "http://localhost") -> tuple[GeoService, MagicMock]:
    """Return a GeoService with a mocked internal httpx.Client."""
    service = GeoService(base_url)
    mock_http = MagicMock()
    service._http = mock_http
    return service, mock_http


def test_processes_returns_process_list() -> None:
    service, mock_http = _make_service()
    mock_http.get.return_value = _make_response({"processes": [{"id": "mean"}, {"id": "sum"}], "links": []})

    result = service.processes()

    mock_http.get.assert_called_once_with("http://localhost/processes", headers={})
    assert [p["id"] for p in result] == ["mean", "sum"]


def test_workflows_returns_workflow_list() -> None:
    service, mock_http = _make_service()
    mock_http.get.return_value = _make_response({"processes": [{"id": "aggregate_to_dhis2_json"}], "links": []})

    result = service.workflows()

    mock_http.get.assert_called_once_with("http://localhost/process_graphs", headers={})
    assert result[0]["id"] == "aggregate_to_dhis2_json"


def test_execute_returns_json_for_json_result() -> None:
    service, mock_http = _make_service()
    payload = {"dataValues": [{"orgUnit": "OU_A", "period": "202501", "value": "1.0"}]}
    mock_http.post.return_value = _make_response(payload, content_type="application/json")

    graph = {"agg": {"process_id": "aggregate_to_dhis2_json", "arguments": {}, "result": True}}
    result = service.execute(graph)

    args, kwargs = mock_http.post.call_args
    assert args[0] == "http://localhost/result"
    assert kwargs["json"] == {"process": {"process_graph": graph}}
    assert result == payload


def test_execute_unwraps_process_graph_key() -> None:
    service, mock_http = _make_service()
    mock_http.post.return_value = _make_response({"ok": True})

    nodes = {"agg": {"process_id": "x", "arguments": {}, "result": True}}
    service.execute({"process_graph": nodes})

    _, kwargs = mock_http.post.call_args
    assert kwargs["json"] == {"process": {"process_graph": nodes}}


def test_execute_returns_bytes_for_file_result() -> None:
    service, mock_http = _make_service()
    csv = b"time_period,location,hotspot\n202501,OU_A,0.1\n"
    mock_http.post.return_value = _make_response(content=csv, content_type="text/csv")

    result = service.execute({"r": {"process_id": "x", "result": True}})
    assert result == csv


def test_execute_writes_file_result_to_path(tmp_path: Path) -> None:
    service, mock_http = _make_service()
    csv = b"a,b\n1,2\n"
    mock_http.post.return_value = _make_response(content=csv, content_type="text/csv")

    out = tmp_path / "result.csv"
    result = service.execute({"r": {"process_id": "x", "result": True}}, path=out)

    assert result == out
    assert out.read_bytes() == csv


def test_context_manager_closes_http_session() -> None:
    with GeoService("http://localhost") as service:
        mock_http = MagicMock()
        service._http = mock_http

    mock_http.close.assert_called_once()


def test_accepts_custom_timeout() -> None:
    with patch("open_geo_service.client.service.httpx.Client") as mock_cls:
        GeoService("http://localhost", timeout=60)
    mock_cls.assert_called_once_with(timeout=60, follow_redirects=True)


def test_the_address_defaults_to_geoservice_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEOSERVICE_BASE_URL", raising=False)
    assert GeoService().address == "http://127.0.0.1:9000"
    monkeypatch.setenv("GEOSERVICE_BASE_URL", "http://env-host:4321/")
    assert GeoService().address == "http://env-host:4321"


def test_strips_trailing_slash() -> None:
    service, mock_http = _make_service("http://localhost/")
    mock_http.get.return_value = _make_response({"processes": []})
    service.processes()
    mock_http.get.assert_called_once_with("http://localhost/processes", headers={})


# ── error detail (CLIM-1140) ───────────────────────────────────────────────────


def _service_on(http: httpx.Client, base_url: str = "http://testserver") -> GeoService:
    service = GeoService(base_url)
    service._http.close()
    service._http = http
    return service


def _service_on_app(client: TestClient) -> GeoService:
    """The client over a real ``httpx.Client``, answered by the app.

    ``TestClient`` is built on ``httpx2`` when that is installed (the MCP SDK brings it), and
    the client catches ``httpx`` errors, so the app is reached through a transport instead.
    """

    def forward(request: httpx.Request) -> httpx.Response:
        content_type = request.headers.get("content-type")
        answer = client.request(
            request.method,
            str(request.url),
            content=request.content,
            headers={"content-type": content_type} if content_type else None,
        )
        return httpx.Response(
            answer.status_code, headers={"content-type": answer.headers.get("content-type", "")}, content=answer.content
        )

    return _service_on(httpx.Client(transport=httpx.MockTransport(forward)))


def _service_replying(status_code: int, **response: Any) -> GeoService:
    transport = httpx.MockTransport(lambda request: httpx.Response(status_code, **response))
    return _service_on(httpx.Client(transport=transport), "http://ogs.example")


def test_an_unknown_collection_names_what_was_missing(client: TestClient) -> None:
    """The case from the review: a wrong dataset id in a process graph."""
    service = _service_on_app(client)
    graph = {
        "load": {
            "process_id": "load_collection",
            "arguments": {"id": "missing", "spatial_extent": None, "temporal_extent": None},
            "result": True,
        }
    }

    with pytest.raises(httpx.HTTPStatusError, match="Collection 'missing' not found") as raised:
        service.execute(graph)

    assert raised.value.response.status_code == 404
    assert "POST http://testserver/result" in str(raised.value)


def test_tables_leave_out_a_refused_link_and_raise_any_other_failure() -> None:
    raster = {
        "assets": {},
        "links": [{"rel": "source_for", "href": "http://ogs.example/stac/tables/t/collection.json"}],
    }

    assert _service_replying(403).tables(raster) == []
    with pytest.raises(httpx.HTTPStatusError, match="500"):
        _service_replying(500).tables(raster)


def test_an_openeo_error_message_reaches_the_caller() -> None:
    service = _service_replying(400, json={"code": "ProcessGraphInvalid", "message": "Node 'x' has no process_id"})

    with pytest.raises(httpx.HTTPStatusError, match="Node 'x' has no process_id"):
        service.processes()


def test_a_list_of_validation_errors_reaches_the_caller() -> None:
    service = _service_replying(422, json={"detail": [{"loc": ["body", "process"], "msg": "Field required"}]})

    with pytest.raises(httpx.HTTPStatusError, match="Field required"):
        service.workflows()


def test_a_plain_text_error_body_reaches_the_caller() -> None:
    service = _service_replying(502, text="Bad gateway: upstream timed out")

    with pytest.raises(httpx.HTTPStatusError, match="upstream timed out"):
        service.datasets()


def test_an_empty_error_body_still_raises_the_status() -> None:
    service = _service_replying(500)

    with pytest.raises(httpx.HTTPStatusError, match="500 Internal Server Error") as raised:
        service.datasets()

    assert raised.value.response.status_code == 500
