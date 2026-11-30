"""Artifact statistics: what is measured from a stored raster (CLIM-1439)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import dask.array as da
import numpy as np
import pandas as pd
import pytest
import xarray as xr

from open_geo_service.data_accessor.services import accessor
from open_geo_service.data_manager.services import downloader
from open_geo_service.shared import statistics
from open_geo_service.shared.statistics import measure_statistics, statistics_of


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
        pytest.param(_pyramid(), "elevation", None, (0.0, 100.0, 100.0 / 1100**2), id="pyramid"),
        pytest.param(_day_counts(), "tx_days_above", "t", (-4.0, 6.5, 15.0 / 9), id="day-counts"),
        pytest.param(_daily() * np.nan, "precip", "t", None, id="all-missing"),
        pytest.param(_daily(), "temperature", "t", None, id="absent-variable"),
    ],
)
def test_statistics_are_measured_over_the_whole_stored_variable(
    tmp_path: Path, ds: xr.Dataset, variable: str, t_dim: str | None, expected: tuple[float, float, float] | None
) -> None:
    """The minimum, maximum and mean, which are exact; the percentiles are tested below."""
    measured = measure_statistics(_store(tmp_path, ds, t_dim=t_dim), variable)

    if expected is None:
        assert measured is None
    else:
        assert measured is not None
        assert (measured.min, measured.max, measured.mean) == pytest.approx(expected)


def recording_opens(monkeypatch: pytest.MonkeyPatch) -> list[xr.Dataset]:
    """Every dataset `open_icechunk_dataset` returns from here on, to see how it was chunked."""
    opened: list[xr.Dataset] = []
    real_open = accessor.open_icechunk_dataset

    def recording_open(*args: Any, **kwargs: Any) -> xr.Dataset:
        opened.append(real_open(*args, **kwargs))
        return opened[-1]

    monkeypatch.setattr(accessor, "open_icechunk_dataset", recording_open)
    return opened


def _bands_first() -> xr.Dataset:
    """`_daily` as an openEO publication stores a multi-band result: ``(bands, t, y, x)``."""
    precip = _daily()["precip"]
    return xr.concat([precip, precip * 2], dim=pd.Index(["a", "b"], name="bands")).to_dataset()


@pytest.mark.parametrize("ds", [_daily(), _bands_first()], ids=["time-first", "bands-first"])
def test_a_long_store_is_measured_from_a_sample_and_reads_nothing_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ds: xr.Dataset
) -> None:
    """With room for two of three periods, the one left out does not count, and one period per
    chunk, so it is not read either (CLIM-2086). Sampled along time, wherever it is."""
    monkeypatch.setattr(statistics, "SAMPLE_PERIODS", 2)
    opened = recording_opens(monkeypatch)
    sampled = statistics.sampled_periods(3)

    measured = measure_statistics(_store(tmp_path, ds, t_dim="t"), "precip")

    expected = statistics_of(ds["precip"].isel(t=sampled).data)
    assert len(sampled) == 2
    assert measured is not None and expected is not None
    # The exact three; the percentiles are merged per chunk, so they depend on the chunking.
    assert (measured.min, measured.max, measured.mean) == pytest.approx((expected.min, expected.max, expected.mean))
    assert [ds["precip"].chunksizes["t"] for ds in opened] == [(1, 1, 1)]


def test_a_sample_of_a_long_monthly_store_sees_every_season(tmp_path: Path) -> None:
    """January 1981 to January 2012, dry but for every July: 32 months at an even stride are
    all Januaries and put p98 at 0, which collapses a `[0, p98]` range."""
    months = pd.date_range("1981-01-01", "2012-01-01", freq="MS")
    rain = np.where(months.month == 7, 10.0, 0.0).astype("float32")
    ds = xr.Dataset(
        {"precip": (("t", "y", "x"), np.broadcast_to(rain[:, None, None], (len(months), 2, 2)).copy())},
        coords={"t": months, "y": [1.5, 0.5], "x": [10.5, 11.5]},
    )

    measured = measure_statistics(_store(tmp_path, ds, t_dim="t"), "precip")

    assert len(months) == 373
    assert measured is not None
    assert measured.p98 == 10.0


def test_percentiles_stay_close_across_chunks_that_differ() -> None:
    """Rural chunks of a few people a cell beside a city chunk with a long tail: the case where
    merging per-chunk percentiles goes wrong. Merged from the seven alone, these are off by 1 to
    95 people; from the dense grid, by under 0.01."""
    rng = np.random.default_rng(0)
    values = np.concatenate([rng.uniform(0.0, 5.0, 900_000), rng.lognormal(3.0, 1.0, 100_000)])
    values[::50] = np.nan

    measured = statistics_of(da.concatenate([da.from_array(chunk) for chunk in np.split(values, 10)]))

    assert measured is not None
    for name in ("p2", "p5", "p25", "p50", "p75", "p95", "p98"):
        assert getattr(measured, name) == pytest.approx(np.nanpercentile(values, float(name[1:])), abs=0.01), name


def test_an_unreadable_store_does_not_fail_the_ingest(tmp_path: Path) -> None:
    assert measure_statistics(tmp_path / "not-a-store.icechunk", "precip") is None
