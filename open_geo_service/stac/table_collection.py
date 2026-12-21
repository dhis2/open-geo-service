"""The STAC collection of a table dataset.

Its rows in one Parquet file, its columns described with the table extension, and what each
column is with the datacube extension (`table_cube`).
"""

from __future__ import annotations

from datetime import UTC, date, datetime

import pystac

from open_geo_service import storage
from open_geo_service.ingestions.schemas import ArtifactRecord
from open_geo_service.shared.geoparquet import PARQUET_MEDIA_TYPE
from open_geo_service.shared.urls import path_segment
from open_geo_service.stac import document_parts, file_fields, provenance
from open_geo_service.stac import links as stac_links
from open_geo_service.storage import layout


def _build_table_collection(dataset_id: str, artifact: ArtifactRecord, where: stac_links.Links) -> dict[str, object]:
    """Build the STAC collection for a table dataset: its rows in one Parquet file.

    A table document, as for a feature collection, with no geometry: `table:columns` from the
    table's schema, each with its description and the value columns with their unit, its key as
    `table:primary_key`, its period column as `table:primary_datetime`, its columns as a datacube's
    dimensions and variables (`table_cube`), and the file itself as the `data` asset. The spatial
    extent is the bounds of the feature collections the values are reported on, and the temporal
    one the first and last period, as the schema's columns represent them. Its licence, providers
    and `via` links are its template's, for a table from a data source, or its sources' for a
    computed table (`tables.sources`). Its `derived_from` links name those sources and the feature
    collections its rows report on.
    """
    from open_geo_service.stac.table_cube import table_cube
    from open_geo_service.tables import display as table_display
    from open_geo_service.tables import store as table_store
    from open_geo_service.tables.sources import table_sources

    sources = table_sources(artifact)
    summary = table_store.summarize(artifact)
    spatial = artifact.coverage.spatial_wgs84 or artifact.coverage.spatial
    collection = pystac.Collection(
        id=dataset_id,
        description=sources.description(artifact),
        extent=pystac.Extent(
            spatial=pystac.SpatialExtent([[spatial.xmin, spatial.ymin, spatial.xmax, spatial.ymax]]),
            temporal=pystac.TemporalExtent([[_start_of_day(summary.first_period), _start_of_day(summary.last_period)]]),
        ),
        title=artifact.dataset_name,
        license=sources.stac_license,
    )
    collection.extra_fields["keywords"] = [artifact.dataset_id, "table", "parquet", "stac"]
    # When a value last changed: the record is replaced on every write that changes one.
    collection.extra_fields["updated"] = document_parts._stac_datetime(artifact.created_at)
    collection.stac_extensions.append(document_parts.PORTOLAN_SCHEMA)
    collection.stac_extensions += [document_parts.TABLE_EXTENSION, document_parts.DATACUBE_EXTENSION]
    declared = table_store.schema_of(artifact)
    collection.extra_fields["table:row_count"] = summary.row_count
    collection.extra_fields["table:columns"] = _table_dataset_columns(artifact)
    collection.extra_fields["table:primary_key"] = list(declared.key)
    if period := declared.represented_by("period_start"):
        collection.extra_fields["table:primary_datetime"] = period
    dimensions, variables = table_cube(artifact, declared, summary.first_period, summary.last_period)
    collection.extra_fields["cube:dimensions"] = dimensions
    collection.extra_fields["cube:variables"] = variables
    # How a table that reports on features is drawn, decided once for every client (tables.display).
    renders = table_display.table_renders(artifact)
    if renders is not None:
        collection.extra_fields["renders"] = renders
        collection.stac_extensions.append(document_parts.RENDER_EXTENSION)

    document_parts._add_structural_links(collection, layout.Kind.TABLE, dataset_id, where)
    document_parts._add_alternate(collection, where.instance(f"/datasets/{path_segment(dataset_id)}"), "Dataset detail")
    # One link per licence: values computed from several sources are bound by each.
    for href, title in sources.license_links():
        collection.add_link(pystac.Link(rel="license", target=href, media_type="text/html", title=title))
    for link in [*provenance._derived_from(artifact, where), *_reported_on(artifact, summary.collection_ids, where)]:
        collection.add_link(
            pystac.Link(rel=link["rel"], target=link["href"], media_type=link["type"], title=link["title"])
        )
    for source_url in provenance._source_pages(dataset_id, sources.template()):
        collection.add_link(pystac.Link(rel="via", target=source_url, media_type="text/html", title="Source"))
    for link in document_parts._document_links():
        collection.add_link(
            pystac.Link(rel=link["rel"], target=link["href"], media_type=link["type"], title=link["title"])
        )

    data_path, data_key = stac_links.data_path(artifact), stac_links.data_key(dataset_id, artifact)
    if data_path is not None and data_key is not None:
        collection.add_asset(
            "data",
            pystac.Asset(
                href=where.file(data_key),
                media_type=PARQUET_MEDIA_TYPE,
                title="Table (Parquet)",
                description="The dataset's current rows, one per key; table:columns describes them.",
                roles=["data"],
                # Size and checksum, as Portolan asks of a single-file asset: a table is small, and
                # the checksum is computed once per file version.
                extra_fields=file_fields.file_fields(data_path) if storage.exists(data_path) else None,
            ),
        )
    # As for a raster collection: only when the file is there, so a client never follows a 404.
    thumbnail = layout.find_thumbnail(artifact.format, dataset_id)
    if thumbnail is not None:
        collection.add_asset(
            "thumbnail",
            pystac.Asset(
                href=where.file(document_parts._thumbnail_key(layout.Kind.TABLE, dataset_id)),
                media_type="image/png",
                title="Thumbnail",
                description=document_parts.THUMBNAIL_DESCRIPTION,
                roles=["thumbnail"],
                extra_fields=file_fields.file_fields(thumbnail),
            ),
        )
    if (data_path is not None and storage.exists(data_path)) or thumbnail is not None:
        collection.stac_extensions.append(document_parts.FILE_EXTENSION)
    collection.stac_extensions.append(document_parts.PROCESSING_EXTENSION)

    payload = collection.to_dict(include_self_link=True, transform_hrefs=False)
    payload["stac_version"] = document_parts.STAC_VERSION
    payload["providers"] = provenance._published_providers(
        sources.template(), where, provenance._processor_provider(artifact, where)
    )
    return payload


def _reported_on(artifact: ArtifactRecord, collection_ids: list[str], where: stac_links.Links) -> list[dict[str, str]]:
    """A `derived_from` link to each published feature collection the rows report on that no input link names.

    A table from a template has no inputs, but its rows still join to their feature collection,
    which a client finds by this link and the value of the table's collection dimension.
    """
    from open_geo_service.ingestions import services as ingestion_services

    computed_from = {str(recorded["collection_id"]) for recorded in ingestion_services.recorded_inputs(artifact)}
    return [
        {
            "rel": "derived_from",
            "href": where.document(stac_links.collection(layout.Kind.VECTOR, collection_id)),
            "type": "application/json",
            "title": collection_id,
        }
        for collection_id in collection_ids
        if collection_id not in computed_from and ingestion_services.stac_eligible_artifact(collection_id) is not None
    ]


def _table_dataset_columns(artifact: ArtifactRecord) -> list[dict[str, object]]:
    """`table:columns` for a table dataset: each column its schema declares, with its type, description and unit."""
    from open_geo_service.tables.schemas import STORE_COLUMNS
    from open_geo_service.tables.store import schema_of, unit_of

    declared = schema_of(artifact)
    columns: list[dict[str, object]] = []
    for field in declared.arrow:
        column: dict[str, object] = {"name": field.name, "type": str(field.type)}
        described = declared.column(field.name)
        # Only the store's own columns are not declared: it adds them to every table.
        description = described.description if described is not None else STORE_COLUMNS[field.name]
        unit = unit_of(artifact, field.name)
        if description:
            column["description"] = description
        # Common metadata's `unit`, which the table extension admits on a column.
        if unit:
            column["unit"] = unit
        columns.append(column)
    return columns


def _start_of_day(day: date | None) -> datetime | None:
    return datetime(day.year, day.month, day.day, tzinfo=UTC) if day is not None else None
