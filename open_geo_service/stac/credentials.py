"""Where readers of a dataset that needs sign-in get a credential for the bucket, and its files there (CLIM-2167).

Readers of such a dataset read it from the bucket with a temporary credential GeoService issues
them (`storage/read_credentials.py`), where the backend has an issuer. Its collection links to the
credential and names each file's address in the bucket as the asset's alternate.
"""

from __future__ import annotations

from typing import Any

from open_geo_service import storage
from open_geo_service.shared.urls import path_segment
from open_geo_service.stac import links as stac_links
from open_geo_service.storage import layout

ALTERNATE_ASSETS_EXTENSION = "https://stac-extensions.github.io/alternate-assets/v1.2.0/schema.json"
STORAGE_EXTENSION = "https://stac-extensions.github.io/storage/v2.0.0/schema.json"
BUCKET_SCHEME = "bucket"
"""The `storage:schemes` key of the bucket the alternates are in."""


def with_credentials(document: dict[str, Any], dataset_id: str, where: stac_links.Links) -> dict[str, Any]:
    """*document*, which needs sign-in, with where its readers get a credential for the bucket and read its files there.

    A `credentials` link to the credential, a scheme for reading the bucket with it, which the
    document's own schemes give access to, each file's address in the bucket as its asset's
    alternate, and where the bucket is (Storage extension), for tools that read `s3://` addresses.
    Unchanged when the backend issues no credentials, the document needs no sign-in, or it cannot
    name the credential's route (a written catalog without `GEOSERVICE_BASE_URL`).
    """
    issuer = storage.read_credential_issuer()
    schemes = document.get("auth:schemes")
    credentials = where.instance(f"/datasets/{path_segment(dataset_id)}/credentials")
    if issuer is None or not isinstance(schemes, dict) or credentials is None:
        return document
    refs = list(schemes)
    scheme = {
        "type": issuer.scheme,
        "description": "Read the files from the bucket with the temporary credentials of the `credentials` link.",
        "auth:refs": refs,
    }

    def alternate(asset: dict[str, Any]) -> dict[str, Any]:
        href = asset.get("href")
        key = where.key_of(href) if isinstance(href, str) else None
        if key is None:
            return asset
        bucket = {
            "href": issuer.href(f"{layout.CATALOG}/{key}"),
            "auth:refs": [issuer.scheme],
            "storage:refs": [BUCKET_SCHEME],
        }
        return {**asset, "alternate": {**asset.get("alternate", {}), issuer.scheme: bucket}}

    link = {
        "rel": "credentials",
        "href": credentials,
        "type": "application/json",
        "title": "Temporary credentials to read this dataset from the bucket",
        "auth:refs": refs,
    }
    declared = {
        **document,
        "auth:schemes": {**schemes, issuer.scheme: scheme},
        "links": [*document.get("links", []), link],
    }
    if isinstance(document.get("assets"), dict):
        declared["assets"] = {name: alternate(asset) for name, asset in document["assets"].items()}
        declared["storage:schemes"] = {BUCKET_SCHEME: issuer.storage_scheme()}
        declared["stac_extensions"] = sorted(
            {*document.get("stac_extensions", []), ALTERNATE_ASSETS_EXTENSION, STORAGE_EXTENSION}
        )
    return declared
