"""Rolling source ingestion preserves committed history without refetching it."""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import icechunk
import numpy as np
import pytest
import xarray as xr
import zarr

from open_geo_service import storage
from open_geo_service.data_accessor.services.accessor import open_icechunk_dataset
from open_geo_service.ingestions import processes, services, sync_engine
from open_geo_service.ingestions.schemas import ArtifactStatistics, ArtifactVersion, CoverageTemporal, SyncAction
from open_geo_service.openeo import execution as openeo_execution
from open_geo_service.shared.branches import WRITE_BRANCH
from open_geo_service.shared.provisional import FETCHED_AT
from open_geo_service.storage import retention
from open_geo_service.streaming import BaseDatasetPlugin, normalize_period, orchestrator
from open_geo_service.streaming import store as streaming_store
from open_geo_service.streaming.store import published_snapshot, read_fetched_at

from .conftest import store_records


class _RollingPlugin(BaseDatasetPlugin):
    def __init__(self) -> None:
        self.available = ["2026-01-01", "2026-01-02"]
        self.queries: list[tuple[str, str]] = []
        self.fetched: list[str] = []
        # A source with a preliminary product: final values are the day plus 100.
        self.final = False
        # Periods the source lists before it has values for them.
        self.empty: set[str] = set()

    async def periods(self, start: str, end: str) -> list[str]:
        self.queries.append((start, end))
        return [period for period in self.available if start <= period <= end]

    def fetch_period(self, period_id: str, bbox: list[float], **params: object) -> xr.Dataset:
        assert period_id in self.available, "Retired source periods must not be fetched"
        self.fetched.append(period_id)
        data = xr.DataArray(
            np.full(
                (2, 2),
                np.nan if period_id in self.empty else int(period_id[-2:]) + (100 if self.final else 0),
                dtype="float32",
            ),
            dims=("y", "x"),
            coords={"y": [3.5, 2.5], "x": [1.5, 2.5]},
        )
        return normalize_period(data, variable="precip", period=period_id)


@pytest.fixture
def rolling_store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[_RollingPlugin, dict[str, object], Path]:
    plugin = _RollingPlugin()
    dataset: dict[str, object] = {
        "id": "rolling_precip",
        "name": "Rolling precipitation",
        "variable": "precip",
        "period_type": "daily",
        "ingestion": {"plugin": "example.RollingPlugin"},
    }
    store_path = tmp_path / "rolling.icechunk"
    monkeypatch.setattr(services, "_load_streaming_plugin", lambda *args, **kwargs: plugin)
    monkeypatch.setattr(services.downloader, "get_icechunk_path", lambda _: store_path)

    return plugin, dataset, store_path


def test_materialization_stamps_a_declared_release_version(
    rolling_store: tuple[_RollingPlugin, dict[str, object], Path],
) -> None:
    """A release template's declared version reaches the persisted record.

    Planner tests build ArtifactRecord directly, so without this the assignment in
    create_artifact could be dropped and every newly materialized release artifact would
    silently carry version=None while those tests still passed.
    """
    _, dataset, _ = rolling_store
    dataset["sync"] = {"kind": "release", "version": {"value": "R2025A", "authority": "worldpop"}}

    artifact = services.create_artifact(
        dataset=dataset,
        start="2026-01-01",
        end="2026-01-02",
        bbox=[1.0, 2.0, 3.0, 4.0],
        country_code=None,
        overwrite=False,
        publish=False,
    )

    assert artifact.version == ArtifactVersion(value="R2025A", authority="worldpop")
    assert services._load_records()[-1].version == ArtifactVersion(value="R2025A", authority="worldpop")


def test_materialization_leaves_a_temporal_dataset_without_a_version(
    rolling_store: tuple[_RollingPlugin, dict[str, object], Path],
) -> None:
    """A temporal dataset has no release identity, however many periods it appends."""
    _, dataset, _ = rolling_store
    dataset["sync"] = {"kind": "temporal"}

    artifact = services.create_artifact(
        dataset=dataset,
        start="2026-01-01",
        end="2026-01-02",
        bbox=[1.0, 2.0, 3.0, 4.0],
        country_code=None,
        overwrite=False,
        publish=False,
    )

    assert artifact.version is None
    assert services._load_records()[-1].version is None


@pytest.mark.parametrize("request_start", ["2026-01-01", "2026-01-04"])
def test_forward_ingestion_preserves_retired_source_history(
    rolling_store: tuple[_RollingPlugin, dict[str, object], Path], request_start: str
) -> None:
    plugin, dataset, store_path = rolling_store

    def ingest(start: str, end: str) -> services.ArtifactRecord:
        return services.create_artifact(
            dataset=dataset,
            start=start,
            end=end,
            bbox=[1.0, 2.0, 3.0, 4.0],
            country_code=None,
            overwrite=False,
            publish=False,
        )

    ingest("2026-01-01", "2026-01-02")
    plugin.available = ["2026-01-03", "2026-01-04"]
    artifact = ingest(request_start, "2026-01-04")

    assert plugin.queries == [("2026-01-01", "2026-01-02"), ("2026-01-03", "2026-01-04")]
    assert plugin.fetched == ["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04"]
    assert artifact.coverage.temporal == CoverageTemporal(start="2026-01-01", end="2026-01-04")
    assert artifact.request_scope.start == request_start
    assert services._load_records()[-1].coverage == artifact.coverage
    with open_icechunk_dataset(store_path) as stored:
        assert stored["precip"][:, 0, 0].values.tolist() == [1.0, 2.0, 3.0, 4.0]

    # A gap in the missing delta must still fail before any data is written.
    repo = storage.open_or_create_repository(store_path)
    snapshot = repo.lookup_branch("ingest")
    plugin.available = ["2026-01-06"]
    with pytest.raises(services.HTTPException, match="contiguous sequence beginning at 2026-01-05"):
        ingest("2026-01-06", "2026-01-06")

    # Extending backwards requires history that this rolling source has retired.
    plugin.available = ["2026-01-03", "2026-01-04"]
    with pytest.raises(services.HTTPException, match="Source cannot materialize"):
        ingest("2025-12-31", "2026-01-04")
    assert repo.lookup_branch("ingest") == snapshot
    assert services._load_records()[-1].artifact_id == artifact.artifact_id
    assert len(plugin.fetched) == 4


@pytest.mark.parametrize("publish", [False, True])
def test_complete_store_without_record_is_registered_without_source_access(
    rolling_store: tuple[_RollingPlugin, dict[str, object], Path],
    monkeypatch: pytest.MonkeyPatch,
    publish: bool,
) -> None:
    plugin, dataset, store_path = rolling_store
    services.create_artifact(
        dataset=dataset,
        start="2026-01-01",
        end="2026-01-02",
        bbox=[1.0, 2.0, 3.0, 4.0],
        country_code=None,
        overwrite=False,
        publish=False,
    )
    store_records([])
    plugin.available = []
    plugin.queries.clear()
    plugin.fetched.clear()
    published: list[str] = []

    def publish_record(artifact_id: str) -> services.ArtifactRecord:
        published.append(artifact_id)
        return services._load_records()[-1]

    def unexpected_ingest(**kwargs: object) -> None:
        raise AssertionError("Complete stores must not run the fetch orchestrator")

    monkeypatch.setattr(services, "publish_artifact_record", publish_record)
    monkeypatch.setattr(services, "run_streaming_ingest_sync", unexpected_ingest)
    record = services.create_artifact(
        dataset=dataset,
        start="2026-01-02",
        end="2026-01-02",
        bbox=[1.0, 2.0, 3.0, 4.0],
        country_code=None,
        overwrite=False,
        publish=publish,
    )
    assert record.coverage.temporal == CoverageTemporal(start="2026-01-01", end="2026-01-02")
    assert record.request_scope.start == "2026-01-02"
    assert services._load_records()[-1].artifact_id == record.artifact_id
    assert plugin.queries == []
    assert plugin.fetched == []
    assert published == ([record.artifact_id] if publish else [])
    with open_icechunk_dataset(store_path) as stored:
        assert stored["precip"][:, 0, 0].values.tolist() == [1.0, 2.0]


def test_forward_append_progress_counts_only_new_periods(
    rolling_store: tuple[_RollingPlugin, dict[str, object], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin, dataset, _ = rolling_store
    progress: list[tuple[int | None, int | None]] = []

    def report(done: int | None, total: int | None, message: str | None) -> None:
        progress.append((done, total))

    def ingest(end: str, on_progress: Callable[[int | None, int | None, str | None], None] | None = None) -> None:
        services.create_artifact(
            dataset=dataset,
            start="2026-01-01",
            end=end,
            bbox=[1.0, 2.0, 3.0, 4.0],
            country_code=None,
            overwrite=False,
            publish=False,
            on_progress=on_progress,
        )

    ingest("2026-01-02")
    plugin.available = ["2026-01-03"]
    original_fetch = plugin.fetch_period
    at_fetch: list[tuple[int | None, int | None]] = []

    def fetch(period_id: str, bbox: list[float], **params: object) -> xr.Dataset:
        at_fetch.append(progress[-1])
        return original_fetch(period_id, bbox, **params)

    monkeypatch.setattr(plugin, "fetch_period", fetch)
    ingest("2026-01-03", report)
    assert at_fetch == [(0, 1)]
    assert progress[-1] == (1, 1)


def test_overwrite_rematerializes_existing_store(
    rolling_store: tuple[_RollingPlugin, dict[str, object], Path],
) -> None:
    plugin, dataset, store_path = rolling_store
    services.create_artifact(
        dataset=dataset,
        start="2026-01-01",
        end="2026-01-02",
        bbox=[1.0, 2.0, 3.0, 4.0],
        country_code=None,
        overwrite=False,
        publish=False,
    )
    plugin.available.append("2026-01-03")
    plugin.fetched.clear()

    artifact = services.create_artifact(
        dataset=dataset,
        start="2026-01-01",
        end="2026-01-03",
        bbox=[1.0, 2.0, 3.0, 4.0],
        country_code=None,
        overwrite=True,
        publish=False,
    )

    assert plugin.fetched == plugin.available
    assert artifact.coverage.temporal == CoverageTemporal(start="2026-01-01", end="2026-01-03")
    with open_icechunk_dataset(store_path) as stored:
        assert stored["precip"][:, 0, 0].values.tolist() == [1.0, 2.0, 3.0]


@pytest.fixture
def refreshing_store(
    rolling_store: tuple[_RollingPlugin, dict[str, object], Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[_RollingPlugin, dict[str, object], Path, dict[str, datetime]]:
    """The rolling store as a source with a preliminary product, synced on a clock the test sets."""
    plugin, dataset, store_path = rolling_store
    dataset["sync"] = {"kind": "temporal", "execution": "append", "refresh_after": "P10D"}
    clock = {"now": datetime(2026, 1, 2, 12, tzinfo=UTC)}
    monkeypatch.setattr(orchestrator, "utc_now", lambda: clock["now"])
    monkeypatch.setattr(sync_engine, "utc_now", lambda: clock["now"])
    monkeypatch.setattr(services.registry_datasets, "get_dataset", lambda _: dataset)
    monkeypatch.setattr(sync_engine, "_artifact_storage_roots", lambda: (tmp_path.resolve(),))
    monkeypatch.setattr(
        sync_engine,
        "_query_available_periods",
        lambda _, start, end: [period for period in plugin.available if start <= period <= end],
    )
    return plugin, dataset, store_path, clock


def _sync(end: str) -> services.SyncResponse:
    return services.sync_dataset(dataset_id="rolling_precip", end=end, publish=False)


def _pipeline_runs(response: services.SyncResponse) -> list[list[tuple[str, str]]]:
    """The intervals a pipeline following the dataset runs, one each, for each update event the sync emits."""
    return [
        processes.update_intervals(event.data) for event in processes.sync_update_events("rolling_precip", response)
    ]


def _min_max_mean() -> tuple[float | None, ...]:
    """The statistics recorded on the dataset's newest record."""
    measured = services._load_records()[-1].statistics
    assert measured is not None
    return measured.min, measured.max, measured.mean


@contextmanager
def _data_periods_read(monkeypatch: pytest.MonkeyPatch) -> Generator[set[int]]:
    """The periods whose `precip` chunks are read from any Icechunk store meanwhile."""
    read: set[int] = set()
    real_get = icechunk.IcechunkStore.get

    async def get(self: icechunk.IcechunkStore, key: str, *args: Any, **kwargs: Any) -> Any:
        if key.startswith("precip/c/"):
            read.add(int(key.split("/")[2]))
        return await real_get(self, key, *args, **kwargs)

    with monkeypatch.context() as spying:
        spying.setattr(icechunk.IcechunkStore, "get", get)
        yield read


def _stored(store_path: Path) -> tuple[list[float], list[datetime | None]]:
    with open_icechunk_dataset(store_path) as stored:
        values = stored["precip"][:, 0, 0].values.tolist()
    return values, read_fetched_at(store_path) or []


def test_a_preliminary_period_is_fetched_again_once_after_its_final_version_is_expected(
    refreshing_store: tuple[_RollingPlugin, dict[str, object], Path, dict[str, datetime]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin, dataset, store_path, clock = refreshing_store
    ingested_at = clock["now"]
    artifact = services.create_artifact(
        dataset=dataset,
        start="2026-01-01",
        end="2026-01-02",
        bbox=[1.0, 2.0, 3.0, 4.0],
        country_code=None,
        overwrite=False,
        publish=False,
    )
    assert _stored(store_path) == ([1.0, 2.0], [ingested_at, ingested_at])
    # Each day's final version is expected ten days after it ends: 2026-01-12 and 2026-01-13.
    assert [(p.period, p.final_after) for p in artifact.provisional_periods] == [
        ("2026-01-01", datetime(2026, 1, 12, tzinfo=UTC)),
        ("2026-01-02", datetime(2026, 1, 13, tzinfo=UTC)),
    ]

    # Inside the window nothing is due: preliminary values do not change in place.
    clock["now"] = datetime(2026, 1, 11, tzinfo=UTC)
    response = _sync("2026-01-02")
    assert response.status == "up_to_date"
    assert response.sync_detail is not None and response.sync_detail.action == SyncAction.NO_OP
    assert _pipeline_runs(response) == []
    # The window is read from the template at sync time, so shortening it makes a period due
    # without anything written to the store.
    dataset["sync"] = {**cast(dict[str, object], dataset["sync"]), "refresh_after": "P9D"}
    plan = services.plan_sync_dataset(dataset_id="rolling_precip", end="2026-01-02")
    assert (plan.refresh_start, plan.refresh_end) == ("2026-01-01", "2026-01-01")
    dataset["sync"] = {**cast(dict[str, object], dataset["sync"]), "refresh_after": "P10D"}
    assert plugin.fetched == ["2026-01-01", "2026-01-02"]

    # Once the first day's final version is expected, only that day is replaced.
    clock["now"] = refreshed_at = datetime(2026, 1, 12, 6, tzinfo=UTC)
    plugin.final = True
    response = _sync("2026-01-02")
    detail = response.sync_detail
    assert detail is not None
    assert (detail.action, detail.reason) == (SyncAction.APPEND, "provisional_periods_matured")
    assert detail.message == (
        "Data exists for 2026-01-01 through 2026-01-02. Sync will replace 2026-01-01 with final values."
    )
    assert _stored(store_path) == ([101.0, 2.0], [refreshed_at, ingested_at])
    assert response.dataset is not None
    # The replaced day's statistics went with its values (CLIM-2087).
    assert _min_max_mean() == (2.0, 101.0, 51.5)
    assert [p.period for p in response.dataset.provisional_periods] == ["2026-01-02"]
    # A pipeline following the dataset reruns the replaced day, so its final value reaches the destination.
    assert _pipeline_runs(response) == [[("2026-01-01", "2026-01-01")]]

    # A sync skipped past the second day's maturity still replaces it at the next one, in the
    # same sync as a new day is added.
    clock["now"] = later = datetime(2026, 1, 20, tzinfo=UTC)
    plugin.available.append("2026-01-03")
    response = _sync("2026-01-03")
    assert response.sync_detail is not None
    assert response.sync_detail.message == (
        "Data exists for 2026-01-01 through 2026-01-02. "
        "Sync will replace 2026-01-02 with final values and add 2026-01-03."
    )
    assert _stored(store_path) == ([101.0, 102.0, 103.0], [refreshed_at, later, later])
    assert response.dataset is not None and response.dataset.provisional_periods == []
    # The replaced day and the added one touch, and are run as listed, not joined.
    assert _pipeline_runs(response) == [[("2026-01-02", "2026-01-02"), ("2026-01-03", "2026-01-03")]]
    # Chunked as `t`, rechunked at the end of each sync, so the refresh and the append above
    # wrote into a chunk of several periods, and the planner reads the array in few requests.
    root = zarr.open_group(storage.open_or_create_repository(store_path).readonly_session(WRITE_BRANCH).store, mode="r")
    assert [cast(zarr.Array, root[name]).chunks for name in (FETCHED_AT, "t")] == [(3,), (3,)]

    # Fetched after maturity, no period is due again: each was fetched at most twice.
    assert _sync("2026-01-03").status == "up_to_date"
    assert plugin.fetched == ["2026-01-01", "2026-01-02", "2026-01-01", "2026-01-02", "2026-01-03"]

    # A daily sync once several recent days are preliminary (CLIM-2029): the oldest of them is
    # replaced and a new day added, and a pipeline runs those two alone, not the days in between.
    clock["now"] = datetime(2026, 1, 21, 6, tzinfo=UTC)
    plugin.available += [f"2026-01-{day:02d}" for day in range(4, 14)]
    # A day is final from ten days after it ends, at midnight UTC: 2026-01-10 from 2026-01-21
    # 00:00, so fetched at 06:00 it is final, and 2026-01-11 through 2026-01-13 are preliminary.
    _sync("2026-01-13")
    clock["now"] = datetime(2026, 1, 22, 6, tzinfo=UTC)
    plugin.available.append("2026-01-14")
    with _data_periods_read(monkeypatch) as read:
        response = _sync("2026-01-14")
    # Of the data, the new day alone, which the thumbnail draws: the statistics are merged from
    # each day's summary, the two days written summarised as they were fetched (CLIM-2087).
    assert read == {13}
    assert response.sync_detail is not None and response.dataset is not None
    assert _min_max_mean() == (101.0, 114.0, 107.5)
    assert (response.sync_detail.refresh_start, response.sync_detail.refresh_end) == ("2026-01-11", "2026-01-11")
    assert [p.period for p in response.dataset.provisional_periods] == ["2026-01-12", "2026-01-13", "2026-01-14"]
    assert _pipeline_runs(response) == [[("2026-01-11", "2026-01-11"), ("2026-01-14", "2026-01-14")]]

    # A new day listed before the source has values for it is held back, not stored, so the
    # update lists only the day replaced with its final value, and ends where the store does.
    clock["now"] = datetime(2026, 1, 23, 6, tzinfo=UTC)
    plugin.available.append("2026-01-15")
    plugin.empty.add("2026-01-15")
    response = _sync("2026-01-15")
    [event] = processes.sync_update_events("rolling_precip", response)
    assert processes.update_intervals(event.data) == [("2026-01-12", "2026-01-12")]
    assert (event.data["coverage_start"], event.data["coverage_end"]) == ("2026-01-01", "2026-01-14")


def test_a_store_written_before_fetched_at_and_summaries_gets_them(
    refreshing_store: tuple[_RollingPlugin, dict[str, object], Path, dict[str, datetime]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Earlier periods get NaT at the next append: unknown, so treated as final and never fetched
    again. They get summary rows at the next start, in a commit of their own that readers move to,
    and no sync reads them for it; until then the record keeps the statistics it has (CLIM-2087)."""
    plugin, dataset, store_path, clock = refreshing_store
    with monkeypatch.context() as legacy:
        legacy.setattr(orchestrator, "_stamp_fetched_at", lambda ds, **_: ds)
        legacy.setattr(orchestrator, "ensure_fetched_at", lambda *_, **__: None)
        legacy.setattr(orchestrator, "_write_summaries", lambda *_, **__: None)
        legacy.setattr(services.downloader, "summarise_full_write", lambda *_, **__: None)
        services.create_artifact(
            dataset=dataset,
            start="2026-01-01",
            end="2026-01-02",
            bbox=[1.0, 2.0, 3.0, 4.0],
            country_code=None,
            overwrite=False,
            publish=True,
        )
    assert read_fetched_at(store_path) is None
    sampled = ArtifactStatistics(min=1.0, max=1.5, mean=1.25)

    def measured_from_a_sample(records: list[services.ArtifactRecord]) -> None:
        records[-1] = records[-1].model_copy(update={"statistics": sampled})

    services._mutate_records(measured_from_a_sample)

    clock["now"] = datetime(2026, 3, 1, tzinfo=UTC)
    plugin.available.append("2026-01-03")
    with _data_periods_read(monkeypatch) as read:
        services.sync_dataset(dataset_id="rolling_precip", end="2026-01-03", publish=True)

    assert _stored(store_path) == ([1.0, 2.0, 3.0], [None, None, clock["now"]])
    assert plugin.fetched == ["2026-01-01", "2026-01-02", "2026-01-03"]
    assert read == {2}, "the new day alone, for the thumbnail"
    assert services._load_records()[-1].statistics == sampled

    # A store another writer holds is left to the next start.
    lock = retention.store_lock(store_path)
    assert lock.acquire(blocking=False)
    try:
        assert services.measure_missing_statistics() == 0
    finally:
        lock.release()
    # A pass stopped after the commit, before readers moved to it, is finished by the next one.
    with monkeypatch.context() as stopped:
        stopped.setattr(streaming_store, "publish_snapshot", _raise)
        assert services.measure_missing_statistics() == 0
    assert services._load_records()[-1].statistics == sampled
    # A record whose statistics changed while it was measured, as a rollback changes them, is left alone.
    read_before = services._load_records()[-1]
    services._mutate_records(measured_from_a_sample)
    assert not services._fill_statistics(read_before.model_copy(update={"statistics": None}), sampled)

    assert services.measure_missing_statistics() == 1

    assert _min_max_mean() == (1.0, 3.0, 2.0)
    repo = storage.open_repository(store_path)
    assert published_snapshot(repo) == repo.lookup_branch(WRITE_BRANCH)
    assert services._load_records()[-1].publication.snapshot_id == published_snapshot(repo)
    assert services.measure_missing_statistics() == 0, "summarised once"
    # A coordinate like any other written one, and kept from every reader but those asking for
    # it: openEO loads, aggregation, exports and STAC all open the store as openEO does (CLIM-923).
    with open_icechunk_dataset(store_path, with_fetched_at=True) as stored:
        assert FETCHED_AT in stored.coords
    with openeo_execution._open_artifact(services._load_records()[-1]) as cube:
        assert FETCHED_AT not in cube.variables


class _NetcdfPlugin(_RollingPlugin):
    """Periods as a netCDF file read over OPeNDAP gives them: seNorge's grid mapping and transport attributes."""

    crs = 32633

    def fetch_period(self, period_id: str, bbox: list[float], **params: object) -> xr.Dataset:
        import rioxarray  # noqa: F401  # pyright: ignore[reportUnusedImport]  # activates the .rio accessor

        ds = super().fetch_period(period_id, bbox, **params)
        ds = ds.assign_coords(x=[500500.0, 501500.0], y=[6600500.0, 6599500.0])
        ds = ds.rio.write_crs(32633, grid_mapping_name="UTM_Zone_33")
        ds["precip"].attrs["_ChunkSizes"] = [1, 1550, 1195]
        ds.attrs["DODS_EXTRA.Unlimited_Dimension"] = "time"
        ds.attrs["description"] = "Daily precipitation"  # the source's product, not this store's
        return ds


def test_a_streamed_store_names_its_grid_mapping_spatial_ref_and_is_not_rewritten(
    rolling_store: tuple[_RollingPlugin, dict[str, object], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A source's grid mapping is stored as `spatial_ref`, so a finished ingest need not rewrite the
    store to add it (CLIM-2285). A store written without it is rewritten, with `fetched_at` chunked
    as `t`, since every sync reads all of it (CLIM-2286)."""
    _, dataset, store_path = rolling_store
    dataset = {**dataset, "license": "CC-BY-4.0", "attribution": "Precipitation from the example source."}
    monkeypatch.setattr(services, "_load_streaming_plugin", lambda *args, **kwargs: _NetcdfPlugin())

    def ingest(overwrite: bool) -> zarr.Group:
        services.create_artifact(
            dataset=dataset,
            start="2026-01-01",
            end="2026-01-02",
            bbox=[1.0, 2.0, 3.0, 4.0],
            country_code=None,
            overwrite=overwrite,
            publish=False,
        )
        return zarr.open_group(storage.open_repository(store_path).readonly_session(WRITE_BRANCH).store, mode="r")

    with monkeypatch.context() as written_before:
        written_before.setattr(orchestrator, "write_spatial_ref", lambda ds, crs: ds)
        root = ingest(overwrite=False)
    assert cast(zarr.Array, root[FETCHED_AT]).chunks == cast(zarr.Array, root["t"]).chunks == (2,)
    assert cast(zarr.Array, root[FETCHED_AT]).dtype == np.float64  # FETCHED_AT_ENCODING kept

    rewrites: list[str] = []
    rewrite = services.downloader.write_to_icechunk_store
    monkeypatch.setattr(
        services.downloader,
        "write_to_icechunk_store",
        lambda *args, **kwargs: rewrites.append(kwargs["commit_message"]) or rewrite(*args, **kwargs),
    )
    root = ingest(overwrite=True)

    assert rewrites == []
    assert "spatial_ref" in root and "UTM_Zone_33" not in root
    assert root["precip"].attrs["grid_mapping"] == "spatial_ref"
    assert "_ChunkSizes" not in root["precip"].attrs
    assert not [key for key in root.attrs if key.startswith("DODS") or key == "description"]
    assert root.attrs["license"] == "CC-BY-4.0"
    assert root.attrs["attribution"] == "Precipitation from the example source."
    with open_icechunk_dataset(store_path, branch=WRITE_BRANCH) as stored:
        assert stored.rio.crs.to_epsg() == 32633


def test_append_record_failure_restores_existing_store(
    rolling_store: tuple[_RollingPlugin, dict[str, object], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin, dataset, store_path = rolling_store
    initial = services.create_artifact(
        dataset=dataset,
        start="2026-01-01",
        end="2026-01-02",
        bbox=[1.0, 2.0, 3.0, 4.0],
        country_code=None,
        overwrite=False,
        publish=False,
    )
    plugin.available.append("2026-01-03")

    def fail_record(*args: object, **kwargs: object) -> None:
        raise OSError("record write failed")

    monkeypatch.setattr(services, "_upsert_artifact_record", fail_record)
    with pytest.raises(OSError, match="record write failed"):
        services.create_artifact(
            dataset=dataset,
            start="2026-01-01",
            end="2026-01-03",
            bbox=[1.0, 2.0, 3.0, 4.0],
            country_code=None,
            overwrite=False,
            publish=False,
        )

    assert services._load_records()[-1].artifact_id == initial.artifact_id
    repo = storage.open_or_create_repository(store_path)
    assert not [branch for branch in repo.list_branches() if branch.startswith("ogs-ingest-rollback-")]
    with open_icechunk_dataset(store_path) as stored:
        assert stored["precip"][:, 0, 0].values.tolist() == [1.0, 2.0]


def _raise(*args: object, **kwargs: object) -> None:
    raise RuntimeError("stopped")
