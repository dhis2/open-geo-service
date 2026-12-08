from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from open_geo_service.client import (
    _FALLBACK_BASE_URL,
    GeoService,
    _id_from_href,
    list_datasets,
    open_dataset,
)


def _make_catalog(hrefs: list[str]) -> dict:
    return {
        "links": [{"rel": "child", "href": href, "title": href.split("/")[-1]} for href in hrefs]
        + [{"rel": "root", "href": "http://localhost/stac/catalog.json"}]
    }


ROOT = "http://localhost/stac/catalog.json"
RASTERS = "http://localhost/stac/rasters/catalog.json"


def _catalog_at(documents: dict[str, dict]) -> Any:
    """A `get` that answers each catalog URL with its document, as the root and a sub-catalog."""
    return lambda url, **_: _make_response(documents[url])


def _one_raster(href: str = "http://localhost/stac/rasters/chirps3_precipitation_daily_rwa/collection.json") -> Any:
    return _catalog_at({ROOT: _make_catalog([RASTERS]), RASTERS: _make_catalog([href])})


OPEN_KWARGS = {"zarr_format": 3, "consolidated": False}


def _make_collection(href: str) -> dict:
    return {"assets": {"icechunk": {"href": href, "xarray:open_kwargs": OPEN_KWARGS}}}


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


# ── _id_from_href ──────────────────────────────────────────────────────────────


def test_id_from_href_is_the_collections_path_in_the_catalog() -> None:
    assert (
        _id_from_href("http://localhost/stac/rasters/chirps3_daily_rwa/collection.json") == "rasters/chirps3_daily_rwa"
    )
    assert _id_from_href("http://localhost/stac/vectors/ds/collection.json?foo=bar#section") == "vectors/ds"
    assert _id_from_href("http://localhost/stac/tables/ds/collection.json/") == "tables/ds"
    assert _id_from_href(RASTERS) == "rasters"


# ── module-level list_datasets ─────────────────────────────────────────────────


def test_list_datasets_returns_the_collections_of_every_sub_catalog() -> None:
    with patch("open_geo_service.client.httpx.get", side_effect=_one_raster()) as mock_get:
        result = list_datasets("http://localhost")

    assert [call.args[0] for call in mock_get.call_args_list] == [ROOT, RASTERS]
    assert [(link["rel"], link["id"]) for link in result] == [("child", "rasters/chirps3_precipitation_daily_rwa")]


def test_list_datasets_returns_empty_for_no_children() -> None:
    catalog = {"links": [{"rel": "root", "href": "http://localhost/stac/catalog.json"}]}
    with patch("open_geo_service.client.httpx.get", return_value=_make_response(catalog)):
        result = list_datasets("http://localhost")

    assert result == []


def test_list_datasets_raises_on_http_error() -> None:
    with patch("open_geo_service.client.httpx.get") as mock_get:
        mock_get.return_value.raise_for_status.side_effect = httpx.HTTPStatusError(
            "404", request=MagicMock(), response=MagicMock()
        )
        with pytest.raises(httpx.HTTPStatusError):
            list_datasets("http://localhost")


# ── module-level open_dataset ──────────────────────────────────────────────────


def test_open_dataset_opens_the_repository_the_collection_names() -> None:
    """The written catalog names the repository relative to the collection; a token signs every read in."""
    collection = _make_collection("./chirps3_precipitation_daily_rwa.icechunk/")
    signed_in = {"Authorization": "Bearer secret"}
    with (
        patch("open_geo_service.client.httpx.get", return_value=_make_response(collection)) as mock_get,
        patch("open_geo_service.client._open_icechunk") as opened,
    ):
        open_dataset("chirps3_precipitation_daily_rwa", base_url="http://localhost", token="secret")

    assert mock_get.call_args.kwargs["headers"] == signed_in
    opened.assert_called_once_with(
        "http://localhost/stac/rasters/chirps3_precipitation_daily_rwa/chirps3_precipitation_daily_rwa.icechunk/",
        OPEN_KWARGS,
        signed_in,
    )


def test_open_dataset_raises_on_http_error() -> None:
    with patch("open_geo_service.client.httpx.get") as mock_get:
        mock_get.return_value.raise_for_status.side_effect = httpx.HTTPStatusError(
            "404", request=MagicMock(), response=MagicMock()
        )
        with pytest.raises(httpx.HTTPStatusError):
            open_dataset("nonexistent", base_url="http://localhost")


def test_open_dataset_uses_default_base_url() -> None:
    collection = _make_collection("http://localhost/icechunk/any_dataset/")
    with patch("open_geo_service.client.httpx.get", return_value=_make_response(collection)) as mock_get:
        with patch("open_geo_service.client._open_icechunk"):
            open_dataset("any_dataset")

    # A bare id is a raster's, the only kind that opens as xarray.
    url = f"{_FALLBACK_BASE_URL}/stac/rasters/any_dataset/collection.json"
    mock_get.assert_called_once_with(url, headers={}, timeout=30)


def test_open_dataset_uses_env_var_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arbitrary host:port — the point is that the env var is honored verbatim,
    # independent of the default base URL or port.
    monkeypatch.setenv("GEOSERVICE_BASE_URL", "http://env-host:4321")
    collection = _make_collection("http://localhost/icechunk/any_dataset/")
    with patch("open_geo_service.client.httpx.get", return_value=_make_response(collection)) as mock_get:
        with patch("open_geo_service.client._open_icechunk"):
            open_dataset("any_dataset")

    url = "http://env-host:4321/stac/rasters/any_dataset/collection.json"
    mock_get.assert_called_once_with(url, headers={}, timeout=30)


# ── lazy xarray import ─────────────────────────────────────────────────────────


def test_open_icechunk_without_xarray_raises_helpful_error() -> None:
    from open_geo_service.client import _open_icechunk

    # Simulate xarray not being installed (the base client has no xarray).
    with patch("open_geo_service.client.importlib.util.find_spec", return_value=None):
        with pytest.raises(ModuleNotFoundError, match=r"open-geo-service\[xarray\]"):
            _open_icechunk("http://localhost/icechunk/x/", {}, {})


# ── GeoService class ───────────────────────────────────────────────────────


def _make_service(base_url: str = "http://localhost") -> tuple[GeoService, MagicMock]:
    """Return a GeoService with a mocked internal httpx.Client."""
    service = GeoService(base_url)
    mock_http = MagicMock()
    service._http = mock_http
    return service, mock_http


def test_datasets_uses_persistent_http_session() -> None:
    service, mock_http = _make_service()
    mock_http.get.side_effect = _one_raster()

    result = service.datasets()

    assert [call.args[0] for call in mock_http.get.call_args_list] == [ROOT, RASTERS]
    assert [link["id"] for link in result] == ["rasters/chirps3_precipitation_daily_rwa"]


def test_open_dataset_uses_persistent_http_session() -> None:
    service, mock_http = _make_service()
    mock_http.get.return_value = _make_response(_make_collection("http://localhost/icechunk/rwa/"))

    with patch("open_geo_service.client._open_icechunk") as opened:
        service.open_dataset("chirps3_precipitation_daily_rwa")

    opened.assert_called_once_with("http://localhost/icechunk/rwa/", OPEN_KWARGS, {})
    mock_http.get.assert_called_once_with(
        "http://localhost/stac/rasters/chirps3_precipitation_daily_rwa/collection.json"
    )


def test_processes_returns_process_list() -> None:
    service, mock_http = _make_service()
    mock_http.get.return_value = _make_response({"processes": [{"id": "mean"}, {"id": "sum"}], "links": []})

    result = service.processes()

    mock_http.get.assert_called_once_with("http://localhost/processes")
    assert [p["id"] for p in result] == ["mean", "sum"]


def test_workflows_returns_workflow_list() -> None:
    service, mock_http = _make_service()
    mock_http.get.return_value = _make_response({"processes": [{"id": "aggregate_to_dhis2_json"}], "links": []})

    result = service.workflows()

    mock_http.get.assert_called_once_with("http://localhost/process_graphs")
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
    with patch("open_geo_service.client.httpx.Client") as mock_cls:
        GeoService("http://localhost", timeout=60)
    mock_cls.assert_called_once_with(timeout=60, headers={})


def test_strips_trailing_slash() -> None:
    service, mock_http = _make_service("http://localhost/")
    mock_http.get.return_value = _make_response(_make_catalog([]))
    service.datasets()
    mock_http.get.assert_called_once_with("http://localhost/stac/catalog.json")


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


def test_open_dataset_names_the_missing_collection(client: TestClient) -> None:
    # Not in the written catalog, so openEO's collection is asked, which names it too.
    with pytest.raises(httpx.HTTPStatusError, match="Collection 'missing' not found"):
        _service_on_app(client).open_dataset("missing")


def test_a_raster_the_catalog_has_not_written_opens_from_openeo() -> None:
    """As on a reader before the writer has written `catalog/`."""

    def reply(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/collections/rain":
            return httpx.Response(200, json=_make_collection("http://ogs.example/icechunk/rain/"))
        return httpx.Response(404, json={"detail": "No file in the catalog"})

    service = _service_on(httpx.Client(transport=httpx.MockTransport(reply)), "http://ogs.example")
    with patch("open_geo_service.client._open_icechunk") as opened:
        service.open_dataset("rain")

    opened.assert_called_once_with("http://ogs.example/icechunk/rain/", OPEN_KWARGS, {})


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


def test_the_module_level_functions_keep_the_detail_too() -> None:
    request = httpx.Request("GET", "http://localhost/stac/catalog.json")
    response = httpx.Response(503, json={"detail": "Catalog is rebuilding"}, request=request)
    with patch("open_geo_service.client.httpx.get", return_value=response):
        with pytest.raises(httpx.HTTPStatusError, match="Catalog is rebuilding"):
            list_datasets("http://localhost")
