"""Profiles per feature, built from table datasets into one Parquet file per collection (CLIM-1764)."""

from __future__ import annotations

import io
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from threading import current_thread
from typing import Any

import httpx
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from open_geo_service import config as api_config
from open_geo_service import storage
from open_geo_service.jobs import dispatch
from open_geo_service.jobs.models import DATASET_UPDATED_EVENT_TYPE, JobEvent
from open_geo_service.profiles import build
from open_geo_service.profiles.definitions import get_profile, list_profiles, reset_profile_caches
from open_geo_service.stac.catalog_files import write_catalog
from open_geo_service.storage import layout, writer_lease
from open_geo_service.storage.s3 import S3Settings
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
    _rashid,  # pyright: ignore[reportPrivateUsage]
    public_bucket,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from tests.test_table_datasets import _box, _register_districts  # pyright: ignore[reportPrivateUsage]

ALICE, BOB, OPERATOR = _bearer(CLIENT_SECRET), _bearer(OTHER_SECRET), _bearer(OPERATOR_SECRET)

PROFILE = """\
id: overview
title: Place overview
features: [districts]
sections:
  - title: Rainfall
    cards:
      - table: rain
        where: {reducer: sum}
        compare_to: rain_mean
        label: Rainfall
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


def _land(shares: dict[str, tuple[float, float]]) -> None:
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


def test_a_profile_is_rebuilt_after_its_tables_update_and_served_per_feature(
    client: TestClient, instance: Path, restart_writer: Any, storage_backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _rain("01", 100.0, 80.0)
    _rain("02", 120.0, 90.0)
    _per_feature("rain_mean", "Mean rainfall", 110.0, 95.0, unit="mm")
    _per_feature("elevation", "Elevation", 1500.0, None)  # D/2 has no value, as a district outside a band
    _land({"10": (0.6, 0.3), "50": (0.4, 0.7)})

    url = "/profiles/overview/districts/features/D1"
    assert client.get(url).status_code == 404  # not built before an update or a start
    assert [profile["id"] for profile in client.get("/profiles").json()] == ["overview"]

    # A burst of updates is rebuilt once, after it, off the thread of the jobs that announced them.
    with monkeypatch.context() as counting:
        builders: list[str] = []
        unwrapped = build.build

        def counted(*args: Any) -> Path:
            builders.append(current_thread().name)
            return unwrapped(*args)

        counting.setattr(build, "build", counted)
        counting.setattr(build, "QUIET_SECONDS", 60.0)
        _updated("rain", wait=False)
        _updated("elevation", wait=False)
        assert client.get(url).status_code == 404
        build.run_pending()
        assert builders == ["profile-builder"]
    profile = client.get(url).json()
    rainfall, land = profile["sections"]
    [rain] = rainfall["cards"]
    assert (rain["label"], rain["unit"], rain["chart"], rain["period_type"]) == ("Rainfall", "mm", "series", "monthly")
    # The sum rows, each against the district's long-term mean, matched on the feature alone.
    assert rain["latest"] == {
        "period": "2026-02",
        "period_start": "2026-02-01",
        "value": 120.0,
        "comparison": 110.0,
        "difference": 10.0,
    }
    assert [(point["period"], point["value"]) for point in rain["series"]] == [("2026-01", 100.0), ("2026-02", 120.0)]
    assert rain["links"][0] == {"rel": "source", "href": "http://testserver/datasets/rain"}
    [elevation, land_cover] = land["cards"]
    # Split by class: every class of the latest period together, each matched to the comparison's same class.
    assert land_cover["by"] == "class"
    assert land_cover["latest"] == {
        "period": "2026-01",
        "period_start": "2026-01-01",
        "parts": [
            # In the order `part_labels` lists them, then the others.
            {"part": "50", "label": "Tree cover", "value": 0.4, "comparison": 0.4, "difference": 0.0},
            {"part": "10", "label": "10", "value": 0.6, "comparison": 0.6, "difference": 0.0},
        ],
    }
    assert (elevation["label"], elevation["unit"], elevation["chart"]) == ("Elevation", "m", "none")
    assert elevation["latest"]["period"] is None and elevation["latest"]["value"] == 1500.0
    assert profile["left_out"] == [
        {
            "card": "rain_all",
            "table": "rain",
            "reason": (
                "table dataset 'rain' has more than one row per feature and period; "
                "select one with 'where', or split by a column with 'by'"
            ),
        },
        {"card": "ndvi", "table": "ndvi", "reason": "table dataset 'ndvi' is not published"},
    ]
    # A feature id may hold a slash, as an OpenStreetMap id (`node/123`) does.
    other = client.get("/profiles/overview/districts/features/D/2").json()
    assert {"card": "elevation", "table": "elevation", "reason": "no values for this feature"} in other["left_out"]

    # The collection's file is in the catalog, on disk or in the bucket, in the folder of the
    # definition it is built from, and holds the same rows, sorted by feature, for a client reading ranges.
    built = build.file_path(_overview(), "districts")
    assert storage.key(built) == f"catalog/profiles/overview/{_overview().data_digest()[:12]}/districts.parquet"
    assert storage.exists(built)
    response = client.get("/profiles/overview/districts/data.parquet")
    assert response.status_code == 200
    rows = pq.read_table(io.BytesIO(response.content)).to_pylist()
    assert [row["feature_id"] for row in rows] == ["D/2"] * 5 + ["D1"] * 5
    assert [(row["card"], row["value"], row["comparison"]) for row in rows if row["feature_id"] == "D1"] == [
        ("elevation", 1500.0, None),
        ("land_cover", 0.6, 0.6),
        ("land_cover", 0.4, 0.4),
        ("rain", 100.0, 110.0),
        ("rain", 120.0, 110.0),
    ]
    # The catalog describes it, with the file as its collection's asset, read as any dataset's.
    collection = client.get("/stac/profiles/overview/collection.json").json()
    digest = _overview().data_digest()[:12]
    assert (collection["id"], collection["title"]) == ("profiles/overview", "Place overview")
    assert collection["assets"]["districts"]["href"] == f"./{digest}/districts.parquet"
    assert {link["href"] for link in collection["links"] if link["rel"] == "derived_from"} == {
        "../../tables/rain/collection.json",
        "../../tables/rain_mean/collection.json",
        "../../tables/elevation/collection.json",
        "../../tables/land/collection.json",
        "../../vectors/districts/collection.json",
    }
    assert client.get(f"/stac/profiles/overview/{digest}/districts.parquet").content == response.content
    # Its columns described, its time range that of the cards with periods (land is for 2026-01 only).
    assert [column["name"] for column in collection["table:columns"]][:2] == ["card", "feature_id"]
    assert all(column["description"] for column in collection["table:columns"])
    assert collection["extent"]["temporal"]["interval"] == [["2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z"]]
    readme = client.get("/stac/profiles/overview/README.md").text
    assert "## Licence" in readme and "## Provenance" in readme
    assert "- Computed from: [rain](../../tables/rain/collection.json)" in readme
    # Its example names a feature in the file, so it runs as written.
    assert "WHERE feature_id = 'D/2';" in client.get("/stac/profiles/overview/AGENTS.md").text
    if storage_backend == "local":
        # rashid finds nothing in it that it does not find in the tables it reads, which in this
        # test have neither a template nor an instance address.
        findings = _rashid(instance.parent / "catalog")
        errors = [f for f in findings if f["severity"] == "error"]
        ours = {f["rule_id"] for f in errors if f["path"].startswith("profiles/")}
        assert ours and ours <= {f["rule_id"] for f in errors if f["path"].startswith("tables/")}
        # And no tabular warning: its columns and time range are described.
        assert not [f for f in findings if f["path"].startswith("profiles/") and f["rule_id"] == "PTL-DAT-015"]

    # A new month reaches the profile with the update that wrote it; another table's update rebuilds nothing.
    _rain("03", 60.0, 50.0)
    _updated("rain", "unrelated")
    assert client.get(url).json()["sections"][0]["cards"][0]["latest"]["difference"] == -50.0
    assert build.rebuild_stale(["unrelated"]) == []
    # A comparison in another unit is not compared.
    definition = instance / "profiles" / "overview.yaml"
    definition.write_text(PROFILE.replace("compare_to: rain_mean", "compare_to: rain_mean_m"))
    reset_profile_caches()
    _per_feature("rain_mean_m", "Mean rainfall", 0.11, 0.095, unit="m")
    _updated("rain_mean_m")
    rain = client.get(url).json()["sections"][0]["cards"][0]
    assert (rain["latest"]["comparison"], rain["latest"]["difference"]) == (None, None)
    assert rain["notes"] == ["comparison table dataset 'rain_mean_m' is in m, not mm; it is not compared"]
    # `where` on a number column, in the card and its comparison; a value the column cannot hold
    # leaves that card out, and the others are shown.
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
    profile = client.get(url).json()
    forecast = profile["sections"][2]["cards"][0]
    assert (forecast["latest"]["value"], forecast["latest"]["comparison"]) == (70.0, 70.0)
    assert {
        "card": "forecast_typo",
        "table": "forecast",
        "reason": "table dataset 'forecast' cannot be selected with 'where': column 'member' holds int32 values, "
        "not 'zero'",
    } in profile["left_out"]
    # Deleting a table it reads rebuilds it without that table's cards.
    assert client.delete("/datasets/forecast", headers=OPERATOR).status_code == 204
    build.run_pending()
    profile = client.get(url).json()
    assert profile["sections"][2]["cards"] == []
    assert {"card": "forecast", "table": "forecast", "reason": "table dataset 'forecast' is not published"} in profile[
        "left_out"
    ]
    definition.write_text(PROFILE)
    reset_profile_caches()
    _updated("rain")

    # Only readers of every table the profile reads may read it.
    restricted = {"mode": "restricted", "readers": ["token:notebook"]}
    assert client.put("/datasets/elevation/access", json=restricted, headers=OPERATOR).status_code == 200
    assert client.get(url).status_code == 401
    assert client.get(url, headers=BOB).status_code == 403
    assert client.get("/profiles/overview/districts/data.parquet", headers=BOB).status_code == 403

    # A new version of the collection leaves out rows computed for the earlier boundaries.
    _register_districts(_box("D1", 30, -2), _box("D/2", 31, -1))
    _updated("districts")
    profile = client.get(url, headers=ALICE).json()
    assert {"card": "rain", "table": "rain", "reason": "no values for this feature"} in profile["left_out"]
    assert profile["sections"][1]["cards"][0]["id"] == "elevation"  # its schema has no version column
    _rain("03", 60.0, 50.0)  # for the new version
    _updated("rain")

    # Definitions are read at startup (`reset_profile_caches` stands in for it): a display key
    # shows without a rebuild, a data key rebuilds.
    definition.write_text(PROFILE.replace("label: Rainfall", "label: Rain").replace("chart: none", "chart: series"))
    reset_profile_caches()
    assert client.get(url, headers=ALICE).json()["sections"][0]["cards"][0]["label"] == "Rain"
    assert build.is_current(_overview(), "districts")
    definition.write_text(PROFILE.replace("where: {reducer: sum}", "where: {reducer: mean}"))
    reset_profile_caches()
    assert not build.is_current(_overview(), "districts")
    # Not served until rebuilt into the new definition's folder, nor described, nor is the earlier
    # definition's file served; the next start removes it, and those of a collection or profile no
    # longer defined.
    assert client.get(url, headers=ALICE).status_code == 404
    assert client.get("/stac/profiles/overview/collection.json", headers=ALICE).status_code == 404
    assert client.get(f"/stac/profiles/overview/{digest}/districts.parquet", headers=ALICE).status_code == 404
    digest = _overview().data_digest()
    strays = [
        built,
        layout.profile_file("overview", "regions", digest),
        layout.profile_file("removed", "districts", digest),
    ]
    for stray in strays[1:]:
        staged = layout.staging_dir() / f"{stray.name}.writing"
        staged.parent.mkdir(parents=True, exist_ok=True)
        staged.write_bytes(storage.read(built))
        storage.write_file(stray, staged)
    assert all(storage.exists(stray) for stray in strays)
    restart_writer()
    writer_lease.release_all()  # each start as a new process
    assert not any(storage.exists(stray) for stray in strays)
    assert build.is_current(_overview(), "districts")
    assert client.get(url, headers=ALICE).json()["sections"][0]["cards"][0]["latest"]["value"] == pytest.approx(2.0)
    collection = client.get("/stac/profiles/overview/collection.json", headers=ALICE).json()
    assert collection["assets"]["districts"]["href"] == f"./{digest[:12]}/districts.parquet"
    # Restricted as the datasets it reads are.
    assert client.get("/stac/profiles/overview/collection.json", headers=BOB).status_code == 403
    assert "auth:refs" in collection["assets"]["districts"]


def _anonymous_status(url: str, status: int) -> int:
    """The status of a read of *url* without credentials, read again for up to 30 s until it is *status*.

    RustFS applies a bucket policy at once; AWS takes minutes (`test_catalog_files`).
    """
    deadline = time.monotonic() + 30
    while (answer := httpx.get(url).status_code) != status and time.monotonic() < deadline:
        time.sleep(0.5)
    return answer


def test_a_public_bucket_opens_a_profile_while_anyone_may_read_what_it_reads(
    request: pytest.FixtureRequest,
    storage_backend: str,
    client: TestClient,
    restart_writer: Any,
    monkeypatch: pytest.MonkeyPatch,
    instance: Path,
) -> None:
    if storage_backend == "local":
        pytest.skip("a bucket policy needs a bucket")
    settings: S3Settings = request.getfixturevalue("public_bucket")
    _rain("01", 100.0, 80.0)
    _per_feature("elevation", "Elevation", 1500.0, 900.0)
    _updated("rain")
    write_catalog()
    earlier = build.file_path(_overview(), "districts")
    collection_url = f"{settings.public_url}/profiles/overview/collection.json"

    def public_url(path: Path) -> str:
        return f"{settings.public_url}/{storage.key(path).removeprefix(f'{layout.CATALOG}/')}"

    def asset_url() -> str:
        """The collection's asset, read anonymously from the bucket and resolved against it."""
        assert _anonymous_status(collection_url, 200) == 200
        href = httpx.get(collection_url).json()["assets"]["districts"]["href"]
        return str(httpx.URL(collection_url).join(href))

    # The catalog in the bucket describes the profile, and its asset is the file, read anonymously.
    assert asset_url() == public_url(earlier)
    assert _anonymous_status(asset_url(), 200) == 200
    assert httpx.get(asset_url()).content == storage.read(earlier)

    # A changed definition is built into a folder of its own, and only that folder is described
    # and opened: the earlier definition's file, which may hold a table the definition no longer
    # reads, stays closed while it is left, here by a cleanup that fails.
    (instance / "profiles" / "overview.yaml").write_text(
        PROFILE.replace("where: {reducer: sum}", "where: {reducer: mean}")
    )
    reset_profile_caches()

    def unreachable() -> list[str]:
        raise OSError("the bucket is unreachable")

    with monkeypatch.context() as failing:
        failing.setattr(build, "remove_outdated", unreachable)
        restart_writer()
    writer_lease.release_all()  # each start as a new process
    write_catalog()  # as the rebuild does after the start; turned off for tests (conftest)
    current = build.file_path(_overview(), "districts")
    assert storage.exists(earlier) and storage.exists(current)
    assert _anonymous_status(public_url(earlier), 403) == 403
    assert asset_url() == public_url(current)
    assert httpx.get(asset_url()).content == storage.read(current)

    # Restricted as a dataset it reads is: neither its collection nor its file is open.
    restricted = {"mode": "restricted", "readers": ["token:notebook"]}
    assert client.put("/datasets/elevation/access", json=restricted, headers=OPERATOR).status_code == 200
    write_catalog()  # as the writer does after a restriction; turned off for tests (conftest)
    assert _anonymous_status(collection_url, 403) == 403
    assert _anonymous_status(public_url(current), 403) == 403


@pytest.mark.parametrize(
    ("definition", "message"),
    [
        (PROFILE.replace("chart: none", "colour: red"), "overview.yaml, line 14: unknown key 'colour'"),
        (PROFILE.replace("      - table: ndvi", "      - table: elevation"), "more than one card 'elevation'"),
        (PROFILE.replace("label: Rainfall", "history: ten years"), "line 7: 'history' must be a number of years"),
        (PROFILE.replace("features: [districts]\n", ""), "line 1: profile 'overview' must name its feature"),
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
