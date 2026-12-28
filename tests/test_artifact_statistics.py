"""Artifact statistics: what is measured from a stored raster (CLIM-1439)."""

from __future__ import annotations

from pathlib import Path

import dask.array as da
import numpy as np
import pandas as pd
import pytest
import xarray as xr
import zarr

from open_geo_service import storage
from open_geo_service.data_accessor.services import accessor
from open_geo_service.data_manager.services import downloader
from open_geo_service.shared import statistics
from open_geo_service.shared.statistics import STATISTICS, measure_statistics, statistics_of
from open_geo_service.streaming import BaseDatasetPlugin
from open_geo_service.streaming.orchestrator import run_static_ingest_sync, run_streaming_ingest_sync
from open_geo_service.streaming.store import summarise_unsummarised


def _store(tmp_path: Path, ds: xr.Dataset, *, t_dim: str | None) -> Path:
    path = tmp_path / "stats.icechunk"
    downloader.write_to_icechunk_store(ds, path, t_dim=t_dim, commit_message="test")
    return path


def _daily() -> xr.Dataset:
    """The extremes in different time steps, beside missing cells that must not count."""
    data = np.array([[[1.0, np.nan], [2.0, 3.0]], [[np.nan, -4.0], [5.0, 0.5]], [[6.5, 0.0], [np.nan, 1.0]]])
    return xr.Dataset(
        {"precip": (("t", "y", "x"), data.astype("float32"))},
        coords={"t": pd.date_range("2026-01-01", periods=3, freq="D"), "y": [1.5, 0.5], "x": [10.5, 11.5]},
    )


def _with_infinities() -> xr.Dataset:
    """`_daily` with infinities in two of its missing cells, which must not count either."""
    ds = _daily()
    ds["precip"][1, 0, 0] = np.inf
    ds["precip"][2, 1, 0] = -np.inf
    return ds


def _day_counts() -> xr.Dataset:
    """`_daily` in xclim's units for a count of days, which xarray decodes to a timedelta by default."""
    ds = _daily().rename({"precip": "tx_days_above"})
    ds["tx_days_above"].attrs["units"] = "days"
    return ds


def _climatology() -> xr.Dataset:
    """`_daily` along ``dayofyear``, as a climatological normal is stored."""
    return _daily().rename({"t": "dayofyear"}).assign_coords(dayofyear=[1, 2, 3])


def _pyramid() -> xr.Dataset:
    """Over the 1024-pixel threshold, so a pyramid; a one-pixel spike the averaged levels lose."""
    data = np.zeros((1100, 1100), dtype="float32")
    data[3, 7] = 100.0
    return xr.Dataset(
        {"elevation": (("y", "x"), data)},
        coords={"y": np.linspace(10.0, 0.0, 1100), "x": np.linspace(0.0, 10.0, 1100)},
    )


@pytest.mark.parametrize(
    ("ds", "variable", "t_dim", "expected"),
    [
        pytest.param(_daily(), "precip", "t", (-4.0, 6.5, 15.0 / 9), id="across-periods"),
        pytest.param(_with_infinities(), "precip", "t", (-4.0, 6.5, 15.0 / 9), id="infinite"),
        pytest.param(_daily().isel(t=0, drop=True), "precip", None, (1.0, 3.0, 2.0), id="static"),
        # A result reduced to one step keeps `t` as a coordinate without length.
        pytest.param(_daily().isel(t=0), "precip", "t", (1.0, 3.0, 2.0), id="scalar-time"),
        pytest.param(_pyramid(), "elevation", None, (0.0, 100.0, 100.0 / 1100**2), id="pyramid"),
        pytest.param(_day_counts(), "tx_days_above", "t", (-4.0, 6.5, 15.0 / 9), id="day-counts"),
        # A climatology's axis, which a full write is not told about (ERA5-Land normals).
        pytest.param(_climatology(), "precip", None, (-4.0, 6.5, 15.0 / 9), id="climatology"),
        pytest.param(_daily() * np.nan, "precip", "t", None, id="all-missing"),
        pytest.param(_daily(), "temperature", "t", None, id="absent-variable"),
    ],
)
def test_statistics_are_measured_over_the_whole_stored_variable(
    tmp_path: Path, ds: xr.Dataset, variable: str, t_dim: str | None, expected: tuple[float, float, float] | None
) -> None:
    """The minimum, maximum and mean, which are exact; the percentiles are tested below. A store
    written in full leaves the startup pass nothing to summarise, and rebuilt from itself, as a
    pyramid is, keeps its summaries: both count the periods along the same axis. The summaries
    open on their own as a table of the periods, and plain readers of the data never see them."""
    path = _store(tmp_path, ds, t_dim=t_dim)
    measured = measure_statistics(path, variable)

    if expected is None:
        assert measured is None
    else:
        assert measured is not None
        assert (measured.min, measured.max, measured.mean) == pytest.approx(expected)
    assert not summarise_unsummarised(path, variable)
    if measured is None:
        return
    session = storage.open_repository(path).writable_session("ingest")
    data_group = "0" if "0" in zarr.open_group(session.store, mode="r", use_consolidated=False) else None
    with xr.open_zarr(session.store, group=data_group, consolidated=False) as data:
        assert set(data.dims) == set(ds.dims)
    group = f"{data_group}/{STATISTICS}" if data_group else STATISTICS
    with xr.open_zarr(session.store, group=group, consolidated=False) as table:
        assert set(table.data_vars) == set(statistics.SUMMARY_COLUMNS)
        assert table.attrs["variable"] == variable
        time_dim = statistics.stored_time_dim(session.store, group=data_group, variable=variable)
        if time_dim is not None and time_dim in ds.dims:
            assert np.array_equal(table[time_dim].values, ds[time_dim].values)
    # Summaries of other statistics, from an earlier release, are not read, and the startup pass replaces them.
    del zarr.open_group(session.store, path=group, mode="r+", use_consolidated=False)["p1"]
    session.commit("summaries of an earlier release")
    assert measure_statistics(path, variable) is None
    summarise_unsummarised(path, variable)
    assert measure_statistics(path, variable) == measured
    if t_dim in ds.coords and t_dim not in ds.dims:
        return  # the accessor cannot yet reopen a store whose `t` has no length
    rows = statistics.summary_rows(path, variable, branch="ingest")
    with accessor.open_icechunk_dataset(path, branch="ingest") as reopened:
        downloader.write_to_icechunk_store(reopened, path, t_dim=t_dim, period_summaries=rows, commit_message="rebuilt")
    assert measure_statistics(path, variable) == measured


def test_a_variable_cannot_take_the_statistics_name(tmp_path: Path) -> None:
    """Written beside the data, it would take the statistics group's place; refused by a full
    write, a stream, a static ingest of a second raster so named, and the startup pass over a
    store holding one."""
    with pytest.raises(ValueError, match="cannot be named 'statistics'"):
        _store(tmp_path, _daily().rename({"precip": "statistics"}), t_dim="t")

    class Static:
        def fetch(self, bbox: list[float], **params: object) -> xr.Dataset:
            static = _daily().isel(t=0, drop=True)
            return static.assign(statistics=static["precip"] * 2)

    with pytest.raises(ValueError, match="not period summaries"):
        run_static_ingest_sync(
            plugin=Static(),
            params={},
            dataset={"variable": "precip"},
            bbox=[10.0, 0.0, 12.0, 2.0],
            store_path=tmp_path / "static.icechunk",
        )

    # A store written before the name was kept, with a raster in its place.
    path = _store(tmp_path, _daily(), t_dim="t")
    session = storage.open_repository(path).writable_session("ingest")
    root = zarr.open_group(session.store, mode="r+", use_consolidated=False)
    del root[STATISTICS]
    root.create_array(STATISTICS, data=np.ones((2, 2), dtype="float32"), dimension_names=("y", "x"))
    session.commit("a raster named statistics")
    with pytest.raises(ValueError, match="not period summaries"):
        summarise_unsummarised(path, "precip")
    raster = zarr.open_array(storage.open_repository(path).readonly_session("ingest").store, path=STATISTICS, mode="r")
    assert raster.shape == (2, 2)

    class Plugin(BaseDatasetPlugin):
        async def periods(self, start: str, end: str) -> list[str]:
            return ["2026-01-01"]

        def fetch_period(self, period_id: str, bbox: list[float], **params: object) -> xr.Dataset:
            return _daily().isel(t=[0]).rename({"precip": "statistics"})

    with pytest.raises(ValueError, match="cannot be named 'statistics'"):
        run_streaming_ingest_sync(
            plugin=Plugin(),
            params={},
            bbox=[10.0, 0.0, 12.0, 2.0],
            start="2026-01-01",
            end="2026-01-01",
            store_path=tmp_path / "streamed.icechunk",
            period_type="daily",
        )


def _bands_first() -> xr.Dataset:
    """`_daily` as an openEO publication stores a multi-band result: ``(bands, t, y, x)``."""
    precip = _daily()["precip"]
    return xr.concat([precip, precip * 2], dim=pd.Index(["a", "b"], name="bands")).to_dataset()


@pytest.mark.parametrize("ds", [_daily(), _bands_first()], ids=["time-first", "bands-first"])
def test_statistics_are_merged_from_the_period_summaries_alone(tmp_path: Path, ds: xr.Dataset) -> None:
    """Values overwritten behind the summaries' back do not change them, so the data is not read.
    A period's summary covers every band, wherever time lies (CLIM-2087)."""
    path = _store(tmp_path, ds, t_dim="t")
    expected = statistics_of(ds["precip"].data)
    session = storage.open_repository(path).writable_session("ingest")
    zarr.open_array(session.store, path="precip", mode="r+")[:] = 1000.0
    session.commit("values the summaries do not know")

    measured = measure_statistics(path, "precip")

    assert measured is not None and expected is not None
    assert (measured.min, measured.max, measured.mean) == pytest.approx((expected.min, expected.max, expected.mean))


@pytest.mark.parametrize("batch_bytes", [None, 1], ids=["batched", "one-period-at-a-time"])
def test_a_long_monthly_store_sees_every_season(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, batch_bytes: int | None
) -> None:
    """January 1981 to January 2012, dry but for every July: a sample of 32 months at an even
    stride was all Januaries and put p98 at 0, which collapses a `[0, p98]` range (CLIM-2086).
    Summarised in batches from memory, and lazily one period at a time as a large grid is."""
    if batch_bytes is not None:
        monkeypatch.setattr(statistics, "_SUMMARISE_BATCH_BYTES", batch_bytes)
    months = pd.date_range("1981-01-01", "2012-01-01", freq="MS")
    rain = np.where(months.month == 7, 10.0, 0.0).astype("float32")
    ds = xr.Dataset(
        {"precip": (("t", "y", "x"), np.broadcast_to(rain[:, None, None], (len(months), 2, 2)).copy())},
        coords={"t": months, "y": [1.5, 0.5], "x": [10.5, 11.5]},
    )

    measured = measure_statistics(_store(tmp_path, ds, t_dim="t"), "precip")

    assert len(months) == 373
    assert measured is not None
    # Exactly the minimum where dry months alone reach a percentile, not a step above it.
    assert (measured.p2, measured.p50, measured.p98) == (0.0, 0.0, 10.0)


def test_a_full_write_writes_each_statistic_once(tmp_path: Path) -> None:
    """Icechunk keeps every chunk a session rewrites until garbage collection: written a period at
    a time, a 30-year daily store at 9 km took 156 MB instead of 12 MB."""
    rng = np.random.default_rng(0)
    days = pd.date_range("2026-01-01", periods=300, freq="D")
    ds = xr.Dataset(
        {"tas": (("t", "y", "x"), rng.normal(25.0, 3.0, (len(days), 2, 2)).astype("float32"))},
        coords={"t": days, "y": [1.5, 0.5], "x": [10.5, 11.5]},
    )

    path = _store(tmp_path, ds, t_dim="t")

    # The data's chunks are small enough to sit in the manifest; each statistic's one chunk, and
    # the copy of `t`, are not. Written a period at a time, they left one object each per period.
    assert len(list((path / "chunks").iterdir())) <= len(statistics.SUMMARY_COLUMNS) + 2


@pytest.mark.parametrize("merged", ["chunks", "periods"])
def test_percentiles_stay_close_across_parts_that_differ(merged: str) -> None:
    """Rural parts of a few people a cell beside a city part with a long tail: the case where
    merging percentiles goes wrong. As dask chunks of one period, merged from the seven alone,
    these were off by 1 to 95 people; from the dense grid, by under 0.01. As periods, each
    summarised exactly and merged from its row, by under 0.01 too. The minimum and maximum are
    exact either way: dask's own 0th percentile was above the minimum."""
    rng = np.random.default_rng(0)
    values = np.concatenate([rng.uniform(0.0, 5.0, 900_000), rng.lognormal(3.0, 1.0, 100_000)])
    values[::50] = np.nan
    parts = np.split(values, 10)

    if merged == "chunks":
        measured = statistics_of(da.concatenate([da.from_array(part) for part in parts]))
    else:
        measured = statistics.merge_summaries(np.stack([statistics.summarise(part) for part in parts]))

    assert measured is not None
    assert (measured.min, measured.max) == (np.nanmin(values), np.nanmax(values))
    assert measured.mean == pytest.approx(np.nanmean(values))
    for name in ("p2", "p5", "p25", "p50", "p75", "p95", "p98"):
        assert getattr(measured, name) == pytest.approx(np.nanpercentile(values, float(name[1:])), abs=0.01), name


def test_an_unreadable_store_does_not_fail_the_ingest(tmp_path: Path) -> None:
    assert measure_statistics(tmp_path / "not-a-store.icechunk", "precip") is None
