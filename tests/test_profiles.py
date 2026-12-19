"""Profiles per feature: table datasets built from the table datasets they read (CLIM-1764)."""

from __future__ import annotations

import io
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from threading import current_thread
from typing import Any

import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from open_geo_service import config as api_config
from open_geo_service import storage
from open_geo_service.jobs import dispatch
from open_geo_service.jobs.models import DATASET_UPDATED_EVENT_TYPE, JobEvent
from open_geo_service.profiles import build
from open_geo_service.profiles.definitions import get_profile, list_profiles, reset_profile_caches
from open_geo_service.stac import bucket_reads
from open_geo_service.storage import writer_lease
from open_geo_service.tables import store
from open_geo_service.tables.schemas import reset_schema_caches
from tests.test_authentication import (
    CLIENT_SECRET,
    OPERATOR_SECRET,
    OTHER_SECRET,
    _bearer,  # pyright: ignore[reportPrivateUsage]
    _turn_on,  # pyright: ignore[reportPrivateUsage]
)
from tests.test_catalog_files import (
    public_bucket,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from tests.test_table_datasets import _box, _register_districts  # pyright: ignore[reportPrivateUsage]

ALICE, BOB, OPERATOR = _bearer(CLIENT_SECRET), _bearer(OTHER_SECRET), _bearer(OPERATOR_SECRET)

# Names no feature collections: it is built for those its tables report on.
PROFILE = """\
id: overview
title: Place overview
sections:
  - title: Rainfall
    cards:
      - table: rain
        where: {reducer: sum}
        compare_to: rain_mean
        label: Rainfall
        unit: mm
      - {id: rain_all, table: rain}
  - title: Land
    cards:
      - table: elevation
        chart: none
      - {id: land_cover, table: land, by: class, compare_to: land, part_labels: {"50": Tree cover}}
      - table: ndvi
"""

# One value per district and no period, as a long-term mean or an elevation is; its unit
# declared by the schema, with no unit column, or in a unit column.
PER_FEATURE_SCHEMA = """\
- id: per_feature
  name: One value per feature
  columns:
    - {name: collection_id, type: string, nullable: false}
    - {name: feature_id, type: string, required: true, nullable: false}
    - {name: value, type: double, required: true, unit: m}
  key: [collection_id, feature_id]
- id: per_feature_with_unit
  name: One value per feature, with its unit
  columns:
    - {name: collection_id, type: string, nullable: false}
    - {name: feature_id, type: string, required: true, nullable: false}
    - {name: value, type: double, required: true}
    - {name: unit, type: string}
  key: [collection_id, feature_id]
"""


@pytest.fixture(autouse=True)
def instance(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, storage_backend: str) -> Iterator[Path]:
    """Districts D1 and D/2, token authentication, and a plugins_dir holding the overview profile."""
    monkeypatch.setattr(api_config, "get_data_root", lambda: tmp_path)
    _turn_on(monkeypatch)
    root = tmp_path / "plugins"
    (root / "profiles").mkdir(parents=True)
    (root / "rasters").mkdir()  # read by a delete, for the templates it removes
    (root / "tables" / "schemas").mkdir(parents=True)
    (root / "profiles" / "overview.yaml").write_text(PROFILE, encoding="utf-8")
    (root / "tables" / "schemas" / "per_feature.yaml").write_text(PER_FEATURE_SCHEMA, encoding="utf-8")
    monkeypatch.setattr(api_config, "_cache", {**api_config.get_config(), "plugins_dir": str(root)})
    monkeypatch.setattr(api_config, "get_config_path", lambda: tmp_path / "geoservice.yaml")
    reset_profile_caches()
    reset_schema_caches()
    _register_districts(_box("D1", 30, -2), _box("D/2", 31, -1))
    yield root
    reset_profile_caches()
    reset_schema_caches()


def _rain(month: str, d1: float, d2: float) -> None:
    rows = [
        {"feature_id": feature, "period_start": f"2026-{month}-01", "value": value * scale, "reducer": reducer}
        for feature, value in (("D1", d1), ("D/2", d2))
        for reducer, scale in (("sum", 1.0), ("mean", 1 / 30))
    ]
    store.write_rows(
        dataset_id="rain",
        collection_id="districts",
        rows=[{**row, "unit": "mm"} for row in rows],
        dataset_name="Rainfall by district",
        period_type="monthly",
        written_at=datetime.now(UTC),
    )


def _land(shares: dict[str | None, tuple[float, float]]) -> None:
    """Each district's share in each class, as `aggregate_spatial_classes` gives it."""
    rows = [
        {"feature_id": feature, "period_start": "2026-01-01", "class": code, "value": value, "reducer": "share"}
        for code, (d1, d2) in shares.items()
        for feature, value in (("D1", d1), ("D/2", d2))
    ]
    store.write_rows(dataset_id="land", collection_id="districts", rows=rows, period_type="monthly")


def _per_feature(dataset_id: str, name: str, d1: float, d2: float | None, unit: str | None = None) -> None:
    """One value per district, in the schema's unit (m), or in *unit* when given."""
    rows = [{"feature_id": "D1", "value": d1}, {"feature_id": "D/2", "value": d2}]
    store.write_rows(
        dataset_id=dataset_id,
        collection_id="districts",
        rows=[{**row, "unit": unit} for row in rows] if unit else rows,
        schema="per_feature_with_unit" if unit else "per_feature",
        dataset_name=name,
    )


def _updated(*dataset_ids: str, wait: bool = True) -> None:
    """Hand `dataset.updated` events to the consumers, as a finished ingest or pipeline delivery does.

    Then, unless told not to *wait*, have the builder rebuild now rather than after its quiet period.
    """
    dispatch.consume(
        [
            JobEvent(
                type=DATASET_UPDATED_EVENT_TYPE,
                source=f"/datasets/{dataset_id}",
                data={"dataset_id": dataset_id},
                event_id=f"update-{dataset_id}",
                time=datetime.now(UTC),
            )
            for dataset_id in dataset_ids
        ]
    )
    if wait:
        build.run_pending()


def _card(client: TestClient, card: str, feature: str = "D1", **headers: str) -> list[tuple[Any, ...]]:
    """The profile's rows of *card* for *feature*, read as a table's: (period, part, value, comparison, unit)."""
    response = client.get("/tables/overview/rows", params={"feature": feature}, headers=headers)
    assert response.status_code == 200, response.text
    rows = [
        (row["period"], row["part"], row["value"], row["comparison"], row["card_unit"])
        for row in response.json()["items"]
        if row["card"] == card
    ]
    return sorted(rows, key=lambda row: (row[0] or "", row[1] or ""))


def _notes(client: TestClient) -> dict[str, str | None]:
    """The profile's inputs, as its dataset's provenance lists them, each with its note."""
    inputs = client.get("/datasets/overview", headers=OPERATOR).json()["provenance"]["inputs"]
    return {item["dataset_id"]: item["note"] for item in inputs}


def test_a_profile_is_a_table_rebuilt_after_the_tables_it_reads_update(
    client: TestClient, instance: Path, restart_writer: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _rain("01", 100.0, 80.0)
    _rain("02", 120.0, 90.0)
    _per_feature("rain_mean", "Mean rainfall", 110.0, 95.0, unit="mm")
    _per_feature("elevation", "Elevation", 1500.0, None)  # D/2 has no value, as a district outside a band
    _land({None: (0.1, 0.2), "10": (0.6, 0.3), "50": (0.4, 0.7)})  # None: a part with no class

    assert client.get("/tables/overview/rows").status_code == 404  # not built before an update or a start
    assert [profile["id"] for profile in client.get("/profiles").json()] == ["overview"]

    # A burst of updates is rebuilt once, after it, off the thread of the jobs that announced them.
    with monkeypatch.context() as counting:
        builders: list[str] = []
        unwrapped = build.build

        def counted(*args: Any) -> Any:
            builders.append(current_thread().name)
            return unwrapped(*args)

        counting.setattr(build, "build", counted)
        counting.setattr(build, "QUIET_SECONDS", 60.0)
        _updated("rain", wait=False)
        _updated("elevation", wait=False)
        assert client.get("/tables/overview/rows").status_code == 404
        build.run_pending()
        assert builders == ["profile-builder"]
    # The sum rows, each against the district's long-term mean, matched on the feature alone.
    assert _card(client, "rain") == [
        ("2026-01-01", None, 100.0, 110.0, "mm"),
        ("2026-02-01", None, 120.0, 110.0, "mm"),
    ]
    # Split by class: each class matched to the comparison's same class, a null one included.
    assert _card(client, "land_cover") == [
        ("2026-01-01", None, 0.1, 0.1, None),
        ("2026-01-01", "10", 0.6, 0.6, None),
        ("2026-01-01", "50", 0.4, 0.4, None),
    ]
    assert _card(client, "elevation") == [(None, None, 1500.0, None, "m")]
    # A feature id may hold a slash, as an OpenStreetMap id (`node/123`) does.
    assert _card(client, "elevation", "D/2") == [(None, None, None, None, "m")]
    # Each row has its card's period type, as its unit; a card left out is noted on its table,
    # and one whose table is not published is only logged.
    rows = client.get("/tables/overview/rows", params={"feature": "D1"}).json()["items"]
    assert {row["card"]: row["card_period_type"] for row in rows} == {
        "rain": "monthly",
        "land_cover": "monthly",
        "elevation": None,
    }
    assert _notes(client) == {
        "districts": None,
        "elevation": None,
        "land": None,
        "rain": "card 'rain_all' is left out: it has more than one row per feature and period; "
        "select one with 'where', or split by a column with 'by'",
        "rain_mean": None,
    }
    # The definition gives the layout, a label defaulting to its table's name.
    [rainfall, land] = client.get("/profiles/overview").json()["sections"]
    assert [card["label"] for card in rainfall["cards"]] == ["Rainfall", "Rainfall by district"]
    assert [card["label"] for card in land["cards"]] == ["Elevation", "land", "ndvi"]

    # The profile is a table dataset under its own id, read and described as any table, with
    # each feature's rows together.
    assert client.get("/datasets/overview").json()["dataset_name"] == "Place overview"
    response = client.get("/tables/overview/data.parquet")
    features = [row["feature_id"] for row in pq.read_table(io.BytesIO(response.content)).to_pylist()]
    assert features == ["D/2"] * 6 + ["D1"] * 6
    collection = client.get("/stac/tables/overview/collection.json").json()
    assert {link["href"] for link in collection["links"] if link["rel"] == "derived_from"} == {
        "../rain/collection.json",
        "../rain_mean/collection.json",
        "../elevation/collection.json",
        "../land/collection.json",
        "../../vectors/districts/collection.json",
    }
    assert client.get("/profiles/overview").json()["features"] == ["districts"]
    assert client.get("/profiles/overview").json()["links"][1] == {
        "rel": "data",
        "href": "http://testserver/tables/overview/data.parquet",
    }

    # Its builder is its one writer: a pipeline or a workflow run saved once is refused.
    for pipeline_id, once in (("rain-pipeline", False), (None, True)):
        with pytest.raises(ValueError, match="is a profile, which its builder writes"):
            store.require_writer("overview", pipeline_id, once=once)

    # A new month reaches the profile with the update that wrote it; another table's update rebuilds nothing.
    _rain("03", 60.0, 50.0)
    _updated("rain", "unrelated")
    assert _card(client, "rain")[-1] == ("2026-03-01", None, 60.0, 110.0, "mm")
    assert build.rebuild_stale(["unrelated"]) == []
    # A card whose table cannot be read is left out, and built again by the next check.
    _rain("03", 65.0, 50.0)
    with monkeypatch.context() as failing:
        read_rows = store.read_rows

        def unavailable(record: Any, **kwargs: Any) -> Any:
            if record.dataset_id == "rain":
                raise OSError("storage unavailable")
            return read_rows(record, **kwargs)

        failing.setattr(store, "read_rows", unavailable)
        _updated("rain")
    assert _card(client, "rain") == []
    build.reconcile()
    build.run_pending()
    assert _card(client, "rain")[-1] == ("2026-03-01", None, 65.0, 110.0, "mm")
    # A comparison in another unit is not compared.
    definition = instance / "profiles" / "overview.yaml"
    definition.write_text(PROFILE.replace("compare_to: rain_mean", "compare_to: rain_mean_m"))
    reset_profile_caches()
    _per_feature("rain_mean_m", "Mean rainfall", 0.11, 0.095, unit="m")
    _updated("rain_mean_m")
    assert _card(client, "rain")[-1] == ("2026-03-01", None, 65.0, None, "mm")
    assert _notes(client)["rain_mean_m"] == "card 'rain' is not compared with it: it is in m, not mm"
    # So is one of another period type, though its days start on the card's months.
    definition.write_text(PROFILE.replace("compare_to: rain_mean", "compare_to: rain_daily"))
    reset_profile_caches()
    store.write_rows(
        dataset_id="rain_daily",
        collection_id="districts",
        rows=[
            {"feature_id": feature, "period_start": "2026-03-01", "value": 2.0, "reducer": "sum", "unit": "mm"}
            for feature in ("D1", "D/2")
        ],
        period_type="daily",
    )
    _updated("rain_daily")
    assert _card(client, "rain")[-1] == ("2026-03-01", None, 65.0, None, "mm")
    assert _notes(client)["rain_daily"] == "card 'rain' is not compared with it: it has daily periods, not monthly"
    # `where` on a number column, in the card and its comparison; a value the column cannot hold
    # leaves that card out, and the others are built.
    definition.write_text(
        PROFILE
        + "  - title: Forecast\n    cards:\n"
        + "      - {table: forecast, where: {member: 0}, compare_to: forecast}\n"
        + "      - {id: forecast_typo, table: forecast, where: {member: zero}}\n"
    )
    reset_profile_caches()
    store.write_rows(
        dataset_id="forecast",
        collection_id="districts",
        rows=[
            {"feature_id": feature, "period_start": "2026-04-01", "member": member, "value": value, "unit": "mm"}
            for feature in ("D1", "D/2")
            for member, value in ((0, 70.0), (1, 75.0))
        ],
        period_type="monthly",
    )
    _updated("forecast")
    assert _card(client, "forecast") == [("2026-04-01", None, 70.0, 70.0, "mm")]
    assert _notes(client)["forecast"] == (
        "card 'forecast_typo' is left out: it cannot be selected with 'where': "
        "column 'member' holds int32 values, not 'zero'"
    )
    # Deleting a table it reads rebuilds it without that table's rows.
    assert client.delete("/datasets/forecast", headers=OPERATOR).status_code == 204
    build.run_pending()
    assert _card(client, "forecast") == []
    assert "forecast" not in _notes(client)
    definition.write_text(PROFILE)
    reset_profile_caches()
    _updated("rain")

    # A restricted table's values are not published in a profile: restricting one rebuilds it without them.
    restricted = {"mode": "restricted", "readers": ["token:notebook"]}
    assert client.put("/datasets/elevation/access", json=restricted, headers=OPERATOR).status_code == 200
    # Until then, the profile is held to the table's readers, in the API and the bucket alike,
    # also while a rebuild fails.
    assert client.get("/tables/overview/rows").status_code == 401
    assert client.get("/tables/overview/rows", headers=BOB).status_code == 403
    assert _card(client, "elevation", **ALICE) == [(None, None, 1500.0, None, "m")]
    assert not bucket_reads.readable_by_anyone("overview")
    with monkeypatch.context() as failing:
        failing.setattr(store, "write_rows", lambda **_: (_ for _ in ()).throw(OSError("storage unavailable")))
        build.run_pending()
    assert client.get("/tables/overview/rows").status_code == 401
    build.reconcile()
    build.run_pending()
    assert _card(client, "elevation") == []
    assert bucket_reads.readable_by_anyone("overview")
    # The files it replaced, which hold the table's values, are removed with it.
    root = store._dataset_root("overview")  # pyright: ignore[reportPrivateUsage]
    assert len(storage.files(root, ".parquet")) == 1
    assert "elevation" not in _notes(client)  # its id is not published in another dataset's provenance
    assert client.put("/datasets/elevation/access", json={"mode": "unrestricted"}, headers=OPERATOR).status_code == 200
    build.run_pending()
    assert _card(client, "elevation") == [(None, None, 1500.0, None, "m")]
    # A collection's rows are removed once it is restricted, or none of its cards has values,
    # here the profile's only card reading a table restricted since.
    definition.write_text(
        "id: overview\ntitle: Place overview\nfeatures: [districts]\n"
        "sections:\n  - title: Land\n    cards:\n      - table: elevation\n"
    )
    reset_profile_caches()
    _updated("elevation")
    for dataset_id in ("districts", "elevation"):
        assert client.put(f"/datasets/{dataset_id}/access", json=restricted, headers=OPERATOR).status_code == 200
        build.run_pending()
        assert client.get("/tables/overview/rows", headers=OPERATOR).json()["items"] == []
        assert dataset_id not in _notes(client)
        assert client.put(f"/datasets/{dataset_id}/access", json={"mode": "unrestricted"}, headers=OPERATOR)
        if dataset_id == "districts":
            build.run_pending()
            assert _card(client, "elevation") == [(None, None, 1500.0, None, "m")]
    definition.write_text(PROFILE)
    reset_profile_caches()
    _updated("rain")
    # The profile's own table is restricted as any dataset is.
    assert client.put("/datasets/overview/access", json=restricted, headers=OPERATOR).status_code == 200
    assert client.get("/tables/overview/rows").status_code == 401
    assert client.get("/tables/overview/rows", headers=BOB).status_code == 403

    # A new version of the collection leaves out rows computed for the earlier boundaries.
    _register_districts(_box("D1", 30, -2), _box("D/2", 31, -1))
    _updated("districts")
    assert _card(client, "rain", **ALICE) == []
    assert _card(client, "elevation", **ALICE) == [(None, None, 1500.0, None, "m")]  # its schema has no version column
    _rain("03", 60.0, 50.0)  # for the new version
    _updated("rain")

    # Definitions are read at startup (`reset_profile_caches` stands in for it): a display key
    # changes nothing, a data key rebuilds.
    definition.write_text(PROFILE.replace("label: Rainfall", "label: Rain").replace("chart: none", "chart: series"))
    reset_profile_caches()
    assert build.is_current(_overview(), "districts")
    definition.write_text(PROFILE.replace("where: {reducer: sum}", "where: {reducer: mean}"))
    reset_profile_caches()
    assert not build.is_current(_overview(), "districts")
    restart_writer()
    writer_lease.release_all()  # each start as a new process
    assert build.is_current(_overview(), "districts")
    assert _card(client, "rain", **ALICE) == [("2026-03-01", None, pytest.approx(2.0), 110.0, "mm")]


@pytest.mark.parametrize(
    ("definition", "message"),
    [
        (PROFILE.replace("chart: none", "colour: red"), "overview.yaml, line 14: unknown key 'colour'"),
        (PROFILE.replace("      - table: ndvi", "      - table: elevation"), "more than one card 'elevation'"),
        (PROFILE.replace("label: Rainfall", "history: ten years"), "line 6: 'history' must be a number of years"),
        (
            PROFILE.replace("sections:", "features: districts\nsections:"),
            "line 1: profile 'overview' names its feature",
        ),
    ],
)
def test_a_definition_that_is_wrong_is_refused_naming_its_file_and_line(
    instance: Path, client: TestClient, definition: str, message: str
) -> None:
    (instance / "profiles" / "overview.yaml").write_text(definition, encoding="utf-8")
    reset_profile_caches()
    with pytest.raises(ValueError, match=message.replace("(", r"\(")):
        list_profiles()
    assert message in client.get("/profiles").json()["detail"]


def _overview() -> Any:
    profile = get_profile("overview")
    assert profile is not None
    return profile
