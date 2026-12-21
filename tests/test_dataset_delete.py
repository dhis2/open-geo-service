"""Deleting a managed dataset through `DELETE /datasets/{id}` (CLIM-871), on the local disk and in a bucket."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

import pytest
import rioxarray  # noqa: F401  # pyright: ignore[reportUnusedImport]  (registers .rio)
import yaml
from fastapi.testclient import TestClient

from open_geo_service import config as api_config
from open_geo_service import storage
from open_geo_service.data_registry import recipes
from open_geo_service.data_registry.services import datasets as registry_datasets
from open_geo_service.derivations import service as derivations
from open_geo_service.ingestions import records as record_store
from open_geo_service.ingestions import services as ingestion_services
from open_geo_service.ingestions.schemas import ArtifactRecord
from open_geo_service.jobs import store as jobs_store
from open_geo_service.jobs.models import JobRecord, JobStatus
from open_geo_service.openeo import job_store as openeo_jobs
from open_geo_service.openeo.schemas import OpenEOJobRecord, OpenEOJobStatus
from open_geo_service.pipelines import store as pipeline_store
from open_geo_service.pipelines.schemas import PipelineSpec
from open_geo_service.scheduler import store as schedule_store
from open_geo_service.storage import layout, retention, writer_lease
from open_geo_service.tables import store as table_store
from tests.test_openeo_vector_collections import _rain_cube, _raster_record  # pyright: ignore[reportPrivateUsage]
from tests.test_table_datasets import _row, stores  # noqa: F401  # pyright: ignore[reportUnusedImport]  (autouse)

from .conftest import store_records

KINDS = {"rain": "rasters", "districts": "vectors", "precip_districts": "tables"}


@pytest.fixture
def rain(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> ArtifactRecord:
    """A raster in a real Icechunk store, with a sync schedule and the template an openEO job generated for it."""
    store = layout.raster_store("rain")
    repo = storage.open_or_create_repository(store)
    session = repo.writable_session("main")
    _rain_cube(None).to_zarr(session.store, mode="w", zarr_format=3)
    session.commit("seed")
    record = _raster_record().model_copy(update={"path": str(store), "asset_paths": [str(store)]})
    store_records([*ingestion_services._load_records(), record])  # pyright: ignore[reportPrivateUsage]
    schedule_store.save_schedule(schedule_store.StoredSchedule(dataset_id="rain", cron="0 6 * * *"), create=True)
    templates = tmp_path / "templates"
    templates.mkdir()
    monkeypatch.setattr(registry_datasets, "CONFIGS_DIR", templates)
    for dataset_id, generated in (("rain", True), ("by_hand", False)):
        template = {"id": dataset_id, "name": dataset_id, "sync": {"kind": "static"}, "generated": generated}
        text = yaml.safe_dump([template])
        (templates / f"{dataset_id}.yaml").write_text(text)
    return record


@pytest.fixture
def precip_districts() -> Any:
    """A table of rows per district, read from the 'districts' feature collection."""
    return table_store.write_rows(
        dataset_id="precip_districts",
        collection_id="districts",
        rows=[_row("D1", 12.5, unit="mm", coverage=1.0)],
        dataset_name="Precipitation by district",
        period_type="monthly",
        written_at=datetime(2026, 3, 1, tzinfo=UTC),
    )


def _files(dataset_id: str) -> list[str]:
    return [found.key for found in storage.scan(layout.dataset_dir(layout.Kind(KINDS[dataset_id]), dataset_id))]


def _listed(client: TestClient) -> set[str]:
    return {dataset["dataset_id"] for dataset in client.get("/datasets").json()["items"]}


def test_a_deleted_dataset_is_gone_from_every_listing_and_its_folder_and_the_others_stay(
    client: TestClient, rain: ArtifactRecord, precip_districts: Any, tmp_path: Path
) -> None:
    assert _listed(client) == set(KINDS)
    for dataset_id, kind in KINDS.items():
        assert _files(dataset_id), dataset_id
        assert client.get(f"/stac/{kind}/{dataset_id}/collection.json").status_code == 200
    # A table folder under the raster's id, as an instance from before one id named one dataset can
    # hold: a delete removes the id's folder of every kind.
    rain_rows = layout.dataset_dir(layout.Kind.TABLE, "rain")
    staged = tmp_path / "rows.parquet"
    staged.write_bytes(b"rows")
    storage.write_file(rain_rows / "rows.parquet", staged)

    for deleted, kind in KINDS.items():
        assert client.delete(f"/datasets/{deleted}").status_code == 204, deleted
        assert client.get(f"/datasets/{deleted}").status_code == 404
        assert client.get(f"/stac/{kind}/{deleted}/collection.json").status_code == 404
        assert deleted not in {link["href"] for link in client.get("/stac/catalog.json").json()["links"]}
        assert _files(deleted) == []
        assert client.delete(f"/datasets/{deleted}").status_code == 404
        remaining = list(KINDS)[list(KINDS).index(deleted) + 1 :]
        assert _listed(client) == set(remaining)
        assert all(_files(dataset_id) for dataset_id in remaining)

    assert storage.scan(rain_rows) == []
    assert schedule_store.get_schedule("rain") is None
    assert not storage.repository_exists(layout.raster_store("rain"))
    assert sorted(path.name for path in registry_datasets.get_instance_datasets_dir().iterdir()) == ["by_hand.yaml"]
    assert client.delete("/datasets/never_ingested").status_code == 404


def test_a_dataset_is_not_deleted_while_it_is_written_or_used(
    client: TestClient, rain: ArtifactRecord, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(*named: str) -> None:
        response = client.delete("/datasets/rain")
        assert response.status_code == 409, response.text
        for name in named:
            assert f"'{name}'" in response.json()["detail"]
        assert "rain" in _listed(client)

    syncing = JobRecord(
        job_id="sync-rain",
        process_id="sync",
        status=JobStatus.RUNNING,
        created_at=rain.created_at,
        request={"dataset_id": "rain"},
    )
    jobs_store.create_job_record(syncing)
    refused("sync-rain")
    jobs_store.mutate_job_record("sync-rain", lambda job: job.model_copy(update={"status": JobStatus.SUCCESSFUL}))

    # An openEO job publishes only once its result is computed: it writes the dataset from the start.
    normal = {"process_id": "climate_normal", "arguments": {"dataset_id": "obs", "output_dataset_id": "rain"}}
    openeo_jobs.store_create_job(
        OpenEOJobRecord(
            id="normal-into-rain",
            process={"process_graph": {"normal": {**normal, "result": True}}},
            status=OpenEOJobStatus.RUNNING,
            created=rain.created_at,
        )
    )
    refused("normal-into-rain")
    openeo_jobs.store_update_job(
        "normal-into-rain", lambda job: job.model_copy(update={"status": OpenEOJobStatus.FINISHED})
    )

    lock = retention.store_lock(layout.raster_store("rain"))
    assert lock.acquire(blocking=False)
    refused()
    lock.release()

    reading = PipelineSpec.model_validate(
        {
            "id": "rain_by_district",
            "name": "Rain by district",
            "workflow": {"id": "aggregate_by_features", "arguments": {"dataset_id": "rain"}},
            "destination": {"plugin": "table", "settings": {"dataset_id": "rain_rows"}},
        }
    )
    writing = reading.model_copy(
        update={
            "id": "rows_into_rain",
            "workflow": reading.workflow.model_copy(update={"arguments": {}}),
            "destination": reading.destination.model_copy(update={"settings": {"dataset_id": "rain"}}),
        }
    )
    for spec in (reading, writing):
        pipeline_store.create_record(spec)
    # A recipe holds each dataset it reads, not only the one driving it, while the dataset it computes exists.
    recipe = recipes.Recipe(
        output="rain_anomaly",
        workflow="climate_anomaly",
        arguments={"observed_dataset_id": "obs", "normal_dataset_id": "rain", "variable": "precip"},
        refresh_on="observed_dataset_id",
    )
    monkeypatch.setattr(derivations, "list_recipes", lambda: [recipe])
    refused("rain_by_district", "rows_into_rain")
    anomaly = _raster_record("rain_anomaly").model_copy(update={"artifact_id": "a1"})
    store_records([*ingestion_services._load_records(), anomaly])  # pyright: ignore[reportPrivateUsage]
    refused("rain_by_district", "rows_into_rain", "rain_anomaly")

    for spec in (reading, writing):
        pipeline_store.delete_record(spec.id)
    assert client.delete("/datasets/rain_anomaly").status_code == 204
    assert client.delete("/datasets/rain").status_code == 204


def test_a_delete_stopped_part_way_is_finished_at_the_next_start(
    client: TestClient,
    rain: ArtifactRecord,
    monkeypatch: pytest.MonkeyPatch,
    restart_writer: Callable[[], None],
) -> None:
    removed = storage.remove_folder

    def stopped(folder: Path) -> int:
        storage.remove(layout.raster_store("rain") / "repo")
        raise OSError("the bucket went away")

    monkeypatch.setattr(storage, "remove_folder", stopped)
    response = client.delete("/datasets/rain")
    assert response.status_code == 503, response.text
    assert "deleting it again or restarting" in response.json()["detail"]
    assert client.get("/datasets/rain").status_code == 404
    assert _files("rain")
    with pytest.raises(record_store.DatasetBeingDeleted):
        store_records([*ingestion_services._load_records(), rain])  # pyright: ignore[reportPrivateUsage]

    monkeypatch.setattr(storage, "remove_folder", removed)
    restart_writer()
    writer_lease.release_all()  # stopping released the bucket's lease; the next write takes it again
    assert _files("rain") == []
    assert client.delete("/datasets/rain").status_code == 404
    store_records([*ingestion_services._load_records(), rain])  # pyright: ignore[reportPrivateUsage]
    assert "rain" in _listed(client)


@pytest.mark.parametrize("interrupted", [False, True], ids=["deleted", "finished at the next start"])
@pytest.mark.parametrize("plugins_dir", [None, "plugins"], ids=["no plugins_dir", "no rasters folder"])
def test_a_dataset_deletes_on_an_instance_without_a_template_folder(
    client: TestClient,
    precip_districts: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    plugins_dir: str | None,
    interrupted: bool,
    restart_writer: Callable[[], None],
) -> None:
    # Such an instance has no generated template to remove, so nothing stops the delete finishing,
    # whether the route finishes it or the next start does.
    config = {key: value for key, value in api_config.get_config().items() if key != "plugins_dir"}
    if plugins_dir:
        (tmp_path / plugins_dir / "tables").mkdir(parents=True)
        config["plugins_dir"] = plugins_dir
    monkeypatch.setattr(api_config, "get_config", lambda: config)
    monkeypatch.setattr(api_config, "get_config_path", lambda: tmp_path / "geoservice.yaml")

    if interrupted:
        removed = storage.remove_folder

        def stopped(folder: Path) -> int:
            raise OSError("the bucket went away")

        monkeypatch.setattr(storage, "remove_folder", stopped)
        assert client.delete("/datasets/precip_districts").status_code == 503
        monkeypatch.setattr(storage, "remove_folder", removed)
        restart_writer()
        writer_lease.release_all()  # stopping released the bucket's lease; the next write takes it again
    else:
        assert client.delete("/datasets/precip_districts").status_code == 204
    assert client.get("/datasets/precip_districts").status_code == 404
    precip_districts_again = table_store.write_rows(
        dataset_id="precip_districts", collection_id="districts", rows=[_row("D1", 1.0)], period_type="monthly"
    )
    assert precip_districts_again.dataset_id == "precip_districts"
