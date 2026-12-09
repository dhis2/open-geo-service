"""A pyramided store opened with xarray over HTTP reaches its data (CLIM-1354).

A pyramided root holds only the time coordinate and ``spatial_ref``; the data sits in level
groups. These tests open the repository the way a notebook does, against a real server, because
the failure was silent: an empty dataset, no error, and nothing a unit test of the metadata
builder would notice.
"""

from __future__ import annotations

import shutil
import socket
import threading
import time
from collections.abc import Generator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest

xr = pytest.importorskip("xarray")
icechunk = pytest.importorskip("icechunk")
pytest.importorskip("topozarr")
uvicorn = pytest.importorskip("uvicorn")

from open_geo_service.client import GeoService  # noqa: E402
from open_geo_service.data_manager.services.downloader import (  # noqa: E402
    needs_pyramid,
    write_to_icechunk_store,
)
from open_geo_service.ingestions.schemas import (  # noqa: E402
    ArtifactCoverage,
    ArtifactFormat,
    ArtifactPublication,
    ArtifactRecord,
    ArtifactRequestScope,
    CoverageSpatial,
    CoverageTemporal,
    PublicationStatus,
)
from open_geo_service.jobs.service import reset_job_service  # noqa: E402
from open_geo_service.main import service  # noqa: E402
from open_geo_service.openeo.jobs import _result_assets, reset_openeo_job_service  # noqa: E402
from open_geo_service.openeo.schemas import OpenEOJobRecord, OpenEOJobStatus  # noqa: E402
from open_geo_service.shared.time import utc_now  # noqa: E402
from open_geo_service.stac import catalog_files  # noqa: E402
from open_geo_service.stac import services as stac_services  # noqa: E402
from open_geo_service.storage import layout  # noqa: E402
from open_geo_service.streaming.store import publish_snapshot  # noqa: E402

from .conftest import store_records  # noqa: E402

DATASET_ID = "chirps3_precipitation_daily"
SIZE = 1100  # just over the 1024 x 1024 pyramid threshold


def _pyramid_artifact(store_path: Path) -> ArtifactRecord:
    return ArtifactRecord(
        artifact_id="pyramid-http",
        dataset_id=DATASET_ID,
        dataset_name="CHIRPS3 precipitation",
        variable="precip",
        format=ArtifactFormat.ICECHUNK,
        path=str(store_path),
        asset_paths=[str(store_path)],
        variables=["precip"],
        request_scope=ArtifactRequestScope(start="2026-01-01", end="2026-01-02", bbox=(28.8, -2.9, 30.9, -1.0)),
        coverage=ArtifactCoverage(
            temporal=CoverageTemporal(start="2026-01-01", end="2026-01-02"),
            spatial=CoverageSpatial(xmin=28.8, ymin=-2.9, xmax=30.9, ymax=-1.0),
        ),
        created_at=datetime(2026, 1, 2, tzinfo=UTC),
        publication=ArtifactPublication(status=PublicationStatus.PUBLISHED, collection_id=DATASET_ID),
    )


@pytest.fixture(scope="module")
def pyramid(tmp_path_factory: pytest.TempPathFactory) -> Any:
    ds = xr.Dataset(
        {"precip": (("t", "y", "x"), np.ones((2, SIZE, SIZE), dtype="float32"))},
        coords={
            "t": np.array(["2026-01-01", "2026-01-02"], dtype="datetime64[ns]"),
            "y": np.linspace(-1.0, -2.9, SIZE),
            "x": np.linspace(28.8, 30.9, SIZE),
        },
    )
    assert needs_pyramid(ds)
    return ds


@pytest.fixture(scope="module")
def live_server() -> Generator[str, None, None]:
    """The app served by uvicorn on a free port: xarray needs a real HTTP origin.

    The socket stays bound and is handed to uvicorn, so no other process can claim the port
    between choosing it and serving on it.
    """
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(service, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        deadline = time.monotonic() + 10
        while not server.started:
            if time.monotonic() > deadline:
                raise RuntimeError("uvicorn did not start")
            time.sleep(0.05)
        yield f"http://127.0.0.1:{port}"
        server.should_exit = True
        thread.join(timeout=10)
    # The server's shutdown stopped the shared job services; a later test in this process gets new ones.
    reset_job_service()
    reset_openeo_job_service()


@pytest.fixture
def published(pyramid: Any, monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    # In the suite's data folder, the only place `/icechunk` serves a repository from. Removed
    # after, as a later test ingesting this data source would find its dates already stored.
    store_path = layout.raster_store(DATASET_ID)
    write_to_icechunk_store(pyramid, store_path, crs="EPSG:4326", variable="precip")
    publish_snapshot(store_path)
    artifact = _pyramid_artifact(store_path)
    store_records([artifact])
    stac_services._clear_xstac_collection_cache()
    yield
    shutil.rmtree(store_path.parent, ignore_errors=True)


def _assert_full_resolution(ds: Any) -> None:
    assert list(ds.data_vars) == ["precip"]
    # The store holds period summaries, on an axis a table of the values would multiply by.
    assert set(ds.dims) == {"t", "y", "x"}
    assert ds.sizes["y"] == SIZE and ds.sizes["x"] == SIZE


@pytest.mark.usefixtures("published")
def test_the_client_opens_a_pyramid_at_its_data(live_server: str) -> None:
    """From openEO's collection before the catalog is written, and from the written catalog after."""
    service = GeoService(live_server)
    assert httpx.get(f"{live_server}/stac/rasters/{DATASET_ID}/collection.json").status_code == 404
    with service.open_dataset(DATASET_ID) as ds:
        _assert_full_resolution(ds)

    catalog_files.write_catalog()
    collection = httpx.get(f"{live_server}/stac/rasters/{DATASET_ID}/collection.json", timeout=60).json()
    assert collection["assets"]["icechunk"]["xarray:open_kwargs"]["group"] == "0"
    with service.open_dataset(DATASET_ID) as ds:
        _assert_full_resolution(ds)


@pytest.mark.usefixtures("published")
def test_a_job_result_asset_opens_at_the_data(live_server: str) -> None:
    """A workflow writing to a managed dataset links the same repository, with the same arguments."""
    record = OpenEOJobRecord(
        id="job-1",
        status=OpenEOJobStatus.FINISHED,
        created=utc_now(),
        updated=utc_now(),
        usage={"output_path": f"managed://{DATASET_ID}"},
    )
    asset = _result_assets(record)["icechunk"]

    assert asset["xarray:open_kwargs"]["group"] == "0"
    repo = icechunk.Repository.open(icechunk.http_storage(f"{live_server}{asset['href']}"))
    with xr.open_zarr(repo.readonly_session("main").store, **asset["xarray:open_kwargs"]) as ds:
        _assert_full_resolution(ds)
