"""Feature collections in STAC with the table extension (CLIM-1069), and in openEO as vector cubes (CLIM-1326)."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import pystac
import pytest
from fastapi.testclient import TestClient

from open_geo_service import config as api_config
from open_geo_service.ingestions import services as ingestion_services
from open_geo_service.ingestions.schemas import (
    ArtifactCoverage,
    ArtifactFormat,
    ArtifactPublication,
    ArtifactRecord,
    ArtifactRequestScope,
    ArtifactVersion,
    CoverageSpatial,
    CoverageTemporal,
    PublicationStatus,
)
from open_geo_service.shared.geoparquet import PARQUET_MEDIA_TYPE
from open_geo_service.stac import document_parts, feature_collection, file_fields, raster_collection
from open_geo_service.stac import links as stac_links
from open_geo_service.stac import services as stac_services
from open_geo_service.storage import layout

from .conftest import store_records, stub_records

DATACUBE_FIELDS = ("cube:dimensions", "cube:variables")
ZARR_EXTENSION = "https://stac-extensions.github.io/zarr/v1.1.0/schema.json"
DATACUBE_EXTENSION = "https://stac-extensions.github.io/datacube/v2.3.0/schema.json"
TABLE_EXTENSION = "https://stac-extensions.github.io/table/v1.4.0/schema.json"


def _feature(code: str, level: int, geometry: dict[str, Any]) -> dict[str, Any]:
    return {"type": "Feature", "properties": {"orgUnitCode": code, "level": level}, "geometry": geometry}


def _collection_payload() -> dict[str, Any]:
    """Deliberately mixed geometry: primary_geometry names a column, not a single type."""
    return {
        "type": "FeatureCollection",
        "features": [
            _feature(
                "SL-W",
                2,
                {
                    "type": "Polygon",
                    "coordinates": [[[-13.5, 6.9], [-12.0, 6.9], [-12.0, 8.0], [-13.5, 8.0], [-13.5, 6.9]]],
                },
            ),
            _feature("SL-CLINIC", 4, {"type": "Point", "coordinates": [-10.5, 9.5]}),
        ],
    }


@pytest.fixture(autouse=True)
def _public_address(monkeypatch: pytest.MonkeyPatch) -> None:
    """Write the catalog for an instance that knows its public address, as these tests read the
    host's URL, which the files carry only then (`test_catalog_files.py`)."""
    monkeypatch.setenv("GEOSERVICE_BASE_URL", "http://testserver")


@pytest.fixture(autouse=True)
def isolated_store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    root = tmp_path / "catalog" / "vectors"
    monkeypatch.setattr(api_config, "get_data_root", lambda: tmp_path)
    monkeypatch.setattr(raster_collection, "_clear_xstac_collection_cache", lambda: None, raising=False)
    return root


@pytest.fixture
def districts(monkeypatch: pytest.MonkeyPatch) -> ArtifactRecord:
    """A real GeoParquet on disk, registered as an upload is: with no provider."""
    from open_geo_service.features import services as feature_services

    record = feature_services.refresh_feature_collection(
        template={"id": "districts", "name": "District boundaries", "id_property": "orgUnitCode"},
        features=_collection_payload(),
    )
    monkeypatch.setattr(ingestion_services, "_artifact_storage_exists", lambda _: True)
    return record


@pytest.fixture
def provided_districts(monkeypatch: pytest.MonkeyPatch) -> ArtifactRecord:
    """The same collection written by a provider run, whose provider describes `level` in the words of
    the template's `params`, and `orgUnitCode` not at all."""
    from open_geo_service.features import providers as feature_providers
    from open_geo_service.features import services as feature_services

    provider = feature_providers.feature_provider(
        "boundaries", columns=lambda params: {"level": f"Level in the {params['hierarchy']} hierarchy."}
    )(lambda **_: _collection_payload())
    template = {
        "id": "districts",
        "name": "District boundaries",
        "id_property": "orgUnitCode",
        "provider": "boundaries",
        "params": {"hierarchy": "health"},
    }
    monkeypatch.setattr(feature_providers, "load_feature_providers", lambda: {"boundaries": provider})
    monkeypatch.setattr(feature_services.feature_templates, "get_feature_template", lambda _: template)
    record = feature_services.refresh_feature_collection_from_provider("districts")
    monkeypatch.setattr(ingestion_services, "_artifact_storage_exists", lambda _: True)
    return record


def _raster(dataset_id: str = "chirps3_precipitation_daily") -> ArtifactRecord:
    path = f"/tmp/{dataset_id}.icechunk"
    return ArtifactRecord(
        artifact_id="r1",
        dataset_id=dataset_id,
        dataset_name="CHIRPS3 precipitation",
        variable="precip",
        period_type="daily",
        format=ArtifactFormat.ICECHUNK,
        path=path,
        asset_paths=[path],
        variables=["precip"],
        request_scope=ArtifactRequestScope(start="2026-01-01", end="2026-01-10"),
        coverage=ArtifactCoverage(
            spatial=CoverageSpatial(xmin=1.0, ymin=2.0, xmax=3.0, ymax=4.0),
            temporal=CoverageTemporal(start="2026-01-01", end="2026-01-10"),
        ),
        created_at=datetime(2026, 1, 10, tzinfo=UTC),
        publication=ArtifactPublication(status=PublicationStatus.PUBLISHED, collection_id=dataset_id),
    )


def _declare_template(monkeypatch: pytest.MonkeyPatch, template: dict[str, Any] | None) -> None:
    """Declare the metadata source explicitly.

    Feature collections resolve metadata only through the feature template registry.
    """
    monkeypatch.setattr(feature_collection.feature_templates, "get_feature_template", lambda _: template)


# --- the collection document ---------------------------------------------------------------


def test_a_published_feature_collection_appears_in_the_stac_catalogue(
    client: TestClient, districts: ArtifactRecord
) -> None:
    catalog = client.get("/stac/catalog.json").json()
    [subcatalog] = [link for link in catalog["links"] if link["rel"] == "child"]
    assert subcatalog["href"] == "./vectors/catalog.json"

    children = [link for link in client.get("/stac/vectors/catalog.json").json()["links"] if link["rel"] == "child"]
    assert [link["title"] for link in children] == ["District boundaries"]
    assert children[0]["href"] == "./districts/collection.json"


def test_the_collection_declares_the_table_extension_from_the_stored_data(
    client: TestClient, provided_districts: ArtifactRecord, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc = client.get("/stac/vectors/districts/collection.json").json()

    assert TABLE_EXTENSION in doc["stac_extensions"]
    assert doc["table:row_count"] == 2
    assert doc["table:primary_geometry"] == "geometry"
    # Read from the stored file's schema, so the provider's own columns appear with their types.
    by_name = {column["name"]: column["type"] for column in doc["table:columns"]}
    assert by_name["orgUnitCode"] == "string"
    # The identifier property, which a table's feature column joins to, whatever it is called.
    assert doc["table:primary_key"] == ["orgUnitCode"]
    assert by_name["level"] == "int64"
    # Described by the provider that wrote the file; a column it does not describe gets no description.
    descriptions = {column["name"]: column.get("description") for column in doc["table:columns"]}
    assert descriptions["level"] == "Level in the health hierarchy."
    assert descriptions["orgUnitCode"] is None
    assert "geometry" in by_name
    # A describer that fails costs the columns their descriptions, never the document.
    _declare_template(monkeypatch, {"id": "districts", "provider": "boundaries", "params": {}})
    failed = client.get("/stac/vectors/districts/collection.json")
    assert failed.status_code == 200
    assert not [column for column in failed.json()["table:columns"] if "description" in column]


def test_the_covering_bbox_column_is_not_advertised_as_data(client: TestClient, districts: ArtifactRecord) -> None:
    """Bookkeeping this service writes to make windowed reads cheap, not a provider's column."""
    doc = client.get("/stac/vectors/districts/collection.json").json()

    assert "bbox" not in {column["name"] for column in doc["table:columns"]}


def test_a_mixed_geometry_collection_is_described_without_flattening_it(
    client: TestClient, districts: ArtifactRecord
) -> None:
    """`primary_geometry` names a column; one column may hold points and polygons together."""
    doc = client.get("/stac/vectors/districts/collection.json").json()

    assert doc["table:primary_geometry"] == "geometry"
    assert doc["table:row_count"] == 2


def test_no_datacube_or_zarr_fields_are_emitted_for_a_feature_collection(
    client: TestClient, districts: ArtifactRecord
) -> None:
    doc = client.get("/stac/vectors/districts/collection.json").json()

    assert DATACUBE_EXTENSION not in doc["stac_extensions"]
    assert ZARR_EXTENSION not in doc["stac_extensions"]
    for field in DATACUBE_FIELDS:
        assert field not in doc
    assert set(doc["assets"]) <= {"data", "thumbnail", "tiles", "style"}
    assert "zarr" not in doc["assets"] and "icechunk" not in doc["assets"]
    # Every asset says what it is for, as Portolan asks (PORTO-CORE-088).
    assert all(asset.get("title") and asset.get("description") for asset in doc["assets"].values()), doc["assets"]
    assert "renders" not in doc


def test_the_feature_collection_reports_its_own_extent_and_crs(client: TestClient, districts: ArtifactRecord) -> None:
    doc = client.get("/stac/vectors/districts/collection.json").json()

    assert doc["extent"]["spatial"]["bbox"] == [[-13.5, 6.9, -10.5, 9.5]]
    assert doc["proj:code"] == "EPSG:4326"


def test_a_projected_collection_reports_the_crs_it_is_stored_in(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The extent stays WGS 84 as STAC requires; `proj:code` says where the geometry really is."""
    from open_geo_service.features import services as feature_services

    feature_services.refresh_feature_collection(
        template={"id": "districts", "name": "District boundaries", "id_property": "orgUnitCode"},
        features=_collection_payload(),
        store_crs="EPSG:3857",
    )
    monkeypatch.setattr(ingestion_services, "_artifact_storage_exists", lambda _: True)

    doc = client.get("/stac/vectors/districts/collection.json").json()

    assert doc["proj:code"] == "EPSG:3857"
    assert doc["extent"]["spatial"]["bbox"][0][0] == pytest.approx(-13.5)


def test_a_static_collection_declares_no_temporal_extent(client: TestClient, districts: ArtifactRecord) -> None:
    """A release version is a release identifier, not an instant, so none is invented from it."""
    stored = ingestion_services._load_records()[0]
    stored.version = ArtifactVersion(value="2026-08-19.0", authority="overture")
    store_records([stored])

    doc = client.get("/stac/vectors/districts/collection.json").json()

    assert doc["extent"]["temporal"]["interval"] == [[None, None]]


def test_the_collection_carries_the_standard_link_set(client: TestClient, districts: ArtifactRecord) -> None:
    doc = client.get("/stac/vectors/districts/collection.json").json()

    by_rel = {link["rel"]: link["href"] for link in doc["links"]}
    # Relative, so the folder is a catalog wherever it is hosted; no `self`, and no link to an
    # API route, which a static host would not serve.
    assert by_rel["root"] == "../../catalog.json"
    assert by_rel["parent"] == "../catalog.json"
    assert "self" not in by_rel and "alternate" not in by_rel


def test_the_generated_collection_validates_as_stac(client: TestClient, districts: ArtifactRecord) -> None:
    """Parsed and checked by pystac, so the document is a Collection rather than a lookalike."""
    doc = client.get("/stac/vectors/districts/collection.json").json()

    collection = pystac.Collection.from_dict(doc, migrate=False, preserve_dict=True)

    assert collection.id == "vectors/districts", "a nested collection's id is its path from the catalog root"
    assert collection.stac_extensions is not None
    assert TABLE_EXTENSION in collection.stac_extensions
    from pystac.extensions.table import TableExtension

    table = TableExtension.ext(collection)
    assert table.row_count == 2
    assert table.primary_geometry == "geometry"


def test_the_collection_renders_the_fields_stac_browser_navigates_by(
    client: TestClient, districts: ArtifactRecord
) -> None:
    """CLIM-853: STAC Browser needs a typed, titled, self-describing document to render a page.

    It reads `type`, `id`, `stac_version`, `title`, `description`, `license`, `extent` and the
    self/root links; a collection missing any of them renders as an error or an untitled stub.
    """
    doc = client.get("/stac/vectors/districts/collection.json").json()

    assert doc["type"] == "Collection"
    assert doc["stac_version"] == document_parts.STAC_VERSION
    for field in ("id", "title", "description", "license", "extent", "links", "assets"):
        assert doc.get(field), f"STAC Browser needs a non-empty {field}"
    # No `self`: STAC Browser takes the document's own URL instead.
    assert {link["rel"] for link in doc["links"]} >= {"root", "parent"}


# --- licence and attribution ----------------------------------------------------------------


def test_a_declared_licence_and_attribution_reach_the_collection(
    client: TestClient, districts: ArtifactRecord, monkeypatch: pytest.MonkeyPatch
) -> None:
    _declare_template(
        monkeypatch,
        {
            "license": "CC-BY-4.0",
            "attribution": "District boundaries courtesy of the Ministry of Health.",
            "description": "District boundaries from the national hierarchy.",
            "providers": [
                {"name": "Ministry of Health", "roles": ["producer", "licensor"], "url": "https://moh.example"}
            ],
        },
    )

    doc = client.get("/stac/vectors/districts/collection.json").json()

    assert doc["license"] == "CC-BY-4.0"
    assert doc["sci:citation"] == "District boundaries courtesy of the Ministry of Health."
    assert document_parts.SCIENTIFIC_EXTENSION in doc["stac_extensions"]
    assert doc["description"] == "District boundaries from the national hierarchy."
    assert doc["providers"] == [
        {"name": "Ministry of Health", "url": "https://moh.example", "roles": ["producer", "licensor"]},
        _instance(districts),
    ]


def test_a_licence_with_only_a_url_travels_as_a_link(
    client: TestClient, districts: ArtifactRecord, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`license` can only say `other`, so without the link a client learns nothing about the terms."""
    _declare_template(
        monkeypatch, {"license": {"name": "Copernicus Licence", "url": "https://apps.ecmwf.int/licences/copernicus"}}
    )

    doc = client.get("/stac/vectors/districts/collection.json").json()

    assert doc["license"] == "other"
    licence_links = [link for link in doc["links"] if link["rel"] == "license"]
    assert licence_links == [
        {
            "rel": "license",
            "href": "https://apps.ecmwf.int/licences/copernicus",
            "type": "text/html",
            "title": "Copernicus Licence",
        }
    ]


def test_an_undeclared_licence_is_not_invented(
    client: TestClient, districts: ArtifactRecord, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`other` rather than something that reads as permissive, and no producer out of nowhere."""
    _declare_template(monkeypatch, None)

    doc = client.get("/stac/vectors/districts/collection.json").json()

    assert doc["license"] == "other"
    assert doc["providers"] == [_instance(districts)]
    assert not [link for link in doc["links"] if link["rel"] == "license"]


def _instance(artifact: ArtifactRecord) -> dict[str, object]:
    """This instance as the processor, since it clipped the source to its extent, and the host."""
    stamped = artifact.created_at.isoformat().replace("+00:00", "Z")
    return {
        "name": "Open Geo Service",
        "roles": ["processor", "host"],
        "url": "http://testserver/",
        "processing:datetime": stamped,
    }


def test_this_instance_is_the_one_host_listed_last(
    client: TestClient, districts: ArtifactRecord, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A template's own `host` role is dropped: only this instance hosts the copy it serves."""
    _declare_template(monkeypatch, {"providers": [{"name": "Upstream", "roles": ["producer", "host"]}]})

    doc = client.get("/stac/vectors/districts/collection.json").json()

    assert doc["providers"] == [{"name": "Upstream", "roles": ["producer"]}, _instance(districts)]


def test_a_mirrored_collection_links_its_source_and_when_it_was_refreshed(
    client: TestClient, districts: ArtifactRecord, monkeypatch: pytest.MonkeyPatch
) -> None:
    _declare_template(
        monkeypatch,
        {
            "providers": [{"name": "Upstream"}],
            "source_url": "https://source.example/divisions",
            "source_stac": "https://stac.source.example/catalog.json",
        },
    )

    doc = client.get("/stac/vectors/districts/collection.json").json()

    links = {link["rel"]: link for link in doc["links"]}
    assert links["via"]["href"] == "https://source.example/divisions" and links["via"]["type"] == "text/html"
    assert links["via"]["title"] == "Upstream", "a vector template names no `source`, so its first provider does"
    assert links["canonical"]["href"] == "https://stac.source.example/catalog.json"
    assert links["canonical"]["type"] == "application/json"
    assert doc["updated"] == districts.created_at.isoformat().replace("+00:00", "Z")


@pytest.mark.parametrize(("version", "expected"), [("2026-09-23.0", True), (None, False)])
def test_canonical_names_the_upstream_collection_for_the_release_read(
    client: TestClient,
    districts: ArtifactRecord,
    monkeypatch: pytest.MonkeyPatch,
    version: str | None,
    expected: bool,
) -> None:
    """`canonical` is the same collection upstream, so it needs the release, or it is left out."""
    if version is not None:
        stored = ingestion_services._load_records()[0]
        stored.version = ArtifactVersion(value=version, authority="overture")
        store_records([stored])
    _declare_template(monkeypatch, {"source_stac": "https://stac.source.example/{version}/area/collection.json"})

    doc = client.get("/stac/vectors/districts/collection.json").json()
    links = [link for link in doc["links"] if link["rel"] == "canonical"]
    assert doc.get("version") == version
    assert (document_parts.VERSION_EXTENSION in doc["stac_extensions"]) == expected

    if expected:
        assert [link["href"] for link in links] == ["https://stac.source.example/2026-09-23.0/area/collection.json"]
    else:
        assert links == []


def test_a_collection_without_a_declared_source_has_no_source_links(
    client: TestClient, districts: ArtifactRecord, monkeypatch: pytest.MonkeyPatch
) -> None:
    _declare_template(monkeypatch, None)

    rels = {link["rel"] for link in client.get("/stac/vectors/districts/collection.json").json()["links"]}

    assert not rels & {"via", "canonical"}


def test_the_catalog_and_a_feature_collection_link_a_readme_and_agents_guide(
    client: TestClient, districts: ArtifactRecord, monkeypatch: pytest.MonkeyPatch
) -> None:
    _declare_template(
        monkeypatch,
        {
            "license": "CC-BY-4.0",
            "description": "District boundaries from the national hierarchy.",
            "providers": [{"name": "Ministry of Health", "roles": ["producer"]}],
            "source_url": "https://moh.example/hierarchy",
        },
    )

    for document_url in ("/stac/catalog.json", "/stac/vectors/catalog.json", "/stac/vectors/districts/collection.json"):
        links = {link["rel"]: link for link in client.get(document_url).json()["links"]}
        for rel in ("describedby", "agents"):
            assert links[rel]["type"] == "text/markdown"
            # Relative, as Portolan requires, so a client resolves them against the document.
            assert links[rel]["href"].startswith("./")
            response = client.get(urljoin(document_url, links[rel]["href"]))
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/markdown")

    readme = client.get("/stac/vectors/districts/README.md").text
    # Portolan's minimum: title, description, licence and provenance.
    assert readme.startswith("# District boundaries\n")
    assert "District boundaries from the national hierarchy." in readme
    assert "## Licence" in readme and "CC-BY-4.0" in readme
    assert "- Ministry of Health (producer)" in readme and "https://moh.example/hierarchy" in readme
    agents = client.get("/stac/vectors/districts/AGENTS.md").text
    # The file beside it, which a copy of the folder still has.
    assert f"./{Path(str(districts.path)).name}" in agents and "`orgUnitCode`" in agents
    # The query runs as written, within bounds that hold the whole extent, its edges included.
    extent = districts.coverage.spatial
    bounds = r"WHERE bbox.xmin <= (\S+) AND bbox.xmax >= (\S+) AND bbox.ymin <= (\S+) AND bbox.ymax >= (\S+);"
    where = re.search(bounds, agents)
    assert where is not None, agents
    east, west, north, south = (float(bound) for bound in where.groups())
    assert west <= extent.xmin and south <= extent.ymin and east >= extent.xmax and north >= extent.ymax
    catalog = client.get("/stac/README.md").text
    assert "## [Vector datasets](./vectors/catalog.json)" in catalog
    assert "- [District boundaries](./vectors/districts/collection.json)" in catalog
    assert "- [District boundaries](./districts/collection.json)" in (client.get("/stac/vectors/README.md").text)
    assert "Each `child` link is one collection." in client.get("/stac/vectors/AGENTS.md").text
    # Headed by the instance's own name, not the product's.
    monkeypatch.setattr("open_geo_service.config.get_name", lambda: "Malawi Geo Service")
    assert client.get("/stac/README.md").text.startswith("# Malawi Geo Service\n")
    assert client.get("/stac/AGENTS.md").text.startswith("# Reading the Malawi Geo Service catalog\n")
    assert client.get("/stac/catalog.json").json()["title"] == "Malawi Geo Service"


def test_the_readme_lists_the_same_providers_as_the_stac_with_one_host(
    client: TestClient, districts: ArtifactRecord, monkeypatch: pytest.MonkeyPatch
) -> None:
    _declare_template(monkeypatch, {"providers": [{"name": "Upstream", "roles": ["producer", "host"]}]})

    readme = client.get("/stac/vectors/districts/README.md").text

    assert "- Upstream (producer)\n" in readme
    assert readme.count("host)") == 1
    assert "- [Open Geo Service](http://testserver/) (processor, host)" in readme


def test_the_agents_query_quotes_column_names_and_names_the_stored_crs(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A column name with a space stays one name, and a projected collection's bounds are projected."""
    from open_geo_service.features import services as feature_services

    payload = _collection_payload()
    for feature in payload["features"]:
        feature["properties"]['org "unit" code'] = feature["properties"].pop("orgUnitCode")
    feature_services.refresh_feature_collection(
        template={"id": "districts", "name": "District boundaries", "id_property": 'org "unit" code'},
        features=payload,
        store_crs="EPSG:3857",
    )
    monkeypatch.setattr(ingestion_services, "_artifact_storage_exists", lambda _: True)

    agents = client.get("/stac/vectors/districts/AGENTS.md").text

    assert 'SELECT "org ""unit"" code", ST_AsText("geometry") FROM' in agents
    assert "in EPSG:3857 coordinates" in agents and "longitude and latitude" not in agents


def test_a_feature_collections_documents_answer_head(client: TestClient, districts: ArtifactRecord) -> None:
    """A STAC link checker sends HEAD to each collection's documents."""
    for name in ("collection.json", "README.md", "AGENTS.md"):
        response = client.head(f"/stac/vectors/districts/{name}")
        assert response.status_code == 200, name
        assert int(response.headers["content-length"]) > 0
    # And to every link and asset on this host, the `alternate` link to /features among them.
    from urllib.parse import urljoin

    collection_url = "http://testserver/stac/vectors/districts/collection.json"
    doc = client.get(collection_url).json()
    for href in [link["href"] for link in doc["links"]] + [asset["href"] for asset in doc["assets"].values()]:
        absolute = urljoin(collection_url, href)
        if absolute.startswith("http://testserver/"):
            assert client.head(absolute).status_code == 200, absolute


def test_an_unknown_collection_has_no_readme(client: TestClient) -> None:
    for name in ("README.md", "AGENTS.md"):
        response = client.get(f"/stac/vectors/nothing_here/{name}")
        assert response.status_code == 404
        assert response.json()["detail"] == f"No file 'vectors/nothing_here/{name}' in the catalog"


def test_a_feature_collections_data_carries_the_checksum_recorded_when_it_was_written(
    client: TestClient, districts: ArtifactRecord, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Building the collection never reads the GeoParquet file to hash it, however large it is."""
    import hashlib
    from urllib.parse import urljoin

    read: list[Path] = []
    original = file_fields.storage.read

    def reading(path: Path) -> bytes:
        read.append(Path(path))
        return original(path)

    monkeypatch.setattr(file_fields.storage, "read", reading)
    url = "http://testserver/stac/vectors/districts/collection.json"

    doc = client.get(url).json()
    data = doc["assets"]["data"]
    served = client.get(urljoin(url, data["href"])).content
    assert data["file:size"] == len(served)
    assert data["file:checksum"] == "1220" + hashlib.sha256(served).hexdigest()
    assert not [path for path in read if path.suffix in (".parquet", ".pmtiles")]
    assert "https://stac-extensions.github.io/file/v2.1.0/schema.json" in doc["stac_extensions"]
    assert "https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json" in doc["stac_extensions"]


def test_a_collection_with_no_file_left_does_not_declare_the_file_extension(
    client: TestClient, districts: ArtifactRecord
) -> None:
    """The extension is declared for the `file:*` fields an asset carries, as on a raster collection."""
    from open_geo_service.features import tiles
    from open_geo_service.storage import layout

    data = Path(str(districts.path))
    tiles.archive_path(data).unlink(missing_ok=True)
    layout.thumbnail(layout.Kind.VECTOR, "districts").unlink(missing_ok=True)
    data.unlink()

    # Built directly: the written catalog leaves out a collection it cannot describe in full.
    written = stac_links.WrittenCatalog(base=None, bucket_is_public=False, styled=())
    where = written.at(stac_links.collection(layout.Kind.VECTOR, "districts"))
    doc: dict[str, Any] = stac_services.build_collection_for_artifact("districts", districts, where)

    assert "file:size" not in doc["assets"]["data"]
    assert "https://stac-extensions.github.io/file/v2.1.0/schema.json" not in doc["stac_extensions"]


def test_a_replaced_file_gets_its_new_size_and_checksum(tmp_path: Path) -> None:
    """A thumbnail refresh replaces the file at the same path; the cached checksum is not reused."""
    import hashlib
    import os

    from open_geo_service.stac.file_fields import file_fields

    path = tmp_path / "thumbnail.png"
    path.write_bytes(b"old")
    file_fields(path)
    pending = tmp_path / "pending.png"
    pending.write_bytes(b"newer")
    os.replace(pending, path)

    assert file_fields(path) == {"file:size": 5, "file:checksum": "1220" + hashlib.sha256(b"newer").hexdigest()}


def test_the_catalog_guide_opens_a_raster_with_its_assets_open_kwargs(client: TestClient) -> None:
    """A multiscale store's root has no data variables; the asset's kwargs name the level to open."""
    agents = client.get("/stac/AGENTS.md").text

    assert '.readonly_session("main").store, **asset["xarray:open_kwargs"])' in agents


# --- the GeoParquet asset --------------------------------------------------------------------


def test_the_data_asset_advertises_the_settled_media_type(client: TestClient, districts: ArtifactRecord) -> None:
    doc = client.get("/stac/vectors/districts/collection.json").json()

    assert doc["assets"]["data"]["type"] == PARQUET_MEDIA_TYPE == "application/vnd.apache.parquet"
    assert doc["assets"]["data"]["roles"] == ["data"]


def test_the_advertised_asset_url_serves_the_stored_file(client: TestClient, districts: ArtifactRecord) -> None:
    """The href a STAC client follows has to return the bytes the collection describes."""
    doc = client.get("/stac/vectors/districts/collection.json").json()
    href = doc["assets"]["data"]["href"]

    # Beside the document, so `/stac` serves it as a static host of the folder would.
    response = client.get(urljoin("/stac/vectors/districts/collection.json", href))

    assert response.status_code == 200
    assert response.headers["content-type"] == PARQUET_MEDIA_TYPE
    assert response.content[:4] == b"PAR1"
    assert response.content == Path(str(districts.path)).read_bytes()


RANGE_EXPOSED = {"content-type", "content-length", "content-range", "accept-ranges", "etag"}


def test_the_asset_route_answers_head_with_the_files_size(client: TestClient, districts: ArtifactRecord) -> None:
    """A client sizes the file with HEAD before reading ranges of it."""
    response = client.head("/features/districts/data.parquet")

    assert response.status_code == 200
    assert int(response.headers["content-length"]) == Path(str(districts.path)).stat().st_size
    assert response.headers["accept-ranges"] == "bytes"
    assert response.content == b""


def test_a_cross_origin_range_read_can_see_the_range_headers(client: TestClient, districts: ArtifactRecord) -> None:
    """Without the exposed headers a browser script on another origin cannot place the bytes."""
    response = client.get(
        "/features/districts/data.parquet", headers={"Origin": "https://viewer.example", "Range": "bytes=0-3"}
    )

    assert response.status_code == 206
    assert response.content == b"PAR1"
    assert response.headers["access-control-allow-origin"] == "*"
    exposed = {name.strip().lower() for name in response.headers["access-control-expose-headers"].split(",")}
    assert exposed >= RANGE_EXPOSED


def test_a_preflight_allows_range_and_conditional_request_headers(client: TestClient) -> None:
    requested = "range, if-match, if-modified-since, if-none-match, if-unmodified-since"

    response = client.options(
        "/features/districts/data.parquet",
        headers={
            "Origin": "https://viewer.example",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": requested,
        },
    )

    assert response.status_code == 200
    allowed = {name.strip().lower() for name in response.headers["access-control-allow-headers"].split(",")}
    assert allowed >= {name.strip() for name in requested.split(",")}
    assert {"GET", "HEAD"} <= {m.strip() for m in response.headers["access-control-allow-methods"].split(",")}


def test_the_asset_route_resolves_through_the_record_not_the_directory(
    client: TestClient, districts: ArtifactRecord, isolated_store: Path
) -> None:
    """A file nothing registered is not a collection, so it cannot be fetched through this route."""
    from open_geo_service.features import store

    written, _count, _geometry, _checksum = store.write_feature_collection(
        dataset_id="unregistered", features=_collection_payload(), id_property="orgUnitCode"
    )

    assert written.is_file()
    assert written.parent == isolated_store / "unregistered"
    assert client.get("/features/unregistered/data.parquet").status_code == 404


def test_the_asset_route_refuses_an_unpublished_collection(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """STAC advertises only published collections, so this must not hand out what it withholds."""
    from open_geo_service.features import services as feature_services

    feature_services.refresh_feature_collection(
        template={"id": "districts", "name": "District boundaries", "id_property": "orgUnitCode"},
        features=_collection_payload(),
        publish=False,
    )
    monkeypatch.setattr(ingestion_services, "_artifact_storage_exists", lambda _: True)

    assert client.get("/features/districts/data.parquet").status_code == 404


# --- the openEO separation --------------------------------------------------------------------


def test_a_feature_collection_is_an_openeo_collection_with_a_geometry_dimension(
    client: TestClient, districts: ArtifactRecord
) -> None:
    """`load_collection` loads it as a vector cube (CLIM-1326), so openEO lists it too."""
    listed = client.get("/collections").json()["collections"]
    collection = client.get("/collections/districts").json()

    assert [item["id"] for item in listed] == ["districts"]
    assert collection["cube:dimensions"]["geometry"]["type"] == "geometry"
    assert collection["cube:dimensions"]["geometry"]["geometry_types"] == ["Point", "Polygon"]


def test_the_raster_gate_is_unchanged_by_the_wider_stac_gate(
    monkeypatch: pytest.MonkeyPatch, districts: ArtifactRecord
) -> None:
    raster = _raster()
    stored = ingestion_services._load_records()
    stub_records(monkeypatch, [*stored, raster])

    assert sorted(ingestion_services.stac_eligible_artifacts_by_dataset()) == [
        "chirps3_precipitation_daily",
        "districts",
    ]
    assert list(ingestion_services.latest_published_raster_artifacts_by_dataset()) == ["chirps3_precipitation_daily"]


# --- the raster catalogue is untouched ----------------------------------------------------------


def test_a_raster_collection_still_builds_with_its_datacube_fields(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # In the data folder, so the written catalog holds its asset.
    raster = _raster().model_copy(update={"path": str(layout.raster_store("chirps3_precipitation_daily"))})
    stub_records(monkeypatch, [raster])
    monkeypatch.setattr(ingestion_services, "_artifact_storage_exists", lambda _: True)
    monkeypatch.setattr(
        raster_collection,
        "_build_collection_with_xstac",
        lambda **_: {
            "type": "Collection",
            "id": "chirps3_precipitation_daily",
            "extent": {"spatial": {"bbox": [[0, 0, 0, 0]]}, "temporal": {"interval": [[None, None]]}},
            "cube:dimensions": {"time": {"type": "temporal", "extent": ["2026-01-01", "2026-01-10"]}},
            "cube:variables": {"precip": {"type": "data", "dimensions": ["time", "y", "x"]}},
            "assets": {"icechunk": {}},
        },
    )
    _declare_template(monkeypatch, {"period_type": "daily"})

    doc = client.get("/stac/rasters/chirps3_precipitation_daily/collection.json").json()

    assert DATACUBE_EXTENSION in doc["stac_extensions"]
    assert ZARR_EXTENSION in doc["stac_extensions"]
    assert TABLE_EXTENSION not in doc["stac_extensions"]
    assert "cube:dimensions" in doc
    assert "icechunk" in doc["assets"]


# --- the parquet media type, settled once -------------------------------------------------------


def test_the_openeo_job_result_path_emits_the_settled_parquet_media_type(tmp_path: Path) -> None:
    """The other place OGS names Parquet. It used to say `application/vnd.apache.parquet`.

    Two spellings for one format meant a client reading a STAC asset and a client reading a job
    result saw different types for the same bytes, so both now read the shared constant.
    """
    from open_geo_service.openeo.jobs import _VECTOR_FORMATS, _result_assets
    from open_geo_service.openeo.schemas import OpenEOJobRecord, OpenEOJobStatus
    from open_geo_service.shared.time import utc_now

    output = tmp_path / "result.parquet"
    output.write_bytes(b"PAR1")
    record = OpenEOJobRecord(
        id="job-1", status=OpenEOJobStatus.FINISHED, created=utc_now(), usage={"output_path": str(output)}
    )

    assert _result_assets(record)["result"]["type"] == PARQUET_MEDIA_TYPE
    assert _VECTOR_FORMATS["PARQUET"][1] == PARQUET_MEDIA_TYPE


def test_no_module_still_advertises_the_old_parquet_spelling() -> None:
    """One constant, so the catalogue and the job-result path cannot drift apart again."""
    import open_geo_service.openeo.jobs as jobs
    import open_geo_service.openeo.routes as openeo_routes

    for module in (jobs, openeo_routes):
        source = Path(module.__file__ or "").read_text(encoding="utf-8")
        assert "vnd.apache.parquet" not in source, f"{module.__name__} still names the old media type"


# --- ids that would produce links that lie --------------------------------------------------


@pytest.mark.parametrize(
    "rejected",
    [
        "districts?west",
        "districts#west",
        "districts west",
        "a%2e",
        "../escape",
        "a/b",
        ".hidden",
        "",
        "  x",
        "districts\n",
        "a.b",
        "Districts",
        "1districts",
    ],
    ids=[
        "query",
        "fragment",
        "space",
        "percent",
        "traversal",
        "slash",
        "dot",
        "empty",
        "padded",
        "newline",
        "inner-dot",
        "uppercase",
        "leading-digit",
    ],
)
def test_a_collection_id_that_could_not_be_a_url_segment_is_refused(rejected: str) -> None:
    """An id that needs escaping to be usable is an id nobody should be able to create.

    `districts?west` is the one that motivated this: as a path it silently becomes
    `/features/districts` plus a query string, so the link resolves somewhere else and nothing
    reports an error.
    """
    from open_geo_service.features import store

    with pytest.raises(ValueError, match="invalid feature collection id"):
        store.validate_collection_id(rejected)


@pytest.mark.parametrize("accepted", ["districts", "worldpop_population_global2_100m", "a-b_1"])
def test_an_ordinary_collection_id_is_still_accepted(accepted: str) -> None:
    """The allowlist has to admit the ids real templates use, or it is the wrong allowlist."""
    from open_geo_service.features import store

    assert store.validate_collection_id(accepted) == accepted
    assert store.new_collection_file(accepted).name.startswith(f"{accepted}.")
    assert store.new_collection_file(accepted).name.endswith(".parquet")


def test_every_generated_link_escapes_the_id_as_one_segment() -> None:
    """Second line of defence, for a record written before the ids were constrained.

    Escaping is checked at the URL builder rather than through the store, precisely because the
    store can no longer produce such an id.
    """
    from urllib.parse import urlsplit

    from open_geo_service.shared.urls import path_segment

    assert path_segment("districts?west") == "districts%3Fwest"
    assert path_segment("districts#west") == "districts%23west"
    assert path_segment("a/b") == "a%2Fb"

    url = f"http://testserver/features/{path_segment('districts?west')}/data.parquet"
    parts = urlsplit(url)

    assert parts.query == ""
    assert parts.fragment == ""
    assert parts.path == "/features/districts%3Fwest/data.parquet"


# --- dataset links follow the artifact the routes resolve -------------------------------------


def test_dataset_links_track_stac_when_a_newer_artifact_is_unpublished(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """STAC resolves the latest *published* artifact; the links must resolve the same one.

    An ingest with `publish: false` over an already-published dataset leaves the catalogue
    serving the earlier record. Keying the links on the newest artifact instead made `/datasets`
    withhold links to a collection STAC was still advertising.
    """
    older = _raster()
    newer = older.model_copy(
        update={
            "artifact_id": "a2",
            "created_at": older.created_at + timedelta(days=1),
            "request_scope": ArtifactRequestScope(start="2026-02-01", end="2026-02-10"),
            "publication": ArtifactPublication(status=PublicationStatus.UNPUBLISHED),
        }
    )
    monkeypatch.setattr(ingestion_services, "_artifact_storage_exists", lambda _: True)
    store_records([older, newer])

    assert list(ingestion_services.stac_eligible_artifacts_by_dataset()) == ["chirps3_precipitation_daily"]
    links = {link["rel"] for link in client.get("/datasets/chirps3_precipitation_daily").json()["links"]}
    assert "stac" in links


def test_dataset_links_stay_absent_when_nothing_is_published(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other direction: no published artifact means no catalogue links, and no STAC entry."""
    unpublished = _raster().model_copy(
        update={"publication": ArtifactPublication(status=PublicationStatus.UNPUBLISHED)}
    )
    monkeypatch.setattr(ingestion_services, "_artifact_storage_exists", lambda _: True)
    store_records([unpublished])

    assert ingestion_services.stac_eligible_artifacts_by_dataset() == {}
    links = {link["rel"] for link in client.get("/datasets/chirps3_precipitation_daily").json()["links"]}
    assert links == {"self"}


def test_feature_dataset_links_track_stac_when_a_newer_artifact_is_unpublished(
    client: TestClient, districts: ArtifactRecord, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same rule for a feature collection, whose `features` link is gated identically."""
    newer = districts.model_copy(
        update={
            "artifact_id": "f2",
            "created_at": districts.created_at + timedelta(days=1),
            "publication": ArtifactPublication(status=PublicationStatus.UNPUBLISHED),
        }
    )
    stub_records(monkeypatch, [districts, newer])

    assert list(ingestion_services.stac_eligible_artifacts_by_dataset()) == ["districts"]
    links = {link["rel"] for link in client.get("/datasets/districts").json()["links"]}
    assert {"stac", "features"} <= links


# --- the advertised asset stays reachable -------------------------------------------------------


def test_the_asset_route_serves_the_artifact_stac_advertises(
    client: TestClient, districts: ArtifactRecord, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The catalogue advertises the newest *published* collection; the asset must resolve the same one.

    Taking the newest record first and then testing publication 404s the very asset the
    collection document points at.
    """
    newer_unpublished = districts.model_copy(
        update={
            "artifact_id": "f2",
            "created_at": districts.created_at + timedelta(days=1),
            "publication": ArtifactPublication(status=PublicationStatus.UNPUBLISHED),
        }
    )
    stub_records(monkeypatch, [districts, newer_unpublished])

    doc = client.get("/stac/vectors/districts/collection.json").json()
    response = client.get(urljoin("/stac/vectors/districts/collection.json", doc["assets"]["data"]["href"]))

    assert response.status_code == 200
    assert response.content == Path(str(districts.path)).read_bytes()


# --- an id that cannot route is refused where it enters ------------------------------------------


@pytest.mark.parametrize("rejected", ["a/b", "a?b", "a b", "a\nb", "", ".hidden"])
def test_a_dataset_template_id_that_cannot_be_a_url_segment_is_refused(rejected: str) -> None:
    """A raster template id becomes a catalogue path segment too, so it is held to the same shape.

    `a/b` is the case escaping cannot rescue: ASGI decodes the path before routing, so `%2F`
    splits into two segments and no single-segment route matches.
    """
    from open_geo_service.data_registry.services.datasets import _validate_dataset_template

    template = {"id": rejected, "sync": {"kind": "static"}}

    with pytest.raises(ValueError):
        _validate_dataset_template(template, source="test.yaml")


def test_every_built_in_template_id_is_already_routable() -> None:
    """The allowlist has to admit the templates that ship, or it is the wrong allowlist."""
    from open_geo_service.data_registry.services.datasets import list_datasets
    from open_geo_service.shared.urls import is_segment_safe_id

    templates = list_datasets()

    assert templates
    assert [t["id"] for t in templates if not is_segment_safe_id(str(t["id"]))] == []


def test_a_percent_encoded_slash_does_not_route_back(client: TestClient, districts: ArtifactRecord) -> None:
    """Why the id is constrained rather than merely escaped: `%2F` decodes before routing."""
    from open_geo_service.shared.urls import path_segment

    assert path_segment("a/b") == "a%2Fb"
    assert client.get("/features/a%2Fb").status_code == 404


def test_a_trailing_newline_is_not_a_safe_segment() -> None:
    """`$` also matches before a trailing newline, so this needs `fullmatch` rather than `match`."""
    from open_geo_service.shared.urls import is_segment_safe_id

    assert not is_segment_safe_id("districts\n")
    assert is_segment_safe_id("districts")


# --- the CRS contract holds on every path ---------------------------------------------------------


def test_an_unknown_crs_is_refused_even_when_no_transform_is_needed() -> None:
    """The identity shortcut must not skip the validation this helper promises."""
    from open_geo_service.shared.crs import transform_bbox

    with pytest.raises(ValueError, match="is not a CRS this service can resolve"):
        transform_bbox((0.0, 0.0, 1.0, 1.0), source="EPSG:999999", target="EPSG:999999")


def test_a_non_finite_bbox_is_refused_even_when_no_transform_is_needed() -> None:
    """A window of infinities silently matches everything, so it is refused before it is used."""
    from open_geo_service.shared.crs import transform_bbox

    with pytest.raises(ValueError, match="not a finite box"):
        transform_bbox((0.0, 0.0, float("inf"), 1.0), source="EPSG:4326", target="EPSG:4326")


def test_a_same_crs_bbox_still_passes_through_unchanged() -> None:
    """The shortcut still exists; it just no longer skips the checks."""
    from open_geo_service.shared.crs import transform_bbox

    assert transform_bbox((-13.5, 6.9, -10.1, 10.0), source="epsg:4326", target="EPSG:4326") == (
        -13.5,
        6.9,
        -10.1,
        10.0,
    )


# --- omitted CRS is a statement; an explicit null is not ------------------------------------------


def test_an_omitted_crs_reads_as_the_geoparquet_default(tmp_path: Path) -> None:
    from open_geo_service.shared import geoparquet

    written = _write_parquet(tmp_path / "omitted.parquet", crs="EPSG:4326", drop_crs_key=True)

    assert geoparquet.stored_crs(written) == "EPSG:4326"


def test_an_explicit_null_crs_reads_as_unknown_not_as_wgs84(tmp_path: Path) -> None:
    """A file of undefined coordinates must not register as degrees and then be windowed as degrees."""
    from open_geo_service.shared import geoparquet

    written = _write_parquet(tmp_path / "unknown.parquet", crs=None)

    assert geoparquet.stored_crs(written) is None


def _write_parquet(path: Path, *, crs: str | None, drop_crs_key: bool = False) -> Path:
    """Write a GeoParquet, optionally removing the `crs` key entirely rather than nulling it."""
    import json

    import geopandas as gpd
    import pyarrow.parquet as pq
    from shapely.geometry import Point

    frame = gpd.GeoDataFrame({"code": ["a"]}, geometry=[Point(0, 0)], crs=crs)
    frame.to_parquet(path, write_covering_bbox=True, schema_version="1.1.0")
    if not drop_crs_key:
        return path
    table = pq.read_table(path)
    metadata = dict(table.schema.metadata or {})
    geo = json.loads(metadata[b"geo"])
    geo["columns"][geo["primary_column"]].pop("crs", None)
    metadata[b"geo"] = json.dumps(geo).encode("utf-8")
    pq.write_table(table.replace_schema_metadata(metadata), path)
    return path
