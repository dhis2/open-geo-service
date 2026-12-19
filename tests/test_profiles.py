"""Profiles per feature: table datasets bundled from the table datasets they read (CLIM-1764)."""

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

PROFILE = """\
id: overview
title: Place overview
collection: districts
indicators:
  - rain
  - rain_reducers
  - rain_mean
  - elevation
  - ndvi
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


def _rain(month: str, d1: float, d2: float, dataset_id: str = "rain") -> None:
    """Each district's monthly rainfall in mm; `rain_reducers` also holds its daily mean, a second row."""
    reducers = (("sum", 1.0), ("mean", 1 / 30)) if dataset_id == "rain_reducers" else (("sum", 1.0),)
    rows = [
        {"feature_id": feature, "period_start": f"2026-{month}-01", "value": value * scale, "reducer": reducer}
        for feature, value in (("D1", d1), ("D/2", d2))
        for reducer, scale in reducers
    ]
    store.write_rows(
        dataset_id=dataset_id,
        collection_id="districts",
        rows=[{**row, "unit": "mm"} for row in rows],
        dataset_name="Rainfall by district",
        period_type="monthly",
        written_at=datetime.now(UTC),
    )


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


def _indicator(client: TestClient, indicator: str, feature: str = "D1", **headers: str) -> list[tuple[Any, ...]]:
    """The profile's rows of *indicator* for *feature*, read as a table's: (period, value, unit)."""
    response = client.get("/tables/overview/rows", params={"feature": feature}, headers=headers)
    assert response.status_code == 200, response.text
    rows = [
        (row["period"], row["value"], row["indicator_unit"])
        for row in response.json()["items"]
        if row["indicator"] == indicator
    ]
    return sorted(rows, key=lambda row: row[0] or "")


def _notes(client: TestClient) -> dict[str, str | None]:
    """The profile's inputs, as its dataset's provenance lists them, each with its note."""
    inputs = client.get("/datasets/overview", headers=OPERATOR).json()["provenance"]["inputs"]
    return {item["dataset_id"]: item["note"] for item in inputs}


def test_a_profile_is_a_table_rebuilt_after_the_tables_it_reads_update(
    client: TestClient, instance: Path, restart_writer: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _rain("01", 100.0, 80.0)
    _rain("02", 120.0, 90.0)
    _rain("01", 100.0, 80.0, dataset_id="rain_reducers")
    _per_feature("rain_mean", "Mean rainfall", 110.0, 95.0, unit="mm")
    # D1's row rewritten without a unit, which is then the table's.
    store.write_rows(dataset_id="rain_mean", collection_id="districts", rows=[{"feature_id": "D1", "value": 110.0}])
    _per_feature("elevation", "Elevation", 1500.0, None)  # D/2 has no value, as a district outside a band

    assert client.get("/tables/overview/rows").status_code == 404  # not built before an update or a start
    # Its builder is its one writer from the definition on: a pipeline or a workflow run saved once is refused.
    for pipeline_id, once in (("rain-pipeline", False), (None, True)):
        with pytest.raises(ValueError, match="is a profile, which its builder writes"):
            store.require_writer("overview", pipeline_id, once=once)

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
    assert _indicator(client, "rain") == [("2026-01-01", 100.0, "mm"), ("2026-02-01", 120.0, "mm")]
    assert _indicator(client, "rain_mean") == [(None, 110.0, "mm")]
    assert _indicator(client, "elevation") == [(None, 1500.0, "m")]
    # A feature id may hold a slash, as an OpenStreetMap id (`node/123`) does.
    assert _indicator(client, "elevation", "D/2") == [(None, None, "m")]
    # Each row has its indicator's period type, as its unit; an indicator left out is noted on its table,
    # and one whose table is not published is only logged.
    rows = client.get("/tables/overview/rows", params={"feature": "D1"}).json()["items"]
    assert {row["indicator"]: row["indicator_period_type"] for row in rows} == {
        "rain": "monthly",
        "rain_mean": None,
        "elevation": None,
    }
    assert _notes(client) == {
        "districts": None,
        "elevation": None,
        "rain": None,
        "rain_mean": None,
        "rain_reducers": "left out of the profile: it has more than one row per feature and period",
    }

    # The profile is a table dataset under its own id, read and described as any table, with
    # each feature's rows together.
    assert client.get("/datasets/overview").json()["dataset_name"] == "Place overview"
    response = client.get("/tables/overview/data.parquet")
    features = [row["feature_id"] for row in pq.read_table(io.BytesIO(response.content)).to_pylist()]
    assert features == ["D/2"] * 4 + ["D1"] * 4
    collection = client.get("/stac/tables/overview/collection.json").json()
    assert {link["href"] for link in collection["links"] if link["rel"] == "derived_from"} == {
        "../rain/collection.json",
        "../rain_reducers/collection.json",
        "../rain_mean/collection.json",
        "../elevation/collection.json",
        "../../vectors/districts/collection.json",
    }

    # A new month reaches the profile with the update that wrote it; another table's update rebuilds nothing.
    _rain("03", 60.0, 50.0)
    _updated("rain", "unrelated")
    assert _indicator(client, "rain")[-1] == ("2026-03-01", 60.0, "mm")
    assert build.rebuild_stale(["unrelated"]) == []
    # An indicator whose table cannot be read is left out, and built again by the next check.
    _rain("03", 65.0, 50.0)
    with monkeypatch.context() as failing:
        read_rows = store.read_rows

        def unavailable(record: Any, **kwargs: Any) -> Any:
            if record.dataset_id == "rain":
                raise OSError("storage unavailable")
            return read_rows(record, **kwargs)

        failing.setattr(store, "read_rows", unavailable)
        _updated("rain")
    assert _indicator(client, "rain") == []
    build.reconcile()
    build.run_pending()
    assert _indicator(client, "rain")[-1] == ("2026-03-01", 65.0, "mm")
    # A rewrite of a table left out changes no row, only what the build read: it is stored, so the profile is current.
    _rain("01", 101.0, 80.0, dataset_id="rain_reducers")
    _updated("rain_reducers")
    assert build.is_current(_overview())
    # Deleting a table it reads rebuilds it without that table.
    assert client.delete("/datasets/rain_reducers", headers=OPERATOR).status_code == 204
    build.run_pending()
    assert "rain_reducers" not in _notes(client)

    # A restricted table's values are not published in a profile: restricting one rebuilds it without them.
    restricted = {"mode": "restricted", "readers": ["token:notebook"]}
    assert client.put("/datasets/elevation/access", json=restricted, headers=OPERATOR).status_code == 200
    # Restricting does not change who reads the profile, as for any derived dataset
    # (docs/security/restricting-data-access.md): until a rebuild succeeds it keeps what it published.
    with monkeypatch.context() as failing:
        failing.setattr(store, "write_rows", lambda **_: (_ for _ in ()).throw(OSError("storage unavailable")))
        build.run_pending()
    assert _indicator(client, "elevation") == [(None, 1500.0, "m")]
    assert bucket_reads.readable_by_anyone("overview")
    build.reconcile()
    build.run_pending()
    assert _indicator(client, "elevation") == []
    assert "elevation" not in _notes(client)  # its id is not published in another dataset's provenance
    assert client.put("/datasets/elevation/access", json={"mode": "unrestricted"}, headers=OPERATOR).status_code == 200
    build.run_pending()
    assert _indicator(client, "elevation") == [(None, 1500.0, "m")]
    # Restricting its feature collection empties it.
    assert client.put("/datasets/districts/access", json=restricted, headers=OPERATOR).status_code == 200
    build.run_pending()
    assert client.get("/tables/overview/rows", headers=OPERATOR).json()["items"] == []
    assert "districts" not in _notes(client)
    assert client.put("/datasets/districts/access", json={"mode": "unrestricted"}, headers=OPERATOR).status_code == 200
    build.run_pending()
    assert _indicator(client, "elevation") == [(None, 1500.0, "m")]
    # The profile's own table is restricted as any dataset is.
    assert client.put("/datasets/overview/access", json=restricted, headers=OPERATOR).status_code == 200
    assert client.get("/tables/overview/rows").status_code == 401
    assert client.get("/tables/overview/rows", headers=BOB).status_code == 403

    # A new version of the collection leaves out rows computed for the earlier boundaries.
    _register_districts(_box("D1", 30, -2), _box("D/2", 31, -1))
    _updated("districts")
    assert _indicator(client, "rain", **ALICE) == []
    assert _indicator(client, "elevation", **ALICE) == [(None, 1500.0, "m")]  # its schema has no version column
    _rain("03", 60.0, 50.0)  # for the new version
    _updated("rain")
    assert _indicator(client, "rain", **ALICE) == [("2026-03-01", 60.0, "mm")]

    # Definitions are read at startup (`reset_profile_caches` stands in for it); any change rebuilds,
    # a new title too.
    definition = instance / "profiles" / "overview.yaml"
    definition.write_text(PROFILE.replace("Place overview", "Districts at a glance"))
    reset_profile_caches()
    assert not build.is_current(_overview())
    restart_writer()
    writer_lease.release_all()  # each start as a new process
    assert build.is_current(_overview())
    assert client.get("/datasets/overview", headers=ALICE).json()["dataset_name"] == "Districts at a glance"


@pytest.mark.parametrize(
    ("definition", "message"),
    [
        (PROFILE.replace("indicators:", "sections:"), "overview.yaml, line 1: unknown key 'sections'"),
        (PROFILE.replace("  - rain\n", "  - {table: rain}\n"), "line 1: profile 'overview' must have 'indicators'"),
        (PROFILE.replace("  - ndvi", "  - elevation"), "lists table dataset 'elevation' more than once"),
        (PROFILE.replace("collection: districts\n", ""), "line 1: profile 'overview' must name its feature collection"),
        ("id: [overview\n", "overview.yaml is not valid YAML"),
    ],
)
def test_a_definition_that_is_wrong_is_refused_naming_its_file_and_line(
    instance: Path, definition: str, message: str
) -> None:
    (instance / "profiles" / "overview.yaml").write_text(definition, encoding="utf-8")
    reset_profile_caches()
    with pytest.raises(ValueError, match=message.replace("(", r"\(").replace("[", r"\[")):
        list_profiles()


def _overview() -> Any:
    profile = get_profile("overview")
    assert profile is not None
    return profile
