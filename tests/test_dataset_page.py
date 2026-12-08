"""How `/datasets` and `/datasets/{id}` choose between the web app's page and JSON (CLIM-940).

The endpoints have always answered JSON, so they still do unless a client ranks `text/html`
higher — a browser. `?f=html` and `?f=json` say so outright.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from open_geo_service.data_registry.services import datasets as registry_datasets


def _record(dataset_id: str = "chirps_monthly", **fields: Any) -> Any:
    from open_geo_service.ingestions.schemas import DatasetDetailRecord

    values: dict[str, Any] = {
        "dataset_id": dataset_id,
        "source_dataset_id": dataset_id,
        "dataset_name": "Precipitation (CHIRPS, monthly)",
        "description": "First line\nwraps here.\n\nSecond paragraph.",
        "variable": "precip",
        "period_type": "monthly",
        "units": "mm/d",
        "source": "CHIRPS v3",
        "source_url": "https://example.org/chirps",
        "extent": {
            "spatial": {"xmin": 80.0, "ymin": 26.0, "xmax": 88.0, "ymax": 30.0},
            "temporal": {"start": "2020-01", "end": "2026-07"},
        },
        "last_updated": "2026-09-01T07:58:03Z",
        "links": [
            {"href": f"/datasets/{dataset_id}", "rel": "self", "title": "Dataset detail"},
            {"href": f"/stac/rasters/{dataset_id}/collection.json", "rel": "stac", "title": "STAC collection"},
        ],
        # Required since GeoParquet feature collections landed: a listing has to tell a
        # raster from a feature without a request per row.
        "itemType": "coverage",
        "publication": {"status": "published", "published_at": "2026-09-01T07:58:03Z"},
        "versions": [],
        **fields,
    }
    return DatasetDetailRecord.model_validate(values)


_NOT_FETCHED = "not fetched by a provider"
_OWNED_ELSEWHERE = "fetched by provider 'overture', so provider 'fake' may not overwrite it"
_NO_PROVIDER = "no provider on this instance fetches it"


@pytest.mark.parametrize(
    ("provider", "owner", "raster_collision", "blocked"),
    [
        ("fake", "fake", False, None),  # the provider that fetched it, and it is installed
        (None, None, False, _NO_PROVIDER),  # providerless template
        ("missing", "missing", False, _NO_PROVIDER),  # names a provider this instance lacks
        ("fake", "fake", True, _NO_PROVIDER),  # the id is a raster data source's
        ("fake", None, False, _NOT_FETCHED),  # stored without a provider: none may overwrite it
        ("fake", "overture", False, _OWNED_ELSEWHERE),  # template now names another provider
    ],
)
def test_a_feature_collection_reports_whether_a_refresh_would_run(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    provider: str | None,
    owner: str | None,
    raster_collision: bool,
    blocked: str | None,
) -> None:
    """`refresh_blocked` agrees with the refresh: an installed provider, and the one that wrote the
    stored collection, since a refresh may only overwrite what its own provider fetched."""
    from types import SimpleNamespace

    from open_geo_service.features import providers as feature_providers
    from open_geo_service.features import services as feature_services
    from open_geo_service.features import templates as feature_templates
    from open_geo_service.features.schemas import FeatureCollectionRecord

    template = {"id": "districts", "name": "Districts", "license": "ODbL-1.0"}
    if provider:
        template["provider"] = provider
    monkeypatch.setattr(feature_templates, "get_feature_template", lambda template_id: dict(template))
    monkeypatch.setattr(feature_providers, "load_feature_providers", lambda: {"fake": object()})
    monkeypatch.setattr(
        feature_services,
        "registered_collections",
        lambda: {"districts": SimpleNamespace(dataset_id="districts", features=SimpleNamespace(provider=owner))},
    )
    monkeypatch.setattr(
        registry_datasets, "get_dataset", lambda dataset_id: {"id": dataset_id} if raster_collision else None
    )
    monkeypatch.setattr(
        feature_services,
        "_build_record",
        lambda collection_id, record, template: FeatureCollectionRecord(
            id=collection_id,
            name="Districts",
            id_property="id",
            feature_count=1,
            primary_geometry="geometry",
            crs="EPSG:4326",
            extent=_record("districts").extent,
            last_updated=_record("districts").last_updated,
        ),
    )
    answered = client.get("/features/districts").json()["refresh_blocked"]
    assert answered is None if blocked is None else blocked in answered
