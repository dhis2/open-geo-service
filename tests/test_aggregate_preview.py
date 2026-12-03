"""The dataset page's "Values per area" panel: the graph it carries runs through POST /result (CLIM-2124).

The raster is the vector-collection tests' synthetic one, two months that are 1.0 in the west
half and 3.0 in the east, beside two published regions covering those halves. The tests send the
page's graph as the page's script does, changing only the areas, the range and the statistic.
"""

import csv
import io
import json
import re
from typing import Any

import pytest
from fastapi.testclient import TestClient

from open_geo_service.data_registry.services import datasets as registry_datasets
from open_geo_service.features import services as feature_services
from open_geo_service.ingestions import services as ingestion_services
from open_geo_service.ingestions.schemas import ArtifactProvenance, ArtifactRecord, CoverageTemporal
from open_geo_service.openeo import execution
from open_geo_service.tables import store as table_store
from tests.test_authentication import (
    CLIENT_SECRET,
    _bearer,  # pyright: ignore[reportPrivateUsage]
    auth_on,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from tests.test_openeo_vector_collections import (
    _box,  # pyright: ignore[reportPrivateUsage]
    _rain_cube,  # pyright: ignore[reportPrivateUsage]
    _raster_record,  # pyright: ignore[reportPrivateUsage]
    isolated_store,  # noqa: F401  # pyright: ignore[reportUnusedImport]
    regions,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)

_HTML = {"Accept": "text/html"}


@pytest.fixture
def rain(monkeypatch: pytest.MonkeyPatch, regions: ArtifactRecord) -> None:  # noqa: F811
    """A published raster beside the published regions; only its store is faked.

    Its record goes into the index as stored, since registering one checks for the store.
    """
    record = _raster_record()
    ingestion_services._mutate_records(lambda records: records.append(record))  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(execution, "_open_artifact", _rain_cube)


def _graph(page: str) -> dict[str, Any]:
    found = re.search(r"<script type=\"application/json\" data-aggregate-graph>(.*?)</script>", page, re.S)
    assert found is not None, "the page carries no preview graph"
    return json.loads(found.group(1))


def _run(client: TestClient, graph: dict[str, Any], **changes: Any) -> list[dict[str, str]]:
    """Send the page's graph as its script does, and read the CSV back."""
    if "areas" in changes:
        graph["areas"]["arguments"]["id"] = changes["areas"]
    if "statistic" in changes:
        graph["zonal"]["arguments"]["reducer"] = changes["statistic"]
    if "start" in changes:
        graph["load"]["arguments"]["temporal_extent"] = [changes["start"], changes["end"]]
    response = client.post("/result", json={"process": {"process_graph": graph}})
    assert response.status_code == 200, response.text
    return list(csv.DictReader(io.StringIO(response.text)))


def test_the_page_previews_values_per_area_through_post_result(client: TestClient, rain: None) -> None:
    page = client.get("/datasets/rain", headers=_HTML).text

    # The published regions are offered, with the property the map joins on, over the whole range:
    # two months, fewer than a preview's default number of periods.
    assert re.search(r'<option value="regions" data-id-property="code"', page)
    assert 'value="2025-01-01" min="2025-01-01" max="2025-02-01"' in page
    assert 'value="2025-02-01" min="2025-01-01" max="2025-02-01"' in page
    graph = _graph(page)
    assert graph["load"]["arguments"]["temporal_extent"] == ["2025-01-01", "2025-02-01"]

    rows = _run(client, graph, statistic="max")
    assert {(row["t"], row["feature_id"], float(row["tp"])) for row in rows} == {
        ("2025-01-01", "WEST", 1.0),
        ("2025-01-01", "EAST", 3.0),
        ("2025-02-01", "WEST", 1.0),
        ("2025-02-01", "EAST", 3.0),
    }
    # A narrower range from the inputs: one month.
    assert {row["t"] for row in _run(client, _graph(page), start="2025-02-01", end="2025-02-01")} == {"2025-02-01"}

    # The result names areas by id; the table reads their names from the collection. The regions
    # have none, so they are listed by id; a collection with names gives them.
    assert client.get("/features/regions/names").json() == {}
    feature_services.refresh_feature_collection(
        template={"id": "named", "name": "Named", "id_property": "code"},
        features={
            "type": "FeatureCollection",
            "features": [{**_box("WEST", 0, 0, 2, 4), "properties": {"code": "WEST", "name": "West"}}],
        },
    )
    assert client.get("/features/named/names").json() == {"WEST": "West"}
    assert "Kept up to date as" not in page

    # A table computed from the dataset is linked, before any preview.
    table_store.write_rows(
        dataset_id="rain_regions",
        collection_id="regions",
        rows=[{"feature_id": "WEST", "period_start": "2025-01-01", "value": 1.0, "reducer": "mean"}],
        dataset_name="Rain by region",
        period_type="monthly",
        provenance=ArtifactProvenance(producer_job_id="job-1", execution={"sources": [{"collection_id": "rain"}]}),
    )
    page = client.get("/datasets/rain", headers=_HTML).text
    assert re.search(r'Kept up to date as\s*<a href="/datasets/rain_regions">Rain by region</a>', page)

    # A longer dataset starts with its last twelve months.
    long = _raster_record("long")
    long.coverage.temporal = CoverageTemporal(start="2020-01-01", end="2026-07-01")
    ingestion_services._mutate_records(lambda records: records.append(long))  # pyright: ignore[reportPrivateUsage]
    graph = _graph(client.get("/datasets/long", headers=_HTML).text)
    assert graph["load"]["arguments"]["temporal_extent"] == ["2025-08-01", "2026-07-01"]


def test_a_categorical_dataset_is_previewed_as_class_shares(
    client: TestClient, rain: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    template = {"id": "rain", "classes": [{"value": 1, "label": "dry"}, {"value": 3, "label": "wet"}]}
    monkeypatch.setattr(registry_datasets, "get_dataset", lambda dataset_id: template if dataset_id == "rain" else None)

    def classed(artifact: Any) -> Any:
        cube = _rain_cube(artifact)
        cube["tp"] = cube["tp"].astype("int16")
        cube["tp"].attrs.update({"flag_values": [1, 3], "flag_meanings": "dry wet"})
        return cube

    monkeypatch.setattr(execution, "_open_artifact", classed)
    page = client.get("/datasets/rain", headers=_HTML).text

    # Shares are the one statistic offered, so there is nothing to choose, and a share per class
    # costs a pass over the grid each, so a preview starts with the latest period only.
    assert 'id="aggregate-statistic"' not in page
    graph = _graph(page)
    assert graph["load"]["arguments"]["temporal_extent"] == ["2025-02-01", "2025-02-01"]
    shares = {(row["feature_id"], row["class_label"]): float(row["tp"]) for row in _run(client, graph)}
    assert shares == {("WEST", "dry"): 1.0, ("WEST", "wet"): 0.0, ("EAST", "dry"): 0.0, ("EAST", "wet"): 1.0}


def test_the_preview_is_offered_to_a_signed_in_user_only(
    client: TestClient,
    rain: None,
    auth_on: None,  # noqa: F811
) -> None:
    signed_out = client.get("/datasets/rain", headers=_HTML).text
    assert "to preview this dataset's values per area" in signed_out
    assert "data-aggregate-graph" not in signed_out

    # A user signed in below the operator tier may run it: POST /result takes a signed-in user.
    signed_in = {**_HTML, **_bearer(CLIENT_SECRET)}
    page = client.get("/datasets/rain", headers=signed_in).text
    graph = _graph(page)
    response = client.post("/result", json={"process": {"process_graph": graph}}, headers=_bearer(CLIENT_SECRET))
    assert response.status_code == 200, response.text
