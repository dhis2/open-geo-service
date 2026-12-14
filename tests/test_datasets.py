from datetime import UTC, datetime
from pathlib import Path

import pytest
import xarray as xr

from open_geo_service import config as api_config
from open_geo_service import storage
from open_geo_service.features import services as feature_services
from open_geo_service.ingestions import services
from open_geo_service.ingestions.schemas import (
    ArtifactCoverage,
    ArtifactFormat,
    ArtifactPublication,
    ArtifactRecord,
    ArtifactRequestScope,
    CoverageSpatial,
    CoverageTemporal,
    DatasetDetailRecord,
    DatasetItemType,
    DatasetPublication,
    FeatureDetail,
    PublicationStatus,
)
from open_geo_service.openeo import execution
from open_geo_service.pipelines import service as pipeline_service
from open_geo_service.plugins.rasters.chirps3 import CHIRPS3DailyPlugin
from open_geo_service.publications.services import managed_dataset_id_for
from open_geo_service.shared.time import daily_period_ids
from open_geo_service.stac import provenance
from open_geo_service.storage import collection_markers, retention
from open_geo_service.tables import store as table_store

from .conftest import store_records


class _PeriodsPlugin:
    time_dim = "t"

    def __init__(self, periods: list[str]) -> None:
        self.available_periods = periods
        self.calls: list[tuple[str, str]] = []

    async def periods(self, start: str, end: str) -> list[str]:
        self.calls.append((start, end))
        return list(self.available_periods)

    def fetch_period(self, period_id: str, bbox: list[float], **params: object) -> xr.Dataset:
        raise AssertionError("planner tests must not fetch data")


class _TransactionRepo:
    def __init__(self) -> None:
        self.created: list[tuple[str, str]] = []
        self.reset: list[tuple[str, str]] = []
        self.deleted: list[str] = []
        self.calls: list[str] = []

    def lookup_branch(self, branch: str) -> str:
        assert branch == "ingest"
        return "before-ingest"

    def create_branch(self, branch: str, snapshot: str) -> None:
        self.created.append((branch, snapshot))

    def reset_branch(self, branch: str, snapshot: str) -> None:
        self.reset.append((branch, snapshot))
        self.calls.append("reset")

    def delete_branch(self, branch: str) -> None:
        self.deleted.append(branch)
        self.calls.append("delete")

    def expire_snapshots(self, older_than: object) -> set[str]:
        self.calls.append("expire")
        return set()

    def garbage_collect(self, older_than: object) -> object:
        self.calls.append("collect")
        return type("Summary", (), {"bytes_deleted": 0, "snapshots_deleted": 0})()


_storage_exists = services._artifact_storage_exists


@pytest.fixture(autouse=True)
def materialized_artifacts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(services, "_artifact_storage_exists", lambda _: True)


def _artifact(
    *,
    artifact_id: str,
    source_dataset_id: str = "chirps3_precipitation_daily",
    managed_dataset_id: str = "chirps3_precipitation_daily",
    created_at: str = "2026-01-10T00:00:00+00:00",
    end: str = "2026-01-10",
) -> ArtifactRecord:
    return ArtifactRecord(
        artifact_id=artifact_id,
        dataset_id=source_dataset_id,
        dataset_name="CHIRPS3 precipitation",
        variable="precip",
        format=ArtifactFormat.ICECHUNK,
        path="/tmp/chirps3_precipitation_daily.icechunk",
        asset_paths=["/tmp/chirps3_precipitation_daily.icechunk"],
        variables=["precip"],
        request_scope=ArtifactRequestScope(
            start="2026-01-01",
            end=end,
            bbox=(1.0, 2.0, 3.0, 4.0),
        ),
        coverage=ArtifactCoverage(
            temporal=CoverageTemporal(start="2026-01-01", end=end),
            spatial=CoverageSpatial(xmin=1.0, ymin=2.0, xmax=3.0, ymax=4.0),
        ),
        created_at=datetime.fromisoformat(created_at),
        publication=ArtifactPublication(
            status=PublicationStatus.PUBLISHED,
            collection_id=managed_dataset_id,
        ),
    )


def _dataset_detail(dataset_id: str) -> DatasetDetailRecord:
    return DatasetDetailRecord(
        dataset_id=dataset_id,
        source_dataset_id="chirps3_precipitation_daily",
        dataset_name="CHIRPS3 precipitation",
        short_name="CHIRPS3 precip",
        item_type=DatasetItemType.COVERAGE,
        variable="precip",
        period_type="daily",
        units="mm",
        resolution="5 km x 5 km",
        source="CHIRPS v3",
        source_url="https://example.com/chirps",
        extent=ArtifactCoverage(
            temporal=CoverageTemporal(start="2026-01-01", end="2026-01-11"),
            spatial=CoverageSpatial(xmin=1.0, ymin=2.0, xmax=3.0, ymax=4.0),
        ),
        last_updated=datetime(2026, 1, 11, tzinfo=UTC),
        links=[],
        publication=DatasetPublication(
            status=PublicationStatus.PUBLISHED,
            published_at=datetime(2026, 1, 11, tzinfo=UTC),
        ),
        versions=[],
    )


def test_list_datasets_groups_artifacts_by_managed_dataset_id(monkeypatch: pytest.MonkeyPatch) -> None:
    records = [
        _artifact(artifact_id="a1", created_at="2026-01-10T00:00:00+00:00", end="2026-01-10"),
        _artifact(artifact_id="a2", created_at="2026-01-11T00:00:00+00:00", end="2026-01-11"),
    ]
    monkeypatch.setattr(services, "_load_records", lambda: records)
    monkeypatch.setattr(
        services.registry_datasets,
        "get_dataset",
        lambda _: {
            "id": "chirps3_precipitation_daily",
            "name": "Precipitation rate (CHIRPS3)",
            "short_name": "CHIRPS3 precip",
            "period_type": "daily",
            "units": "mm",
            "resolution": "5 km x 5 km",
            "source": "CHIRPS v3",
            "source_url": "https://example.com/chirps",
        },
    )

    result = services.list_datasets()

    assert len(result.items) == 1
    dataset = result.items[0]
    assert dataset.dataset_id == "chirps3_precipitation_daily"
    assert dataset.source_dataset_id == "chirps3_precipitation_daily"
    # The template's current name, not the one stored at ingest, so a rename needs no re-ingest.
    assert dataset.dataset_name == "Precipitation rate (CHIRPS3)"
    assert dataset.period_type == "daily"
    assert dataset.units == "mm"
    assert dataset.extent.temporal.end == "2026-01-11"
    assert dataset.publication.status == PublicationStatus.PUBLISHED
    assert any(link.href == f"/stac/rasters/{dataset.dataset_id}/collection.json" for link in dataset.links)


def test_dataset_links_name_the_stac_collection_of_a_published_raster() -> None:
    """Not the repository itself: the collection's asset names it, with how to open it."""
    links = services._dataset_links(
        "chirps3_precipitation_daily", _artifact(artifact_id="a1"), published=_artifact(artifact_id="a1")
    )

    assert {link.rel: link.href for link in links} == {
        "self": "/datasets/chirps3_precipitation_daily",
        "stac": "/stac/rasters/chirps3_precipitation_daily/collection.json",
    }


def test_dataset_links_omit_catalogue_links_for_unpublished() -> None:
    unpublished = _artifact(artifact_id="a1")
    unpublished.publication.status = PublicationStatus.UNPUBLISHED

    # `published=None` is what "this dataset has no published artifact" looks like, which is the
    # state an unpublished-only dataset is actually in.
    links = services._dataset_links("chirps3_precipitation_daily", unpublished, published=None)

    assert all(link.rel != "stac" for link in links)


def test_the_lookup_and_the_listings_pick_the_same_published_artifact(monkeypatch: pytest.MonkeyPatch) -> None:
    """Past a newer unpublished record and one that outlived its store, to the first stored of two created at once."""
    published = _artifact(artifact_id="published", created_at="2026-01-10T00:00:00+00:00")
    twin = _artifact(artifact_id="twin", created_at="2026-01-10T00:00:00+00:00")
    unpublished = _artifact(artifact_id="unpublished", created_at="2026-01-11T00:00:00+00:00")
    unpublished.publication.status = PublicationStatus.UNPUBLISHED
    gone = _artifact(artifact_id="gone", created_at="2026-01-12T00:00:00+00:00")
    store_records([published, twin, unpublished, gone])
    monkeypatch.setattr(services, "_artifact_storage_exists", lambda artifact: artifact.artifact_id != "gone")

    latest = services.latest_published_raster_artifact("chirps3_precipitation_daily")
    assert latest is not None and latest.artifact_id == "published"
    listed = services.latest_published_raster_artifacts_by_dataset()["chirps3_precipitation_daily"]
    assert listed.artifact_id == "published"


def test_a_lookup_of_one_dataset_checks_the_storage_of_its_own_records_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each lookup returns its listing's entry for the dataset without checking another dataset's storage."""
    raster = _artifact(artifact_id="raster")
    collection = _artifact(artifact_id="collection", source_dataset_id="districts", managed_dataset_id="districts")
    collection = collection.model_copy(
        update={
            "format": ArtifactFormat.GEOPARQUET,
            "variable": None,
            "variables": [],
            "features": FeatureDetail(id_property="id", feature_count=1, primary_geometry="geometry", crs="EPSG:4326"),
        }
    )
    table = _artifact(artifact_id="table", source_dataset_id="cases", managed_dataset_id="cases")
    table = table.model_copy(update={"format": ArtifactFormat.PARQUET, "variable": None, "variables": []})
    # A newer draft of another format under the table's id, as a batch job can leave one.
    draft = _artifact(artifact_id="draft", source_dataset_id="cases", managed_dataset_id="cases").model_copy(
        update={"created_at": datetime(2026, 2, 1, tzinfo=UTC)}
    )
    draft.publication.status = PublicationStatus.UNPUBLISHED
    older = table.model_copy(update={"artifact_id": "older", "created_at": datetime(2026, 1, 1, tzinfo=UTC)})
    store_records([raster, collection, older, table, draft])
    checked: list[str] = []
    monkeypatch.setattr(services, "_artifact_storage_exists", lambda artifact: not checked.append(artifact.artifact_id))

    lookups = [
        (lambda: services.openeo_collection_artifact("chirps3_precipitation_daily"), "raster", {"raster"}),
        (lambda: execution._get_published_artifact("chirps3_precipitation_daily"), "raster", {"raster"}),
        (lambda: services.stac_eligible_artifact("districts"), "collection", {"collection"}),
        (lambda: feature_services.registered_collection("districts"), "collection", {"collection"}),
        (lambda: table_store.latest_record("cases"), "table", {"table"}),
    ]
    for lookup, expected, own_records in lookups:
        checked.clear()
        found = lookup()
        assert found is not None and found.artifact_id == expected
        assert set(checked) == own_records
    checked.clear()
    assert provenance._source_pages("chirps3_precipitation_daily", {"source_url": "https://example.com"})
    assert checked == [], "a template naming its source page reads no records"
    summary = pipeline_service.dataset_record("chirps3_precipitation_daily")
    assert checked == ["raster"]
    assert services.openeo_collection_artifacts_by_dataset()["chirps3_precipitation_daily"] == raster
    [listed] = [item for item in services.list_datasets().items if item.dataset_id == "chirps3_precipitation_daily"]
    assert summary == listed
    assert feature_services.registered_collections()["districts"] == collection


def test_a_replace_refused_while_a_reader_holds_the_file_is_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from open_geo_service.shared import persistence

    refusals = [PermissionError("held by a reader")]
    replace = persistence.os.replace

    def refuse_once(source: str, target: Path) -> None:
        if refusals:
            raise refusals.pop()
        replace(source, target)

    monkeypatch.setattr(persistence.os, "replace", refuse_once)
    persistence.atomic_text(tmp_path / "index.json", "[]")

    assert (tmp_path / "index.json").read_text(encoding="utf-8") == "[]"


def test_list_ingestions_returns_most_recent_first(monkeypatch: pytest.MonkeyPatch) -> None:
    records = [
        _artifact(artifact_id="a1", created_at="2026-01-10T00:00:00+00:00", end="2026-01-10"),
        _artifact(artifact_id="a2", created_at="2026-01-11T00:00:00+00:00", end="2026-01-11"),
    ]
    store_records(records)
    monkeypatch.setattr(
        services.registry_datasets,
        "get_dataset",
        lambda _: {
            "id": "chirps3_precipitation_daily",
            "short_name": "CHIRPS3 precip",
            "period_type": "daily",
            "units": "mm",
            "resolution": "5 km x 5 km",
            "source": "CHIRPS v3",
            "source_url": "https://example.com/chirps",
        },
    )

    result = services.list_ingestions()

    assert result.kind == "IngestionList"
    assert [item.ingestion_id for item in result.items] == ["a2", "a1"]
    assert result.items[0].dataset is not None
    assert result.items[0].dataset.dataset_id == "chirps3_precipitation_daily"


def test_managed_dataset_id_is_derived_from_dataset_id(monkeypatch: pytest.MonkeyPatch) -> None:
    artifact = _artifact(artifact_id="a1")

    assert managed_dataset_id_for(artifact) == "chirps3_precipitation_daily"


def test_mutate_records_persists_mutation(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:

    created = _artifact(artifact_id="mutated")

    def mutate(records: list[ArtifactRecord]) -> ArtifactRecord:
        records.append(created)
        return created

    result = services._mutate_records(mutate)

    assert result.artifact_id == "mutated"
    records = services._load_records()
    assert [record.artifact_id for record in records] == ["mutated"]


def test_store_artifact_records_new_coverage_for_repeated_open_ended_request(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    first = _artifact(artifact_id="first", end="2026-01-31")
    first.request_scope.end = None
    updated = _artifact(artifact_id="updated", end="2026-02-28")
    updated.request_scope.end = None
    store_records([first])

    stored = services._store_artifact_record(updated)

    assert stored.artifact_id == "updated"
    assert [record.artifact_id for record in services._load_records()] == ["first", "updated"]


def test_store_artifact_deduplicates_repeated_incremental_request_with_cumulative_coverage(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    existing = _artifact(artifact_id="existing", end="2026-01-03")
    existing.request_scope = ArtifactRequestScope(
        start="2026-01-03",
        end="2026-01-03",
        bbox=(1.0, 2.0, 3.0, 4.0),
    )
    repeated = existing.model_copy(update={"artifact_id": "repeated"}, deep=True)
    store_records([existing])

    stored = services._store_artifact_record(repeated)

    assert stored.artifact_id == "existing"
    assert [record.artifact_id for record in services._load_records()] == ["existing"]


def test_find_artifact_by_request_scope_ignores_stale_record(monkeypatch: pytest.MonkeyPatch) -> None:
    request_scope = ArtifactRequestScope(
        start="2026-01-01",
        end="2026-02-10",
        bbox=(1.0, 2.0, 3.0, 4.0),
    )
    stale_artifact = _artifact(artifact_id="stale", end="2026-02-10")
    valid_artifact = _artifact(artifact_id="valid", end="2026-02-10")
    monkeypatch.setattr(
        services,
        "_artifact_storage_exists",
        lambda record: record.artifact_id != "stale",
    )

    store_records([stale_artifact, valid_artifact])

    result = services._find_artifact_by_request_scope(
        records=[stale_artifact, valid_artifact],
        dataset_id="chirps3_precipitation_daily",
        request_scope=request_scope,
        present=services._present_copies(valid_artifact),
    )

    assert result == valid_artifact


def test_list_datasets_ignores_stale_records(monkeypatch: pytest.MonkeyPatch) -> None:
    records = [
        _artifact(artifact_id="stale", created_at="2026-01-10T00:00:00+00:00", end="2026-01-10"),
        _artifact(artifact_id="valid", created_at="2026-01-11T00:00:00+00:00", end="2026-01-11"),
    ]
    monkeypatch.setattr(services, "_load_records", lambda: records)
    monkeypatch.setattr(
        services,
        "_artifact_storage_exists",
        lambda record: record.artifact_id != "stale",
    )
    monkeypatch.setattr(
        services.registry_datasets,
        "get_dataset",
        lambda _: {
            "id": "chirps3_precipitation_daily",
            "short_name": "CHIRPS3 precip",
            "period_type": "daily",
            "units": "mm",
            "resolution": "5 km x 5 km",
            "source": "CHIRPS v3",
            "source_url": "https://example.com/chirps",
        },
    )

    result = services.list_datasets()

    assert len(result.items) == 1
    assert result.items[0].extent.temporal.end == "2026-01-11"


def test_temporal_coverage_matches_request_scope_allows_open_ended_reuse() -> None:
    request_scope = ArtifactRequestScope(
        start="2026-01-01",
        end=None,
        bbox=(1.0, 2.0, 3.0, 4.0),
    )

    assert services._temporal_coverage_matches_request_scope(
        CoverageTemporal(start="2026-01-01", end="2026-02-10"),
        request_scope,
    )


def test_temporal_coverage_matches_streaming_request_scope_requires_exact_start() -> None:
    request_scope = ArtifactRequestScope(
        start="2026-01-01",
        end="2026-02-10",
        bbox=(1.0, 2.0, 3.0, 4.0),
    )

    assert not services._temporal_coverage_matches_streaming_request_scope(
        CoverageTemporal(start="2026-01-03", end="2026-01-31"),
        request_scope,
    )


def test_plan_streaming_materialization_fills_non_adjacent_periods(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    plugin = _PeriodsPlugin(["2026-01-01", "2026-01-02", "2026-01-03"])
    monkeypatch.setattr(
        services,
        "read_committed_period_ids_ordered",
        lambda *_args, **_kwargs: ["2026-01-01"],
    )

    plan = services._plan_streaming_materialization(
        plugin=plugin,
        store_path=tmp_path / "dataset.icechunk",
        start="2026-01-03",
        end="2026-01-03",
        period_type="daily",
        overwrite=False,
        periods=None,
    )

    assert plan.action == services.SyncAction.APPEND
    assert (plan.start, plan.end) == ("2026-01-01", "2026-01-03")
    assert plan.periods == ["2026-01-02", "2026-01-03"]
    assert plugin.calls == [("2026-01-02", "2026-01-03")]


def test_plan_streaming_materialization_rematerializes_a_preceding_range(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    plugin = _PeriodsPlugin(["2026-01-01", "2026-01-02", "2026-01-03"])
    monkeypatch.setattr(
        services,
        "read_committed_period_ids_ordered",
        lambda *_args, **_kwargs: ["2026-01-03"],
    )

    plan = services._plan_streaming_materialization(
        plugin=plugin,
        store_path=tmp_path / "dataset.icechunk",
        start="2026-01-01",
        end="2026-01-01",
        period_type="daily",
        overwrite=False,
        periods=None,
    )

    assert plan.action == services.SyncAction.REMATERIALIZE
    assert (plan.start, plan.end) == ("2026-01-01", "2026-01-03")
    assert plan.periods == ["2026-01-01", "2026-01-02", "2026-01-03"]


def test_plan_streaming_materialization_rematerializes_a_gapped_store(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    plugin = _PeriodsPlugin(["2026-01-01", "2026-01-02", "2026-01-03"])
    monkeypatch.setattr(
        services,
        "read_committed_period_ids_ordered",
        lambda *_args, **_kwargs: ["2026-01-01", "2026-01-03"],
    )

    plan = services._plan_streaming_materialization(
        plugin=plugin,
        store_path=tmp_path / "dataset.icechunk",
        start="2026-01-03",
        end="2026-01-03",
        period_type="daily",
        overwrite=False,
        periods=None,
    )

    assert plan.action == services.SyncAction.REMATERIALIZE
    assert plan.periods == ["2026-01-01", "2026-01-02", "2026-01-03"]


@pytest.mark.parametrize("missing_count", [1, 5, 7])
def test_plan_streaming_materialization_reports_missing_history(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    missing_count: int,
) -> None:
    committed = daily_period_ids("2026-01-02", f"2026-01-{missing_count + 2:02d}")
    missing = committed[1:]
    plugin = _PeriodsPlugin(["2026-01-01", "2026-01-02"])
    monkeypatch.setattr(services, "read_committed_period_ids_ordered", lambda *args, **kwargs: committed)

    with pytest.raises(services.HTTPException) as exc_info:
        services._plan_streaming_materialization(
            plugin=plugin,
            store_path=tmp_path / "dataset.icechunk",
            start="2026-01-01",
            end="2026-01-01",
            period_type="daily",
            overwrite=False,
            periods=None,
        )

    assert exc_info.value.status_code == 409
    expected = ", ".join(missing[:5])
    if missing_count > 5:
        expected += f" and {missing_count - 5} more"
    assert exc_info.value.detail == (
        "Source can no longer reproduce committed period(s) required for the temporal union: " + expected
    )


def test_plan_streaming_materialization_uses_plugin_time_dimension(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    plugin = _PeriodsPlugin(["1", "2"])
    plugin.time_dim = "dayofyear"
    captured: dict[str, object] = {}

    def fake_committed(path: Path, period_type: str, *, time_dim: str) -> list[str]:
        captured.update(path=path, period_type=period_type, time_dim=time_dim)
        return ["1"]

    monkeypatch.setattr(services, "read_committed_period_ids_ordered", fake_committed)
    store_path = tmp_path / "normal.icechunk"

    plan = services._plan_streaming_materialization(
        plugin=plugin,
        store_path=store_path,
        start="1",
        end="2",
        period_type="climatology",
        overwrite=False,
        periods=None,
    )

    assert captured == {"path": store_path, "period_type": "climatology", "time_dim": "dayofyear"}
    assert plan.action == services.SyncAction.APPEND


def test_plan_streaming_materialization_accepts_date_bounds_for_climatology(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    plugin = _PeriodsPlugin([str(day) for day in range(1, 367)])
    monkeypatch.setattr(services, "read_committed_period_ids_ordered", lambda *args, **kwargs: [])

    plan = services._plan_streaming_materialization(
        plugin=plugin,
        store_path=tmp_path / "normal.icechunk",
        start="1991-01-01",
        end="2020-12-31",
        period_type="climatology",
        overwrite=False,
        periods=None,
    )

    assert (plan.start, plan.end) == ("1", "366")
    assert plan.periods == [str(day) for day in range(1, 367)]


def test_plan_streaming_materialization_completes_partial_climatology_for_date_bounds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    available = [str(day) for day in range(1, 367)]
    plugin = _PeriodsPlugin(available)
    monkeypatch.setattr(
        services,
        "read_committed_period_ids_ordered",
        lambda *args, **kwargs: [str(day) for day in range(1, 201)],
    )

    plan = services._plan_streaming_materialization(
        plugin=plugin,
        store_path=tmp_path / "normal.icechunk",
        start="1991-01-01",
        end="2020-12-31",
        period_type="climatology",
        overwrite=False,
        periods=None,
    )

    assert plan.action == services.SyncAction.APPEND
    assert (plan.start, plan.end) == ("1", "366")
    assert plan.periods == [str(day) for day in range(201, 367)]
    assert plugin.calls == [("1991-01-01", "2020-12-31")]


def test_plan_streaming_materialization_completes_partial_climatology_for_year_bounds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    available = [str(day) for day in range(1, 367)]
    plugin = _PeriodsPlugin(available)
    monkeypatch.setattr(
        services,
        "read_committed_period_ids_ordered",
        lambda *args, **kwargs: [str(day) for day in range(1, 201)],
    )

    plan = services._plan_streaming_materialization(
        plugin=plugin,
        store_path=tmp_path / "normal.icechunk",
        start="1991",
        end="2020",
        period_type="climatology",
        overwrite=False,
        periods=None,
    )

    assert plan.action == services.SyncAction.APPEND
    assert (plan.start, plan.end) == ("1", "366")
    assert plan.periods == [str(day) for day in range(201, 367)]
    assert plugin.calls == [("1991", "2020")]


def test_plan_streaming_materialization_rejects_source_gap(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    plugin = _PeriodsPlugin(["2026-01-01", "2026-01-03"])
    monkeypatch.setattr(services, "read_committed_period_ids_ordered", lambda *args, **kwargs: [])

    with pytest.raises(services.HTTPException, match="non-contiguous period sequence"):
        services._plan_streaming_materialization(
            plugin=plugin,
            store_path=tmp_path / "dataset.icechunk",
            start="2026-01-01",
            end="2026-01-03",
            period_type="daily",
            overwrite=False,
            periods=None,
        )


def test_plan_streaming_materialization_clamps_overwrite_to_source_availability(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    plugin = _PeriodsPlugin(["2026-01-01", "2026-01-02"])
    monkeypatch.setattr(
        services,
        "read_committed_period_ids_ordered",
        lambda *args, **kwargs: ["2026-01-01"],
    )

    plan = services._plan_streaming_materialization(
        plugin=plugin,
        store_path=tmp_path / "dataset.icechunk",
        start="2026-01-01",
        end="2026-01-03",
        period_type="daily",
        overwrite=True,
        periods=None,
    )

    assert plan.action == services.SyncAction.REMATERIALIZE
    assert plan.end == "2026-01-02"
    assert plan.periods == ["2026-01-01", "2026-01-02"]


def test_plan_streaming_materialization_reuses_prefetched_append_delta(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    plugin = _PeriodsPlugin([])
    monkeypatch.setattr(
        services,
        "read_committed_period_ids_ordered",
        lambda *args, **kwargs: ["2026-01-01"],
    )

    plan = services._plan_streaming_materialization(
        plugin=plugin,
        store_path=tmp_path / "dataset.icechunk",
        start="2026-01-01",
        end="2026-01-03",
        period_type="daily",
        overwrite=False,
        periods=["2026-01-02", "2026-01-03"],
    )

    assert plugin.calls == []
    assert plan.action == services.SyncAction.APPEND
    assert plan.periods == ["2026-01-02", "2026-01-03"]


def test_plan_streaming_materialization_reuses_contained_coverage_without_querying_source(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    plugin = _PeriodsPlugin([])
    monkeypatch.setattr(
        services,
        "read_committed_period_ids_ordered",
        lambda *args, **kwargs: ["2026-01-01", "2026-01-02", "2026-01-03"],
    )

    plan = services._plan_streaming_materialization(
        plugin=plugin,
        store_path=tmp_path / "dataset.icechunk",
        start="2026-01-02",
        end="2026-01-03",
        period_type="daily",
        overwrite=False,
        periods=None,
    )

    assert plugin.calls == []
    assert plan.action == services.SyncAction.NO_OP
    assert (plan.start, plan.end) == ("2026-01-01", "2026-01-03")


def test_plan_streaming_materialization_queries_only_forward_delta(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    plugin = _PeriodsPlugin(["2026-01-03", "2026-01-04"])
    monkeypatch.setattr(
        services,
        "read_committed_period_ids_ordered",
        lambda *args, **kwargs: ["2026-01-01", "2026-01-02"],
    )

    plan = services._plan_streaming_materialization(
        plugin=plugin,
        store_path=tmp_path / "dataset.icechunk",
        start="2026-01-01",
        end="2026-01-04",
        period_type="daily",
        overwrite=False,
        periods=None,
    )

    assert plugin.calls == [("2026-01-03", "2026-01-04")]
    assert plan.action == services.SyncAction.APPEND
    assert plan.periods == ["2026-01-03", "2026-01-04"]


def test_plan_streaming_materialization_treats_empty_forward_delta_as_no_op(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    plugin = _PeriodsPlugin([])
    monkeypatch.setattr(
        services,
        "read_committed_period_ids_ordered",
        lambda *args, **kwargs: ["2026-01-01", "2026-01-02"],
    )

    plan = services._plan_streaming_materialization(
        plugin=plugin,
        store_path=tmp_path / "dataset.icechunk",
        start="2026-01-01",
        end="2026-01-04",
        period_type="daily",
        overwrite=False,
        periods=None,
    )

    assert plugin.calls == [("2026-01-03", "2026-01-04")]
    assert plan.action == services.SyncAction.NO_OP
    assert (plan.start, plan.end) == ("2026-01-01", "2026-01-02")


def test_create_artifact_reuses_existing_artifact_for_no_op_request(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dataset: dict[str, object] = {
        "id": "chirps3_precipitation_daily",
        "name": "Total precipitation (CHIRPS3)",
        "variable": "precip",
        "period_type": "daily",
        "ingestion": {"plugin": "example.Plugin"},
    }
    store_path = tmp_path / "chirps3_precipitation_daily.icechunk"
    store_path.mkdir()
    plugin = _PeriodsPlugin([])
    existing = _artifact(artifact_id="existing", end="2026-01-03")

    monkeypatch.setattr(services, "_load_streaming_plugin", lambda *args, **kwargs: plugin)
    monkeypatch.setattr(services.downloader, "get_icechunk_path", lambda _: store_path)
    monkeypatch.setattr(
        services,
        "read_committed_period_ids_ordered",
        lambda *args, **kwargs: ["2026-01-01", "2026-01-02", "2026-01-03"],
    )
    monkeypatch.setattr(services, "get_latest_artifact_for_dataset_or_404", lambda _: existing)
    monkeypatch.setattr(
        services,
        "run_streaming_ingest_sync",
        lambda **kwargs: pytest.fail("a no-op request must not run ingestion"),
    )

    result = services.create_artifact(
        dataset=dataset,
        start="2026-01-02",
        end="2026-01-03",
        bbox=[1.0, 2.0, 3.0, 4.0],
        country_code=None,
        overwrite=False,
        publish=False,
    )

    assert result is existing
    assert plugin.calls == []


def test_create_artifact_refreshes_stale_record_when_no_op_normalization_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    dataset: dict[str, object] = {
        "id": "chirps3_precipitation_daily",
        "name": "Total precipitation (CHIRPS3)",
        "variable": "precip",
        "period_type": "daily",
        "ingestion": {"plugin": "example.Plugin"},
    }
    store_path = tmp_path / "chirps3_precipitation_daily.icechunk"
    store_path.mkdir()
    stale = _artifact(artifact_id="stale", end="2026-01-02")
    stored: list[ArtifactRecord] = []
    monkeypatch.setattr(services, "_load_streaming_plugin", lambda *args, **kwargs: _PeriodsPlugin([]))
    monkeypatch.setattr(services.downloader, "get_icechunk_path", lambda _: store_path)
    monkeypatch.setattr(
        services,
        "read_committed_period_ids_ordered",
        lambda *args, **kwargs: ["2026-01-01", "2026-01-02", "2026-01-03"],
    )
    monkeypatch.setattr(services, "get_latest_artifact_for_dataset_or_404", lambda _: stale)
    monkeypatch.setattr(
        services,
        "get_data_coverage_for_paths",
        lambda *args, **kwargs: {
            "coverage": {
                "temporal": {"start": "2026-01-01", "end": "2026-01-03"},
                "spatial": {"xmin": 1.0, "ymin": 2.0, "xmax": 3.0, "ymax": 4.0},
            }
        },
    )
    monkeypatch.setattr(
        services, "_maybe_build_pyramid", lambda *args, **kwargs: services._StoreNormalizationResult(completed=False)
    )
    monkeypatch.setattr(services, "_upsert_artifact_record", lambda record, **kwargs: stored.append(record) or record)

    result = services.create_artifact(
        dataset=dataset,
        start="2026-01-02",
        end="2026-01-03",
        bbox=[1.0, 2.0, 3.0, 4.0],
        country_code=None,
        overwrite=False,
        publish=False,
    )

    assert result.coverage.temporal.end == "2026-01-03"
    assert stored == [result]


def test_create_artifact_uses_streaming_plugin_for_direct_ingest(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dataset: dict[str, object] = {
        "id": "chirps3_precipitation_daily",
        "name": "Total precipitation (CHIRPS3)",
        "variable": "precip",
        "period_type": "daily",
        "ingestion": {
            "plugin": "open_geo_service.plugins.rasters.chirps3.CHIRPS3DailyPlugin",
            "params": {"stage": "final"},
        },
    }
    store_path = tmp_path / "chirps3_precipitation_daily.icechunk"
    store_path.mkdir()

    plugin = _PeriodsPlugin(["2026-01-01", "2026-01-02", "2026-01-03"])
    captured: dict[str, object] = {}

    def fake_load_streaming_plugin(plugin_path: str, *, params: dict[str, object], static: bool = False) -> object:
        captured["plugin_path"] = plugin_path
        captured["params"] = params
        return plugin

    monkeypatch.setattr(services, "_load_streaming_plugin", fake_load_streaming_plugin)
    monkeypatch.setattr(services.downloader, "get_icechunk_path", lambda _: store_path)

    def fake_run_streaming_ingest_sync(**kwargs: object) -> object:
        captured["run"] = kwargs
        return type("Result", (), {"periods_written": 1, "held_back": [], "refreshed_indices": []})()

    monkeypatch.setattr(services, "run_streaming_ingest_sync", fake_run_streaming_ingest_sync)

    def fake_get_data_coverage_for_paths(
        dataset_arg: dict[str, object],
        *,
        zarr_path: str | None = None,
        icechunk_path: str | None = None,
        branch: str = "ingest",
    ) -> dict[str, object]:
        captured["dataset_id"] = dataset_arg["id"]
        captured["zarr_path"] = zarr_path
        captured["icechunk_path"] = icechunk_path
        return {
            "coverage": {
                "temporal": {"start": "2026-01-01", "end": "2026-01-03"},
                "spatial": {"xmin": 1.0, "ymin": 2.0, "xmax": 3.0, "ymax": 4.0},
            }
        }

    monkeypatch.setattr(services, "get_data_coverage_for_paths", fake_get_data_coverage_for_paths)
    monkeypatch.setattr(services, "_upsert_artifact_record", lambda record, **_: record)

    artifact = services.create_artifact(
        dataset=dataset,
        start="2026-01-01",
        end="2026-01-03",
        bbox=[1.0, 2.0, 3.0, 4.0],
        country_code=None,
        overwrite=False,
        publish=False,
    )

    assert captured["plugin_path"] == "open_geo_service.plugins.rasters.chirps3.CHIRPS3DailyPlugin"
    assert captured["params"] == {"stage": "final"}
    assert captured["dataset_id"] == "chirps3_precipitation_daily"
    assert captured["zarr_path"] is None
    assert captured["icechunk_path"] == str(store_path.resolve())
    assert captured["run"] == {
        "plugin": plugin,
        "params": {"stage": "final"},
        "dataset": dataset,
        "bbox": [1.0, 2.0, 3.0, 4.0],
        "start": "2026-01-01",
        "end": "2026-01-03",
        "store_path": store_path,
        "period_type": "daily",
        "on_progress": None,
        "is_cancel_requested": None,
        "save_cursor": None,
        "periods": ["2026-01-01", "2026-01-02", "2026-01-03"],
        "committed_periods": [],
        "branch": "ingest",
        "replace": False,
        "refresh_periods": [],
    }
    assert artifact.format == ArtifactFormat.ICECHUNK
    assert artifact.path == str(store_path.resolve())
    assert artifact.asset_paths == [str(store_path.resolve())]


def test_create_artifact_uses_streaming_plugin_for_store_based_sync(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dataset: dict[str, object] = {
        "id": "chirps3_precipitation_daily",
        "name": "Total precipitation (CHIRPS3)",
        "variable": "precip",
        "period_type": "daily",
        "ingestion": {
            "plugin": "open_geo_service.plugins.rasters.chirps3.CHIRPS3DailyPlugin",
            "params": {"stage": "final"},
        },
    }
    store_path = tmp_path / "chirps3_precipitation_daily.icechunk"
    store_path.mkdir()

    plugin = _PeriodsPlugin(daily_period_ids("2026-01-01", "2026-02-10"))
    captured: dict[str, object] = {}

    monkeypatch.setattr(services, "_load_streaming_plugin", lambda *args, **kwargs: plugin)
    monkeypatch.setattr(services.downloader, "get_icechunk_path", lambda _: store_path)

    def fake_run_streaming_ingest_sync(**kwargs: object) -> object:
        captured["run"] = kwargs
        return type("Result", (), {"periods_written": 2, "held_back": [], "refreshed_indices": []})()

    monkeypatch.setattr(services, "run_streaming_ingest_sync", fake_run_streaming_ingest_sync)
    monkeypatch.setattr(
        services,
        "get_data_coverage_for_paths",
        lambda *args, **kwargs: {
            "coverage": {
                "temporal": {"start": "2026-01-01", "end": "2026-02-10"},
                "spatial": {"xmin": 1.0, "ymin": 2.0, "xmax": 3.0, "ymax": 4.0},
            }
        },
    )
    monkeypatch.setattr(services, "_upsert_artifact_record", lambda record, **_: record)

    artifact = services.create_artifact(
        dataset=dataset,
        start="2026-01-01",
        end="2026-02-10",
        download_start="2026-02-01",
        download_end="2026-02-10",
        bbox=[1.0, 2.0, 3.0, 4.0],
        country_code=None,
        overwrite=False,
        publish=False,
    )

    run_kwargs = captured["run"]
    assert isinstance(run_kwargs, dict)
    assert run_kwargs["plugin"] is plugin
    assert run_kwargs["params"] == {"stage": "final"}
    assert run_kwargs["dataset"] == dataset
    assert run_kwargs["bbox"] == [1.0, 2.0, 3.0, 4.0]
    assert run_kwargs["start"] == "2026-01-01"
    assert run_kwargs["end"] == "2026-02-10"
    assert run_kwargs["store_path"] == store_path
    assert run_kwargs["period_type"] == "daily"
    assert artifact.format == ArtifactFormat.ICECHUNK
    assert artifact.coverage.temporal.end == "2026-02-10"


def test_create_artifact_appends_a_contiguous_union_and_preserves_request_provenance(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dataset: dict[str, object] = {
        "id": "chirps3_precipitation_daily",
        "name": "Total precipitation (CHIRPS3)",
        "variable": "precip",
        "period_type": "daily",
        "ingestion": {"plugin": "example.Plugin"},
    }
    store_path = tmp_path / "chirps3_precipitation_daily.icechunk"
    store_path.mkdir()
    plugin = _PeriodsPlugin(["2026-01-01", "2026-01-02", "2026-01-03"])
    transaction_repo = _TransactionRepo()
    captured: dict[str, object] = {}

    monkeypatch.setattr(services, "_load_streaming_plugin", lambda *args, **kwargs: plugin)
    monkeypatch.setattr(services.downloader, "get_icechunk_path", lambda _: store_path)
    monkeypatch.setattr(
        services,
        "read_committed_period_ids_ordered",
        lambda *_args, **_kwargs: ["2026-01-01"],
    )
    monkeypatch.setattr(storage, "open_or_create_repository", lambda _: transaction_repo)
    monkeypatch.setattr(retention, "open_or_create_repository", lambda _: transaction_repo)
    monkeypatch.setattr(
        services,
        "_maybe_build_pyramid",
        lambda *_args, **_kwargs: services._StoreNormalizationResult(completed=True),
    )
    monkeypatch.setattr(services, "_upsert_artifact_record", lambda record, **_: record)

    def fake_ingest(**kwargs: object) -> object:
        captured.update(kwargs)
        return type("Result", (), {"periods_written": 2, "held_back": [], "refreshed_indices": []})()

    monkeypatch.setattr(services, "run_streaming_ingest_sync", fake_ingest)
    monkeypatch.setattr(
        services,
        "get_data_coverage_for_paths",
        lambda *args, **kwargs: {
            "coverage": {
                "temporal": {"start": "2026-01-01", "end": "2026-01-03"},
                "spatial": {"xmin": 1.0, "ymin": 2.0, "xmax": 3.0, "ymax": 4.0},
            }
        },
    )

    artifact = services.create_artifact(
        dataset=dataset,
        start="2026-01-03",
        end="2026-01-03",
        bbox=[1.0, 2.0, 3.0, 4.0],
        country_code=None,
        overwrite=False,
        publish=False,
    )

    assert captured["start"] == "2026-01-01"
    assert captured["end"] == "2026-01-03"
    assert captured["periods"] == ["2026-01-02", "2026-01-03"]
    assert captured["store_path"] == store_path
    assert artifact.coverage.temporal == CoverageTemporal(start="2026-01-01", end="2026-01-03")
    assert artifact.request_scope.start == "2026-01-03"
    assert artifact.request_scope.end == "2026-01-03"
    assert transaction_repo.reset == []
    assert transaction_repo.deleted == [transaction_repo.created[0][0]]


def test_create_artifact_rolls_back_append_when_pyramid_rebuild_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dataset: dict[str, object] = {
        "id": "chirps3_precipitation_daily",
        "name": "Total precipitation (CHIRPS3)",
        "variable": "precip",
        "period_type": "daily",
        "ingestion": {"plugin": "example.Plugin"},
    }
    monkeypatch.setattr(api_config, "get_data_root", lambda: tmp_path)
    store_path = tmp_path / "chirps3_precipitation_daily.icechunk"
    store_path.mkdir()
    transaction_repo = _TransactionRepo()
    stored_records: list[ArtifactRecord] = []

    monkeypatch.setattr(
        services,
        "_load_streaming_plugin",
        lambda *args, **kwargs: _PeriodsPlugin(daily_period_ids("2026-01-01", "2026-01-03")),
    )
    monkeypatch.setattr(services.downloader, "get_icechunk_path", lambda _: store_path)
    monkeypatch.setattr(
        services,
        "_plan_streaming_materialization",
        lambda **_: services._StreamingMaterializationPlan(
            action=services.SyncAction.APPEND,
            start="2026-01-01",
            end="2026-01-02",
            periods=["2026-01-01", "2026-01-02"],
            has_committed_periods=True,
        ),
    )
    monkeypatch.setattr(storage, "open_or_create_repository", lambda _: transaction_repo)
    monkeypatch.setattr(retention, "open_or_create_repository", lambda _: transaction_repo)
    monkeypatch.setattr(
        services,
        "run_streaming_ingest_sync",
        lambda **_: type("Result", (), {"periods_written": 1, "held_back": [], "refreshed_indices": []})(),
    )
    monkeypatch.setattr(
        services,
        "get_data_coverage_for_paths",
        lambda *args, **kwargs: {
            "coverage": {
                "temporal": {"start": "2026-01-01", "end": "2026-01-02"},
                "spatial": {"xmin": 1.0, "ymin": 2.0, "xmax": 3.0, "ymax": 4.0},
            }
        },
    )
    monkeypatch.setattr(
        services,
        "_maybe_build_pyramid",
        lambda *_args, **_kwargs: services._StoreNormalizationResult(completed=False),
    )
    monkeypatch.setattr(
        services,
        "_upsert_artifact_record",
        lambda record, **_: stored_records.append(record) or record,
    )

    with pytest.raises(RuntimeError, match="dataset update was rolled back"):
        services.create_artifact(
            dataset=dataset,
            start="2026-01-02",
            end="2026-01-02",
            bbox=[1.0, 2.0, 3.0, 4.0],
            country_code=None,
            overwrite=False,
            publish=False,
        )

    assert transaction_repo.reset == [("ingest", "before-ingest")]
    assert transaction_repo.deleted == [transaction_repo.created[0][0]]
    # The attempt's commits are unreachable after the reset, and are collected once the
    # rollback branch no longer pins them.
    assert transaction_repo.calls == ["reset", "delete", "expire", "collect"]
    # The retention window kept the attempt's recent commits, so a later collection is pending.
    assert collection_markers.marked_at(retention.dataset_of(Path(store_path))) is not None
    assert stored_records == []


def test_create_artifact_preserves_partial_append_when_fetch_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    dataset: dict[str, object] = {
        "id": "chirps3_precipitation_daily",
        "name": "Total precipitation (CHIRPS3)",
        "variable": "precip",
        "period_type": "daily",
        "ingestion": {"plugin": "example.Plugin"},
    }
    store_path = tmp_path / "chirps3_precipitation_daily.icechunk"
    store_path.mkdir()
    transaction_repo = _TransactionRepo()
    monkeypatch.setattr(services, "_load_streaming_plugin", lambda *args, **kwargs: _PeriodsPlugin(["2026-01-02"]))
    monkeypatch.setattr(services.downloader, "get_icechunk_path", lambda _: store_path)
    monkeypatch.setattr(services, "read_committed_period_ids_ordered", lambda *args, **kwargs: ["2026-01-01"])
    monkeypatch.setattr(storage, "open_or_create_repository", lambda _: transaction_repo)
    monkeypatch.setattr(retention, "open_or_create_repository", lambda _: transaction_repo)
    monkeypatch.setattr(
        services,
        "run_streaming_ingest_sync",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("transient fetch failure")),
    )

    with pytest.raises(RuntimeError, match="transient fetch failure"):
        services.create_artifact(
            dataset=dataset,
            start="2026-01-01",
            end="2026-01-02",
            bbox=[1.0, 2.0, 3.0, 4.0],
            country_code=None,
            overwrite=False,
            publish=False,
        )

    assert transaction_repo.reset == []
    assert transaction_repo.deleted == [transaction_repo.created[0][0]]


def test_create_artifact_forwards_country_code_to_streaming_plugin(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dataset: dict[str, object] = {
        "id": "worldpop_population_yearly",
        "name": "Total population (WorldPop Global2)",
        "variable": "pop_total",
        "period_type": "yearly",
        "ingestion": {
            "plugin": "open_geo_service.plugins.rasters.worldpop.WorldPopYearlyPlugin",
            "params": {"version": "global2"},
        },
    }
    plugin = _PeriodsPlugin(["2020", "2021", "2022"])
    store_path = tmp_path / "worldpop_population_yearly.icechunk"
    captured: dict[str, object] = {}

    def fake_load_streaming_plugin(plugin_path: str, *, params: dict[str, object], static: bool = False) -> object:
        captured["plugin_path"] = plugin_path
        captured["params"] = dict(params)
        return plugin

    monkeypatch.setattr(services, "_load_streaming_plugin", fake_load_streaming_plugin)
    monkeypatch.setattr(services.downloader, "get_icechunk_path", lambda _: store_path)
    monkeypatch.setattr(
        services,
        "run_streaming_ingest_sync",
        lambda **kwargs: (
            captured.update({"run": kwargs})
            or type("Result", (), {"periods_written": 1, "held_back": [], "refreshed_indices": []})()
        ),
    )
    monkeypatch.setattr(
        services,
        "get_data_coverage_for_paths",
        lambda *args, **kwargs: {
            "coverage": {
                "temporal": {"start": "2020", "end": "2022"},
                "spatial": {"xmin": 1.0, "ymin": 2.0, "xmax": 3.0, "ymax": 4.0},
            }
        },
    )
    monkeypatch.setattr(services, "_upsert_artifact_record", lambda record, **_: record)

    services.create_artifact(
        dataset=dataset,
        start="2020",
        end="2022",
        bbox=[1.0, 2.0, 3.0, 4.0],
        country_code="SLE",
        overwrite=False,
        publish=False,
    )

    assert captured["plugin_path"] == "open_geo_service.plugins.rasters.worldpop.WorldPopYearlyPlugin"
    assert captured["params"] == {"version": "global2", "country_code": "SLE"}
    run_kwargs = captured["run"]
    assert isinstance(run_kwargs, dict)
    assert run_kwargs["params"] == {"version": "global2", "country_code": "SLE"}
    assert run_kwargs["dataset"] == dataset


def test_load_streaming_plugin_rejects_non_callable_symbol() -> None:
    with pytest.raises(
        services.HTTPException,
        match="Failed to load ingestion.plugin 'open_geo_service.ingestions.services.logger'",
    ):
        services._load_streaming_plugin(
            "open_geo_service.ingestions.services.logger",
            params={},
        )


def test_load_streaming_plugin_rejects_symbol_outside_plugin_protocol(monkeypatch: pytest.MonkeyPatch) -> None:
    class _NotAPlugin:
        def __init__(self, **kwargs: object) -> None:
            self.kwargs = kwargs

    monkeypatch.setattr(services, "_NotAPlugin", _NotAPlugin, raising=False)

    with pytest.raises(
        services.HTTPException,
        match="Failed to load ingestion.plugin 'open_geo_service.ingestions.services._NotAPlugin'",
    ):
        services._load_streaming_plugin(
            "open_geo_service.ingestions.services._NotAPlugin",
            params={"stage": "final"},
        )


def test_load_streaming_plugin_filters_runtime_only_params_for_constructor() -> None:
    plugin = services._load_streaming_plugin(
        "open_geo_service.plugins.rasters.chirps3.CHIRPS3DailyPlugin",
        params={"stage": "final", "country_code": "SLE"},
    )

    assert isinstance(plugin, CHIRPS3DailyPlugin)
    assert plugin.stage == "final"


def test_create_artifact_allows_streaming_coverage_clamped_to_source_availability(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dataset: dict[str, object] = {
        "id": "chirps3_precipitation_daily",
        "name": "Total precipitation (CHIRPS3)",
        "variable": "precip",
        "period_type": "daily",
        "ingestion": {
            "plugin": "open_geo_service.plugins.rasters.chirps3.CHIRPS3DailyPlugin",
        },
    }
    store_path = tmp_path / "chirps3_precipitation_daily.icechunk"
    store_path.mkdir()

    monkeypatch.setattr(
        services,
        "_load_streaming_plugin",
        lambda *args, **kwargs: _PeriodsPlugin(daily_period_ids("2026-01-01", "2026-01-31")),
    )
    monkeypatch.setattr(services.downloader, "get_icechunk_path", lambda _: store_path)
    monkeypatch.setattr(
        services,
        "run_streaming_ingest_sync",
        lambda **kwargs: type("Result", (), {"periods_written": 1, "held_back": [], "refreshed_indices": []})(),
    )
    monkeypatch.setattr(services, "_upsert_artifact_record", lambda record, **_: record)

    def fake_get_data_coverage_for_paths(
        dataset_arg: dict[str, object],
        *,
        zarr_path: str | None = None,
        icechunk_path: str | None = None,
        branch: str = "ingest",
    ) -> dict[str, object]:
        assert dataset_arg["id"] == "chirps3_precipitation_daily"
        assert zarr_path is None
        assert icechunk_path == str(store_path.resolve())
        return {
            "coverage": {
                "temporal": {"start": "2026-01-01", "end": "2026-01-31"},
                "spatial": {"xmin": 1.0, "ymin": 2.0, "xmax": 3.0, "ymax": 4.0},
            }
        }

    monkeypatch.setattr(services, "get_data_coverage_for_paths", fake_get_data_coverage_for_paths)

    artifact = services.create_artifact(
        dataset=dataset,
        start="2026-01-01",
        end="2026-02-03",
        bbox=[1.0, 2.0, 3.0, 4.0],
        country_code=None,
        overwrite=False,
        publish=False,
    )

    assert artifact.coverage.temporal.start == "2026-01-01"
    assert artifact.coverage.temporal.end == "2026-01-31"
    assert artifact.request_scope.start == "2026-01-01"
    # Request scope is provenance; realized, source-clamped coverage is recorded separately.
    assert artifact.request_scope.end == "2026-02-03"


def test_create_artifact_rejects_streaming_coverage_with_late_start(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dataset: dict[str, object] = {
        "id": "chirps3_precipitation_daily",
        "name": "Total precipitation (CHIRPS3)",
        "variable": "precip",
        "period_type": "daily",
        "ingestion": {
            "plugin": "open_geo_service.plugins.rasters.chirps3.CHIRPS3DailyPlugin",
        },
    }
    store_path = tmp_path / "chirps3_precipitation_daily.icechunk"
    store_path.mkdir()

    monkeypatch.setattr(
        services,
        "_load_streaming_plugin",
        lambda *args, **kwargs: _PeriodsPlugin(daily_period_ids("2026-01-01", "2026-01-31")),
    )
    monkeypatch.setattr(services.downloader, "get_icechunk_path", lambda _: store_path)
    monkeypatch.setattr(
        services,
        "run_streaming_ingest_sync",
        lambda **kwargs: type("Result", (), {"periods_written": 1, "held_back": [], "refreshed_indices": []})(),
    )
    monkeypatch.setattr(services, "_upsert_artifact_record", lambda record, **_: record)
    monkeypatch.setattr(
        services,
        "get_data_coverage_for_paths",
        lambda *args, **kwargs: {
            "coverage": {
                "temporal": {"start": "2026-01-03", "end": "2026-01-31"},
                "spatial": {"xmin": 1.0, "ymin": 2.0, "xmax": 3.0, "ymax": 4.0},
            }
        },
    )

    with pytest.raises(services.HTTPException, match="coverage does not match the planned contiguous scope"):
        services.create_artifact(
            dataset=dataset,
            start="2026-01-01",
            end="2026-02-03",
            bbox=[1.0, 2.0, 3.0, 4.0],
            country_code=None,
            overwrite=False,
            publish=False,
        )


def test_create_artifact_returns_409_when_streaming_plugin_has_no_periods(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dataset: dict[str, object] = {
        "id": "chirps3_precipitation_daily",
        "name": "Total precipitation (CHIRPS3)",
        "variable": "precip",
        "period_type": "daily",
        "ingestion": {
            "plugin": "open_geo_service.plugins.rasters.chirps3.CHIRPS3DailyPlugin",
        },
    }
    store_path = tmp_path / "chirps3_precipitation_daily.icechunk"

    monkeypatch.setattr(services, "_load_streaming_plugin", lambda *args, **kwargs: _PeriodsPlugin([]))
    monkeypatch.setattr(services.downloader, "get_icechunk_path", lambda _: store_path)
    monkeypatch.setattr(
        services,
        "run_streaming_ingest_sync",
        lambda **kwargs: type("Result", (), {"periods_written": 0, "held_back": [], "refreshed_indices": []})(),
    )

    with pytest.raises(services.HTTPException, match="Source has no data for the requested temporal scope"):
        services.create_artifact(
            dataset=dataset,
            start="2026-02-01",
            end="2026-02-03",
            bbox=[1.0, 2.0, 3.0, 4.0],
            country_code=None,
            overwrite=False,
            publish=False,
        )


def test_create_artifact_rejects_missing_plugin_definition() -> None:
    """A 4xx, not a 5xx (CLIM-912). A template with no `ingestion.plugin` is not broken — half
    the shipped catalogue is produced by a workflow rather than fetched — so naming one is a
    client error, and a 500 both misreports it and invites a retry that cannot succeed."""
    dataset: dict[str, object] = {
        "id": "broken_dataset",
        "name": "Broken dataset",
        "variable": "value",
        "period_type": "daily",
        "ingestion": {},
    }

    with pytest.raises(services.HTTPException) as exc_info:
        services.create_artifact(
            dataset=dataset,
            start="2026-01-01",
            end="2026-01-10",
            bbox=[1.0, 2.0, 3.0, 4.0],
            country_code=None,
            overwrite=False,
            publish=False,
        )

    assert exc_info.value.status_code == 400
    assert "cannot be ingested" in str(exc_info.value.detail)
    assert "broken_dataset" in str(exc_info.value.detail)
    assert "ingestion.plugin" in str(exc_info.value.detail)


def test_create_artifact_rejects_partial_download_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    dataset: dict[str, object] = {
        "id": "chirps3_precipitation_daily",
        "name": "Total precipitation (CHIRPS3)",
        "variable": "precip",
        "period_type": "daily",
        # An ingestable template: the scope validation under test runs after the check that
        # the dataset has a source at all (CLIM-912), so a bare template never reaches it.
        "ingestion": {"plugin": "open_geo_service.plugins.rasters.chirps3"},
    }

    with pytest.raises(services.HTTPException) as exc_info:
        services.create_artifact(
            dataset=dataset,
            start="2026-01-01",
            end="2026-02-10",
            download_start=None,
            download_end="2026-02-10",
            bbox=[1.0, 2.0, 3.0, 4.0],
            country_code=None,
            overwrite=False,
            publish=False,
        )

    assert exc_info.value.status_code == 400
    assert "download_start and download_end must either both be provided or both be omitted" in str(
        exc_info.value.detail
    )


def test_create_artifact_rejects_download_scope_outside_request_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    dataset: dict[str, object] = {
        "id": "chirps3_precipitation_daily",
        "name": "Total precipitation (CHIRPS3)",
        "variable": "precip",
        "period_type": "daily",
        # An ingestable template: the scope validation under test runs after the check that
        # the dataset has a source at all (CLIM-912), so a bare template never reaches it.
        "ingestion": {"plugin": "open_geo_service.plugins.rasters.chirps3"},
    }

    with pytest.raises(services.HTTPException) as exc_info:
        services.create_artifact(
            dataset=dataset,
            start="2026-01-01",
            end="2026-02-10",
            download_start="2026-02-01",
            download_end="2026-02-11",
            bbox=[1.0, 2.0, 3.0, 4.0],
            country_code=None,
            overwrite=False,
            publish=False,
        )

    assert exc_info.value.status_code == 400
    assert "download_end must be less than or equal to end" in str(exc_info.value.detail)
