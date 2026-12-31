"""A data provider's failure reaches the caller as a 502 that says why, not a bare 500 (CLIM-1488).

So does a provider that cannot be reached, or a 504 when it does not answer in time, and a refusal a
plugin finds for itself (CLIM-2273).
"""

from __future__ import annotations

import time
import urllib.error
from typing import Any

import aiohttp
import httpx
import pytest
import requests
from fastapi.testclient import TestClient

from open_geo_service.ingestions import services as ingestion_services
from open_geo_service.main import service
from open_geo_service.streaming import BaseDatasetPlugin, SourceRefusedError

_SECRET = "s3cr3t-token"


def _ewds_licence_refusal() -> requests.HTTPError:
    """What ECMWF's data stores client raises when the instance has not accepted a licence."""
    response = requests.Response()
    response.status_code = 403
    response.url = f"https://ewds.climate.copernicus.eu/api/retrieve/v1/processes/cems-glofas/execution?key={_SECRET}"
    response.headers["Content-Type"] = "application/json"
    response._content = b'{"title": "required licences not accepted", "detail": "Accept the licence in your profile."}'
    return requests.HTTPError(f"403 Client Error: Forbidden for url: {response.url}", response=response)


def _cmr_outage() -> httpx.HTTPStatusError:
    request = httpx.Request("GET", f"https://cmr.earthdata.nasa.gov/search/granules.json?token={_SECRET}")
    response = httpx.Response(500, request=request, text="<html>Internal error</html>")
    return httpx.HTTPStatusError(f"Server error '500' for url '{request.url}'", request=request, response=response)


def _arco_unauthorised() -> aiohttp.ClientResponseError:
    """What fsspec raises opening ECMWF's ARCO Zarr store with a key it does not accept."""
    from multidict import CIMultiDict, CIMultiDictProxy
    from yarl import URL

    url = URL(f"https://arco.datastores.ecmwf.int/reanalysis_era5_land/geoChunked.zarr/.zgroup?key={_SECRET}")
    request_info = aiohttp.RequestInfo(url, "GET", CIMultiDictProxy(CIMultiDict()), url)
    return aiohttp.ClientResponseError(request_info, (), status=401, message="Unauthorized")


def _thredds_request() -> httpx.Request:
    return httpx.Request("GET", f"https://thredds.met.no/thredds/dodsC/senorge/seNorge2018_2026.nc.dds?key={_SECRET}")


class _FailingPlugin(BaseDatasetPlugin):
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def periods(self, start: str, end: str) -> list[str]:
        raise self.error

    def fetch_period(self, period_id: str, bbox: list[float], **params: object) -> Any:
        raise AssertionError("not reached")


def _failing_ingest(monkeypatch: pytest.MonkeyPatch, error: Exception) -> dict[str, Any]:
    monkeypatch.setattr(ingestion_services, "_load_streaming_plugin", lambda *args, **kwargs: _FailingPlugin(error))
    return {"dataset_id": "chirps3_precipitation_daily", "start": "2026-01-01", "end": "2026-01-02"}


@pytest.mark.parametrize(
    ("error", "status", "expected"),
    [
        pytest.param(
            PermissionError("CDS_API_KEY is not set. Register at the CDS. Then set CDS_API_KEY in .env."),
            502,
            "CDS_API_KEY is not set. Register at the CDS. Then set CDS_API_KEY in .env.",
            id="plugin-says-what-is-missing",
        ),
        pytest.param(
            _ewds_licence_refusal(),
            502,
            "The data provider ewds.climate.copernicus.eu answered 403 Forbidden: "
            "required licences not accepted. Accept the licence in your profile.",
            id="licence-not-accepted",
        ),
        pytest.param(
            _cmr_outage(),
            502,
            "The data provider cmr.earthdata.nasa.gov answered 500 Internal Server Error",
            id="provider-outage",
        ),
        pytest.param(
            _arco_unauthorised(),
            502,
            "The data provider arco.datastores.ecmwf.int answered 401 Unauthorized",
            id="zarr-store-refuses-the-key",
        ),
        pytest.param(
            httpx.ConnectError("[Errno 61] Connection refused", request=_thredds_request()),
            502,
            "The data provider thredds.met.no could not be reached",
            id="provider-down",
        ),
        pytest.param(
            httpx.ReadTimeout("timed out", request=_thredds_request()),
            504,
            "The data provider thredds.met.no did not answer in time",
            id="provider-too-slow",
        ),
        pytest.param(
            urllib.error.URLError(TimeoutError("timed out")),
            504,
            "The data provider (unknown host) did not answer in time",
            id="provider-too-slow-urllib",
        ),
        pytest.param(
            SourceRefusedError("Overture release '2026-08-20.0' is no longer published"),
            502,
            "Overture release '2026-08-20.0' is no longer published",
            id="plugin-finds-a-refusal",
        ),
    ],
)
def test_a_provider_failure_is_a_502_that_says_why(
    monkeypatch: pytest.MonkeyPatch, error: Exception, status: int, expected: str
) -> None:
    response = TestClient(service).post("/ingestions", json=_failing_ingest(monkeypatch, error))

    assert response.status_code == status
    assert response.json() == {"detail": expected}
    assert _SECRET not in response.text


def test_a_local_permission_error_stays_a_server_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """The operating system's PermissionError is about this instance's files, not a provider."""
    error = PermissionError(13, "Permission denied", "/data/catalog/rasters/x")
    client = TestClient(service, raise_server_exceptions=False)

    response = client.post("/ingestions", json=_failing_ingest(monkeypatch, error))

    assert response.status_code == 500
    assert "/data/catalog" not in response.text


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        pytest.param(
            _cmr_outage(),
            "The data provider cmr.earthdata.nasa.gov answered 500 Internal Server Error",
            id="provider-outage",
        ),
        # Concurrent reads raise inside task groups, whose own message names only the plumbing.
        pytest.param(
            ExceptionGroup("unhandled errors in a TaskGroup", [ExceptionGroup("inner", [_cmr_outage()] * 2)]),
            "The data provider cmr.earthdata.nasa.gov answered 500 Internal Server Error",
            id="provider-outage-in-task-groups",
        ),
        pytest.param(
            ExceptionGroup("unhandled errors in a TaskGroup", [ValueError("payload not completed"), TimeoutError()]),
            "ValueError: payload not completed; TimeoutError",
            id="several-causes",
        ),
    ],
)
def test_an_async_ingestion_job_reports_the_same_message(
    monkeypatch: pytest.MonkeyPatch, error: Exception, expected: str
) -> None:
    client = TestClient(service)
    accepted = client.post("/ingestions", json=_failing_ingest(monkeypatch, error), headers={"Prefer": "respond-async"})
    assert accepted.status_code == 202

    deadline = time.monotonic() + 20
    while (job := client.get(accepted.headers["Location"]).json())["status"] not in {"failed", "successful"}:
        assert time.monotonic() < deadline, job
        time.sleep(0.05)

    assert job["status"] == "failed"
    assert job["error"]["message"] == expected
