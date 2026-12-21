"""The STAC catalog, its sub-catalogs, and the collection of a published dataset, built from the records.

Each kind of dataset has its collection builder: `raster_collection.py`, `feature_collection.py`
and `table_collection.py`; this module picks one, gives the document its id, and declares
how to sign in where a link needs it.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Set
from typing import Any

from fastapi import HTTPException

from open_geo_service.auth.oidc import discovery_url
from open_geo_service.auth.tokens import access_settings, auth_required_for_read
from open_geo_service.ingestions import access
from open_geo_service.ingestions import services as ingestion_services
from open_geo_service.ingestions.schemas import ArtifactFormat, ArtifactRecord
from open_geo_service.shared.urls import path_segment
from open_geo_service.stac import credentials, document_parts, feature_collection, raster_collection, table_collection
from open_geo_service.stac import links as stac_links
from open_geo_service.storage import layout
from open_geo_service.storage.headers import MARKDOWN_MEDIA_TYPE

CATALOG_DESCRIPTION = (
    "Published datasets: rasters as GeoZarr stores, vector datasets as GeoParquet, and tables as Parquet"
)


CATALOG_PATH = "/stac/catalog.json"


def collection_id(kind: layout.Kind, dataset_id: str) -> str:
    """A collection's STAC id: its path from the catalog root, `{kind}/{id}`, as Portolan nests it."""
    return layout.dataset_key(kind, dataset_id)


def collection_path(kind: layout.Kind, dataset_id: str) -> str:
    """Where a collection's STAC document is served: `collection.json` in its own directory."""
    return f"/stac/{kind.value}/{path_segment(dataset_id)}/collection.json"


def subcatalog_path(kind: layout.Kind) -> str:
    """Where the sub-catalog of one kind of dataset is served."""
    return f"/stac/{kind.value}/catalog.json"


SUBCATALOGS: dict[layout.Kind, tuple[str, str]] = {
    layout.Kind.RASTER: ("Rasters", "Gridded datasets, each a GeoZarr store."),
    layout.Kind.VECTOR: ("Vector datasets", "Feature collections, each a GeoParquet file with PMTiles vector tiles."),
    layout.Kind.TABLE: ("Tables", "Values per feature and period, each a Parquet file."),
}
"""The title and description of each kind's sub-catalog."""


logger = logging.getLogger(__name__)


def build_catalog(where: stac_links.Links) -> dict[str, object]:
    """Build the STAC catalog document."""
    links = [
        *_self_link(where, stac_links.CATALOG),
        {"rel": "root", "href": where.document(stac_links.CATALOG), "type": "application/json"},
        # Relative, as Portolan requires of these two, so they resolve beside the document.
        {"rel": "describedby", "href": "./README.md", "type": MARKDOWN_MEDIA_TYPE},
        {"rel": "agents", "href": "./AGENTS.md", "type": MARKDOWN_MEDIA_TYPE},
    ]
    artifacts = _eligible_artifacts_by_dataset()
    # One sub-catalog per kind that has a published collection, as Portolan groups a catalog's
    # children (PORTO-CORE-078); an empty one would be a catalog with nothing in it.
    for kind in published_kinds(artifacts):
        links.append(
            {
                "rel": "child",
                "href": where.document(stac_links.subcatalog(kind)),
                "title": SUBCATALOGS[kind][0],
                "type": "application/json",
            }
        )
    catalog: dict[str, Any] = {
        "stac_version": document_parts.STAC_VERSION,
        "stac_extensions": [document_parts.PORTOLAN_SCHEMA],
        "type": "Catalog",
        "id": document_parts._get_catalog_id(),
        # The instance's own name, as in the web interface; "Open Geo Service" when unset.
        "title": document_parts._get_catalog_title(),
        "description": CATALOG_DESCRIPTION,
        **_updated(artifacts.values()),
        "links": links,
    }
    return _declare_authentication(catalog, where)


def _self_link(where: stac_links.Links, key: str) -> list[dict[str, str]]:
    """The document's `self` link, where it has one."""
    href = where.self_link(key)
    return [{"rel": "self", "href": href, "type": "application/json"}] if href is not None else []


def published_of_kind_or_404(kind: layout.Kind) -> dict[str, ArtifactRecord]:
    """The published datasets of one kind, by id, or 404 when there are none: it has no sub-catalog."""
    artifacts = {
        dataset_id: artifact
        for dataset_id, artifact in _eligible_artifacts_by_dataset().items()
        if layout.kind_of(artifact.format) is kind
    }
    if not artifacts:
        raise HTTPException(status_code=404, detail=f"No published collections in '{kind.value}'")
    return artifacts


def build_subcatalog(kind: layout.Kind, where: stac_links.Links) -> dict[str, object]:
    """Build the sub-catalog of one kind of dataset, or 404 when no collection of that kind is published."""
    artifacts = published_of_kind_or_404(kind)
    catalog_href = where.document(stac_links.CATALOG)
    links = [
        *_self_link(where, stac_links.subcatalog(kind)),
        {"rel": "root", "href": catalog_href, "type": "application/json"},
        {"rel": "parent", "href": catalog_href, "type": "application/json"},
        *document_parts._document_links(),
    ]
    restricted = access.restricted_datasets()
    restricted_children: set[str] = set()
    for dataset_id, artifact in artifacts.items():
        href = where.document(stac_links.collection(kind, dataset_id))
        if dataset_id in restricted:
            restricted_children.add(href)
        links.append(
            {
                "rel": "child",
                "href": href,
                "title": artifact.dataset_name,
                "type": "application/json",
            }
        )
    title, description = SUBCATALOGS[kind]
    catalog: dict[str, Any] = {
        "stac_version": document_parts.STAC_VERSION,
        "stac_extensions": [document_parts.PORTOLAN_SCHEMA],
        "type": "Catalog",
        # A nested catalog's id is its path from the root, as a nested collection's is.
        "id": kind.value,
        "title": title,
        "description": description,
        **_updated(artifacts.values()),
        "links": links,
    }
    return _declare_authentication(catalog, where, restricted_children=restricted_children)


def published_kinds(artifacts: dict[str, ArtifactRecord]) -> list[layout.Kind]:
    """The kinds with at least one of *artifacts*, in the order of `layout.Kind`."""
    present = {layout.kind_of(artifact.format) for artifact in artifacts.values()}
    return [kind for kind in layout.Kind if kind in present]


def _updated(artifacts: Iterable[ArtifactRecord]) -> dict[str, str]:
    """A catalog's `updated`: the latest of its collections'.

    A catalog whose collections are all mirrors is a mirror too, and Portolan requires it there
    (PORTO-CORE-057).
    """
    times = [artifact.created_at for artifact in artifacts]
    return {"updated": document_parts._stac_datetime(max(times))} if times else {}


def build_collection(kind: layout.Kind, dataset_id: str, where: stac_links.Links) -> dict[str, object]:
    """Build one STAC collection document, in the representation its format calls for.

    One catalogue, two representations. A raster is a datacube — `cube:dimensions`,
    `cube:variables`, an Icechunk asset, render hints — and a feature collection is a table:
    `table:row_count`, `table:primary_geometry`, `table:columns`, and a GeoParquet asset. They
    share the collection envelope, the links, the licence and the providers, and share nothing
    below that, which is why this dispatches to two builders rather than threading conditionals
    through one. A feature collection declares no datacube or Zarr extension at all.
    """
    artifact = published_artifact(kind, dataset_id)
    return build_collection_for_artifact(dataset_id, artifact, where)


def published_artifact(kind: layout.Kind, dataset_id: str) -> ArtifactRecord:
    """The published record of *dataset_id*, or 404 unless it is one of *kind*."""
    artifact = ingestion_services.stac_eligible_artifact(dataset_id)
    if artifact is None or layout.kind_of(artifact.format) is not kind:
        raise HTTPException(status_code=404, detail=f"STAC collection '{kind.value}/{dataset_id}' not found")
    return artifact


def build_collection_for_artifact(
    dataset_id: str, artifact: ArtifactRecord, where: stac_links.Links, *, bare_id: bool = False
) -> dict[str, object]:
    """Build the collection document from a record the caller already holds.

    For a caller that selected the record itself, as openEO does: looking it up again could
    return a newer record after a concurrent refresh, and the document would then mix the two.
    The id is the collection's path in the catalog, `{kind}/{id}`; *bare_id* gives the dataset id
    alone, for openEO, whose `/collections/{id}` has no room for the kind.
    """
    if artifact.format == ArtifactFormat.GEOPARQUET:
        collection = feature_collection._build_feature_collection(dataset_id, artifact, where)
    elif artifact.format == ArtifactFormat.PARQUET:
        collection = table_collection._build_table_collection(dataset_id, artifact, where)
    else:
        collection = raster_collection._build_raster_collection(dataset_id, artifact, where)
    collection["id"] = dataset_id if bare_id else collection_id(layout.kind_of(artifact.format), dataset_id)
    _drop_renders_of_missing_assets(collection)
    restricted = access.restricted_datasets()
    declared = _declare_authentication(
        collection,
        where,
        restricted=dataset_id in restricted,
        restricted_children=_restricted_collections(restricted.keys(), where),
    )
    # A public collection that only links to a restricted one declares sign-in for those links alone.
    if dataset_id not in restricted and not auth_required_for_read():
        return declared
    return credentials.with_credentials(declared, dataset_id, where)


def _restricted_collections(restricted: Set[str], where: stac_links.Links) -> set[str]:
    """The hrefs of the published restricted collections, so a link to one is marked as needing sign-in."""
    published = ingestion_services.stac_eligible_artifacts_by_dataset()
    return {
        where.document(stac_links.collection(layout.kind_of(artifact.format), dataset_id))
        for dataset_id, artifact in published.items()
        if dataset_id in restricted
    }


def _drop_renders_of_missing_assets(collection: dict[str, Any]) -> None:
    """Leave out a render that draws an asset the collection has none of, such as a table without its file."""
    renders = collection.get("renders")
    if not isinstance(renders, dict):
        return
    assets = collection.get("assets", {})
    kept = {name: render for name, render in renders.items() if all(a in assets for a in render.get("assets", []))}
    if kept:
        collection["renders"] = kept
        return
    del collection["renders"]
    collection["stac_extensions"] = [
        ext for ext in collection.get("stac_extensions", []) if ext != document_parts.RENDER_EXTENSION
    ]


def _auth_schemes() -> dict[str, dict[str, str]]:
    """How a client signs in to this instance, as STAC Authentication scheme objects by name.

    Basic carries a named token's id and secret, which STAC Browser, QGIS and GDAL can send.
    Bearer carries a token's secret or a provider's access token, as API clients send it. Each
    OIDC provider is a scheme of its own, discovered from its issuer (see docs/security/authentication.md).
    """
    settings = access_settings()
    carried = [
        *(["an API token's secret"] if settings.tokens else []),
        *(["an access token from one of the OpenID Connect providers listed"] if settings.providers else []),
    ]
    bearer = ", or ".join(carried)
    bearer = f"{bearer[0].upper()}{bearer[1:]}."
    schemes: dict[str, dict[str, str]] = {"bearer": {"type": "http", "scheme": "bearer", "description": bearer}}
    if settings.tokens:
        schemes["basic"] = {
            "type": "http",
            "scheme": "basic",
            "description": "An API token's id as the username and its secret as the password.",
        }
    for provider in settings.providers:
        schemes[f"oidc-{provider.id}"] = {
            "type": "openIdConnect",
            "openIdConnectUrl": discovery_url(provider),
            "description": f"Sign in with {provider.title}.",
        }
    return dict(sorted(schemes.items()))


def _declare_authentication(
    document: dict[str, Any],
    where: stac_links.Links,
    *,
    restricted: bool = False,
    restricted_children: Set[str] = frozenset(),
) -> dict[str, Any]:
    """A copy that declares how to sign in, and which links and assets need it; unchanged when none do.

    With reads gated, every link and asset on this instance needs it; a source page or licence
    elsewhere does not. With reads public, only what reaches a restricted dataset
    (`ingestions/access.py`) does: the assets and links of its own collection (*restricted*), other
    than those up to the catalogs, and the links to its collection from others, a sub-catalog's
    `child` or a collection's `derived_from` and `source_for` (*restricted_children*, by href). A
    document with none of these is returned unchanged.
    """
    gated = auth_required_for_read()
    linked = {str(link.get("href", "")) for link in document.get("links", [])} & restricted_children
    if not (gated or restricted or linked):
        return document
    schemes = _auth_schemes()
    refs = list(schemes)

    def needs_sign_in(target: dict[str, Any], *, link: bool) -> bool:
        href = str(target.get("href", ""))
        if not where.on_instance(href):
            return False
        if gated:
            return True
        if restricted:
            return not link or target.get("rel") not in ("root", "parent")
        return href in restricted_children

    def mark(target: dict[str, Any], *, link: bool) -> dict[str, Any]:
        return {**target, "auth:refs": refs} if needs_sign_in(target, link=link) else target

    declared = {**document, "auth:schemes": schemes}
    declared["stac_extensions"] = sorted(
        {*document.get("stac_extensions", []), document_parts.AUTHENTICATION_EXTENSION}
    )
    declared["links"] = [mark(link, link=True) for link in document.get("links", [])]
    if "assets" in document:
        declared["assets"] = {key: mark(asset, link=False) for key, asset in document["assets"].items()}
    return declared


def _eligible_artifacts_by_dataset() -> dict[str, ArtifactRecord]:
    """Return the artifacts the catalogue describes: published rasters, feature collections and tables.

    Each format has its own builder (`build_collection_for_artifact`), and the gate admits only
    formats one exists for, so the catalogue never advertises a child it cannot serve.
    """
    return ingestion_services.stac_eligible_artifacts_by_dataset()
