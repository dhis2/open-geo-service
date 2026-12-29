"""The STAC collection of a feature collection.

One GeoParquet file, with its PMTiles vector tiles and MapLibre style when they were built.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import pystac
from fastapi import HTTPException

from open_geo_service import storage
from open_geo_service.data_registry.variants import keywords_of
from open_geo_service.features import providers, store, tiles
from open_geo_service.features import templates as feature_templates
from open_geo_service.ingestions.schemas import ArtifactRecord, FeatureDetail
from open_geo_service.shared import geoparquet
from open_geo_service.shared.geoparquet import PARQUET_MEDIA_TYPE
from open_geo_service.shared.licences import DatasetLicence, parse_licence
from open_geo_service.shared.urls import path_segment
from open_geo_service.stac import document_parts, file_fields, provenance
from open_geo_service.stac import links as stac_links
from open_geo_service.storage import layout

logger = logging.getLogger(__name__)

_UNBOUNDED_TEMPORAL_EXTENT: list[list[datetime | None]] = [[None, None]]
"""How STAC says "no temporal extent", for a collection whose features have no time axis."""


def _build_feature_collection(dataset_id: str, artifact: ArtifactRecord, where: stac_links.Links) -> dict[str, object]:
    """Build the STAC collection for a GeoParquet feature collection.

    A second builder rather than a branch through the raster one. Nothing here opens a datacube:
    the extent comes from the record's own coverage, the table fields come from `FeatureDetail`
    and the stored file's footer, and the only asset is the GeoParquet itself.

    STAC has no `itemType` to discriminate on — a Collection's `type` is always "Collection" —
    so a client tells the two apart by the extensions and asset media types they declare, which
    is what OGS already does for rasters through `datacube` and `zarr`. This declares `table`
    and neither of those.

    No temporal extent is invented. A boundary set has no time axis, and its release version is
    a release identifier rather than a date — `geoservice:2026-08-19.0` is not an instant, and turning
    one into a temporal extent would publish a time range no feature was observed in.
    """
    detail = artifact.features
    if detail is None:
        raise HTTPException(
            status_code=500,
            detail=f"Feature collection '{dataset_id}' has no feature detail to describe",
        )
    source_dataset = feature_templates.get_feature_template(artifact.dataset_id) or {}
    licence = parse_licence(source_dataset.get("license"))
    spatial = artifact.coverage.spatial_wgs84 or artifact.coverage.spatial

    collection = pystac.Collection(
        id=dataset_id,
        description=_feature_collection_description(dataset_id, artifact, source_dataset),
        extent=pystac.Extent(
            spatial=pystac.SpatialExtent([[spatial.xmin, spatial.ymin, spatial.xmax, spatial.ymax]]),
            # `[[None, None]]` is how STAC says "no temporal extent". The field is required on a
            # Collection, so an unbounded interval is the honest answer for static geometry
            # rather than an omission or a made-up range.
            temporal=pystac.TemporalExtent(_UNBOUNDED_TEMPORAL_EXTENT),
        ),
        title=artifact.dataset_name,
        license=licence.stac_license,
    )
    collection.extra_fields["keywords"] = _feature_keywords(artifact, source_dataset)
    # The CRS the geometry is actually stored in, which for a reprojected collection is not
    # WGS 84 even though the extent above is — `spatial_wgs84` exists for exactly that split.
    collection.extra_fields["proj:code"] = detail.crs
    collection.stac_extensions.extend([document_parts.PROJECTION_EXTENSION, document_parts.PORTOLAN_SCHEMA])
    if artifact.version is not None:
        collection.extra_fields["version"] = artifact.version.value
        collection.stac_extensions.append(document_parts.VERSION_EXTENSION)
    citation = document_parts.citation_fields(source_dataset)
    if citation:
        collection.extra_fields.update(citation)
        collection.stac_extensions.append(document_parts.SCIENTIFIC_EXTENSION)

    # When the collection was last refreshed, which for a mirror of an upstream source is when
    # it was last synced from it.
    collection.extra_fields["updated"] = document_parts._stac_datetime(artifact.created_at)

    _apply_table_extension(collection, artifact, detail, source_dataset)
    _add_feature_collection_links(
        collection,
        dataset_id=dataset_id,
        where=where,
        licence=licence,
        source_dataset=source_dataset,
        version=artifact.version.value if artifact.version is not None else None,
    )
    data_path, data_key = stac_links.data_path(artifact), stac_links.data_key(dataset_id, artifact)
    if data_path is not None and data_key is not None:
        collection.add_asset(
            "data",
            pystac.Asset(
                href=where.file(data_key),
                media_type=PARQUET_MEDIA_TYPE,
                title="GeoParquet collection",
                description=(
                    "Every feature with all its properties, in one GeoParquet file; table:columns describes them."
                ),
                roles=["data"],
                extra_fields=(
                    file_fields.recorded_file_fields(data_path, artifact.data_checksum)
                    if storage.exists(data_path)
                    else None
                ),
            ),
        )
    # Vector tiles for display, when the refresh built them, and the style the viewer draws them
    # with. The `pmtiles` link is how web-map-links clients find the archive and its layer.
    tiles_path = tiles.archive_path(data_path) if data_path is not None and data_key is not None else None
    if tiles_path is not None and storage.exists(tiles_path):
        tiles_href = where.file(f"{layout.dataset_key(layout.Kind.VECTOR, dataset_id)}/{tiles_path.name}")
        collection.add_asset(
            "tiles",
            pystac.Asset(
                href=tiles_href,
                media_type=tiles.PMTILES_MEDIA_TYPE,
                title="Vector tiles (PMTiles)",
                description="The features as vector tiles in one PMTiles archive, for drawing on a map.",
                roles=["visual"],
                extra_fields=file_fields.recorded_file_fields(tiles_path, detail.tiles_checksum),
            ),
        )
        style_href = where.style(layout.Kind.VECTOR, dataset_id)
        if style_href is not None:
            collection.add_asset(
                "style",
                pystac.Asset(
                    href=style_href,
                    media_type=tiles.STYLE_MEDIA_TYPE,
                    title="MapLibre style",
                    description="A MapLibre style that draws the vector tiles.",
                    roles=["style"],
                ),
            )
        collection.add_link(
            pystac.Link(
                rel="pmtiles",
                target=tiles_href,
                media_type=tiles.PMTILES_MEDIA_TYPE,
                title="Vector tiles (PMTiles)",
                extra_fields={"pmtiles:layers": [tiles.TILE_LAYER]},
            )
        )
        collection.stac_extensions.append(document_parts.WEB_MAP_LINKS_EXTENSION)
    # As for a raster collection: only when the file is there, so a client never follows a
    # thumbnail href to a 404.
    thumbnail = layout.find_thumbnail(artifact.format, dataset_id)
    if thumbnail is not None:
        collection.add_asset(
            "thumbnail",
            pystac.Asset(
                href=where.file(document_parts._thumbnail_key(layout.Kind.VECTOR, dataset_id)),
                media_type="image/png",
                title="Thumbnail",
                description=document_parts.THUMBNAIL_DESCRIPTION,
                roles=["thumbnail"],
                extra_fields=file_fields.file_fields(thumbnail),
            ),
        )

    # As for a raster collection: declared only when an asset carries `file:*` fields, which a
    # collection whose GeoParquet has gone missing does not.
    if any("file:size" in asset.extra_fields for asset in collection.assets.values()):
        collection.stac_extensions.append(document_parts.FILE_EXTENSION)

    # `transform_hrefs=False` because every href here is already absolute. With it on, pystac
    # resolves the root link to rewrite relative ones — which means *fetching* the catalogue
    # over HTTP while serving a request for one of its children.
    collection.stac_extensions.append(document_parts.PROCESSING_EXTENSION)

    payload = collection.to_dict(include_self_link=True, transform_hrefs=False)
    payload["stac_version"] = document_parts.STAC_VERSION
    payload["providers"] = provenance._published_providers(
        source_dataset, where, provenance._processor_provider(artifact, where)
    )
    return payload


def _apply_table_extension(
    collection: pystac.Collection, artifact: ArtifactRecord, detail: "FeatureDetail", source_dataset: dict[str, Any]
) -> None:
    """Declare the table extension and fill it from the record and the stored file.

    `row_count`, `primary_geometry` and `primary_key`, the identifier column a table's feature
    column joins to, are record facts — counted when the collection was
    written, so they need no file read. `columns` is a footer read, because the record
    deliberately does not duplicate the file's schema: `FeatureDetail` holds what a collection
    must *remember*, and the columns are something the file already states. Their descriptions
    come from the provider that wrote the file, which knows what each property means.
    """
    collection.stac_extensions.append(document_parts.TABLE_EXTENSION)
    collection.extra_fields["table:row_count"] = detail.feature_count
    # A column name, not a geometry type. One column may hold points and polygons together, so
    # this says where the geometry is and `geometry_types` in the file says what is in it.
    collection.extra_fields["table:primary_geometry"] = detail.primary_geometry
    collection.extra_fields["table:primary_key"] = [detail.id_property]
    columns = _stored_table_columns(artifact, detail)
    descriptions = providers.column_descriptions(detail.provider, source_dataset.get("params") or {})
    for column in columns:
        description = descriptions.get(str(column["name"]))
        if description:
            column["description"] = description
        if column["name"] == detail.primary_geometry and (types := store.geojson_geometry_types(artifact)):
            column["vector:geometry_types"] = types
            collection.stac_extensions.append(document_parts.VECTOR_EXTENSION)
    if columns:
        collection.extra_fields["table:columns"] = columns


def _stored_table_columns(artifact: ArtifactRecord, detail: "FeatureDetail") -> list[dict[str, object]]:
    """Return `table:columns` for the stored file, or an empty list when it cannot be read.

    An unreadable file leaves the collection without `table:columns` rather than failing the
    whole document: the record-derived fields above are still true and still useful, and a
    catalogue entry that 500s tells a client less than one that describes what it can.
    """
    path = artifact.path or (artifact.asset_paths[0] if artifact.asset_paths else None)
    if path is None:
        return []
    return [{**column} for column in geoparquet.table_columns(path, geometry_column=detail.primary_geometry)]


def _add_feature_collection_links(
    collection: pystac.Collection,
    *,
    dataset_id: str,
    where: stac_links.Links,
    licence: DatasetLicence,
    source_dataset: dict[str, Any],
    version: str | None,
) -> None:
    """Attach the same link set a raster collection carries, plus the licence, source and docs.

    A collection mirrored from an upstream source links back to it: `via` to the source's page
    (the template's `source_url`) and `canonical` to the source's own STAC collection
    (`source_stac`), so a client can follow the chain to the authoritative metadata. `canonical`
    names that one collection, so a `{version}` in `source_stac` is filled with the release this
    collection was read from, and the link is left out when there is no version to fill it.
    """
    document_parts._add_structural_links(collection, layout.Kind.VECTOR, dataset_id, where)
    document_parts._add_alternate(collection, where.instance(f"/datasets/{path_segment(dataset_id)}"), "Dataset detail")
    # The only way a bespoke licence travels: `license` can only say `other`, so without this a
    # client learns nothing about the terms beyond "not SPDX". Same reasoning as the raster path.
    if licence.url:
        collection.add_link(
            pystac.Link(
                rel="license",
                target=licence.url,
                media_type="text/html",
                title=licence.name or licence.identifier or "Licence",
            )
        )
    source_stac = source_dataset.get("source_stac")
    if isinstance(source_stac, str) and source_stac.strip():
        href = source_stac.strip()
        if "{version}" in href:
            href = href.replace("{version}", version) if version else ""
        if href:
            collection.add_link(
                pystac.Link(rel="canonical", target=href, media_type="application/json", title="Source STAC collection")
            )
    for link in [
        *provenance._source_links(dataset_id, source_dataset),
        *provenance._source_for(dataset_id, where),
        *document_parts._document_links(),
    ]:
        collection.add_link(
            pystac.Link(rel=link["rel"], target=link["href"], media_type=link["type"], title=link["title"])
        )


def _feature_collection_description(dataset_id: str, artifact: ArtifactRecord, source_dataset: dict[str, Any]) -> str:
    """The collection description: the template's own prose when it has one.

    Same rule as the raster path, with a generated fallback that says what the thing is rather
    than calling it a GeoZarr dataset, which it is not.
    """
    description = source_dataset.get("description")
    if isinstance(description, str) and description.strip():
        return description.strip()
    logger.debug("Feature collection %s declares no description; using the generated one", dataset_id)
    return f"Published feature collection for {artifact.dataset_name}"


def _feature_keywords(artifact: ArtifactRecord, source_dataset: dict[str, Any]) -> list[str]:
    """Keywords for a feature collection: what it is, its source and the template's own."""
    keywords = [artifact.dataset_id, "features", "vector"]
    for key in ("source", "short_name"):
        value = source_dataset.get(key)
        if isinstance(value, str) and value:
            keywords.append(value)
    return list(dict.fromkeys([*keywords, *keywords_of(source_dataset)]))
