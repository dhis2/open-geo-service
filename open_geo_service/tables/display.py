"""How a table dataset that reports on features is drawn: its colours and its thumbnail (CLIM-2126).

The colours are decided once, here, and published as the table's STAC `renders`, so the thumbnail,
the map viewer and any other client draw a table alike. A table computed from a raster takes that
raster's colours, so rainfall per district is blue like the rainfall raster. See "Table datasets"
in docs/interfaces/web-interface.md.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from open_geo_service import config as api_config
from open_geo_service import storage
from open_geo_service.ingestions.schemas import ArtifactRecord
from open_geo_service.storage import layout

logger = logging.getLogger(__name__)

_PLACING = frozenset({"collection_id", "collection_version", "feature_id", "period_start", "dataset_id"})
"""What a key column represents when it places a row rather than tells its values apart.

Every other key column holding several values is a choice the reader makes, such as a class; the
map viewer offers the same choices (`app/src/pages/map/tables.ts`)."""


def source_colormap(record: ArtifactRecord) -> object | None:
    """The colormap of the raster *record* was computed from, as its template declares it, or None.

    The one published, continuous input raster whose unit is the table's value unit. A weights
    raster has another unit, and a categorical raster's colours are its classes', so neither is
    taken; with more than one candidate there is no telling which gave the values.
    """
    from open_geo_service.data_registry.services import datasets as registry_datasets
    from open_geo_service.ingestions import services as ingestion_services
    from open_geo_service.shared.classes import classification_from_template
    from open_geo_service.tables.store import schema_of, unit_of

    declared = schema_of(record)
    unit = unit_of(record, declared.values[0]) if declared.values else None
    if not unit:
        return None
    candidates: list[object] = []
    for source in ingestion_services.recorded_inputs(record):
        raster = ingestion_services.every_published_artifact(str(source["collection_id"]))
        if raster is None or layout.kind_of(raster.format) != layout.Kind.RASTER:
            continue
        template = registry_datasets.get_dataset(raster.source_dataset_id or raster.dataset_id)
        # The template's units first, as the dataset's own record lists them.
        if ((template or {}).get("units") or raster.units) != unit:
            continue
        try:
            if classification_from_template(template) is not None:
                continue
        except ValueError:
            continue
        display = template.get("display") if template else None
        candidates.append(display.get("colormap") if isinstance(display, dict) else None)
    return candidates[0] if len(candidates) == 1 else None


def table_renders(record: ArtifactRecord) -> dict[str, Any] | None:
    """The STAC `renders` of a table that reports on features, or None for any other table.

    The colours, keyed 0-255 as a raster's are; no `rescale`, since the range depends on the
    period and choices a reader picks, and the viewer spans every period of its selection.
    """
    from open_geo_service.shared.thumbnails import colormap_stops
    from open_geo_service.tables.store import schema_of

    if not schema_of(record).reports_on_features:
        return None
    colormap = source_colormap(record)
    render: dict[str, Any] = {
        "title": record.dataset_name,
        "assets": ["data"],
        "colormap": {str(i): color for i, color in enumerate(colormap_stops(colormap))},
    }
    if isinstance(colormap, str):
        render["colormap_name"] = colormap
    return {"default": render}


def _drawn_values(record: ArtifactRecord) -> tuple[str, dict[str, float], tuple[float, float]] | None:
    """The collection, the latest period's value per feature id, and the range over every period.

    As the map viewer first shows a table: its first collection, first value column and the first
    value of each choice, in stored order; a table with no period column as one period. None when
    no row has a value.
    """
    from open_geo_service.tables.store import read_rows, schema_of

    declared = schema_of(record)
    frame = read_rows(record).to_pandas()
    collection_column = declared.represented_by("collection_id")
    feature_column = declared.represented_by("feature_id")
    period_column = declared.represented_by("period_start")
    value_column = declared.values[0]
    assert collection_column and feature_column  # reports_on_features
    if frame.empty:
        return None
    # The collection, choices and period the map viewer opens on, from every row as it chooses
    # them; a missing value leaves its feature in outline.
    collection = str(frame[collection_column].iloc[0])
    frame = frame[frame[collection_column] == collection]
    for name in declared.key:
        column = declared.column(name)
        if column is not None and column.represents not in _PLACING and frame[name].nunique(dropna=False) > 1:
            first = frame[name].iloc[0]
            frame = frame[frame[name].isna()] if first is None else frame[frame[name] == first]
    known = frame[frame[value_column].notna()]
    if known.empty:
        return None
    latest = known[known[period_column] == frame[period_column].max()] if period_column else known
    values = {
        str(feature): float(value) for feature, value in zip(latest[feature_column], latest[value_column], strict=True)
    }
    return collection, values, (float(known[value_column].min()), float(known[value_column].max()))


def write_table_thumbnail(record: ArtifactRecord, *, keep_on_error: bool = True) -> Path | None:
    """Draw a table that reports on features to its thumbnail: its features coloured by value.

    The latest period, or every value of a table with no period, coloured as `table_renders`
    says, over the feature collection's stored geometry; a feature without a value is drawn in
    outline. Written to the same path as a raster's, so the datasets page,
    `GET /datasets/{id}/thumbnail.png` and the STAC `thumbnail` asset pick it up.

    A table with nothing its readers may see drawn (no values, or a collection they may not read)
    loses its thumbnail, since the old one shows what it no longer holds or may no longer show.
    The image exists only while it is safe for every reader of the table, rather than being checked
    when it is served, so it stays safe wherever it is read: the thumbnail route, or a bucket
    serving the catalog's files directly.
    **Never raises**; an error keeps the old thumbnail, as for a raster or a feature collection,
    unless *keep_on_error* is false.
    """
    from open_geo_service.tables.store import schema_of

    try:
        drawn = _drawn_values(record) if schema_of(record).reports_on_features else None
        path = _render(record, *drawn) if drawn is not None else None
    except Exception:
        logger.warning("Could not draw a thumbnail for table '%s'", record.dataset_id, exc_info=True)
        if keep_on_error:
            return None
        path = None
    if path is None:
        storage.remove(layout.thumbnail(layout.Kind.TABLE, record.dataset_id))
    return path


def saved_thumbnail(dataset_id: str) -> bytes | None:
    """The table's thumbnail as it is now, to put back with `restore_thumbnail`; None when it has none."""
    path = layout.thumbnail(layout.Kind.TABLE, dataset_id)
    return storage.read(path) if storage.exists(path) else None


def restore_thumbnail(dataset_id: str, saved: bytes | None) -> None:
    """Put back the thumbnail `saved_thumbnail` returned, or remove the table's if it had none."""
    from open_geo_service.shared.thumbnails import publish_thumbnail

    if saved is None:
        storage.remove(layout.thumbnail(layout.Kind.TABLE, dataset_id))
    else:
        publish_thumbnail(layout.Kind.TABLE, dataset_id, lambda pending: pending.write_bytes(saved))


def redraw_table_thumbnails(changed: str) -> None:
    """Draw again the thumbnails a change to *changed*'s access affects: its own, and the tables' over it.

    A table over a collection its readers may no longer read loses its thumbnail, even when it
    cannot be drawn at all, and one over a collection they may read again gets it back. Drafts
    too, since a write draws every table's thumbnail and the route serves the latest record. Each
    under its table's lock, as a write draws it.
    """
    from open_geo_service.ingestions import services as ingestion_services
    from open_geo_service.storage import writer_lease

    affected = [
        dataset_id
        for dataset_id, record in ingestion_services.latest_table_artifacts_by_dataset().items()
        if dataset_id == changed or _may_report_on(record, changed)
    ]
    for dataset_id in affected:
        with writer_lease.dataset_lock(dataset_id):
            record = ingestion_services.latest_table_artifact(dataset_id)
            if record is not None:
                write_table_thumbnail(record, keep_on_error=False)


def _may_report_on(record: ArtifactRecord, collection_id: str) -> bool:
    """Whether the table reports on the collection; True when its rows cannot be read to tell.

    So one unreadable table neither stops an access change, nor keeps a thumbnail its readers
    may no longer see: drawn again, it is removed if it cannot be drawn.
    """
    from open_geo_service.tables.store import schema_of, summarize

    if not schema_of(record).reports_on_features:
        return False
    try:
        return collection_id in summarize(record).collection_ids
    except Exception:
        logger.warning("Could not read table '%s' to see whether it reports on '%s'", record.dataset_id, collection_id)
        return True


def _render(
    record: ArtifactRecord, collection: str, values: dict[str, float], range_: tuple[float, float]
) -> Path | None:
    low, high = range_
    import geopandas as gpd
    from matplotlib.colors import Normalize, to_hex

    from open_geo_service.ingestions import access
    from open_geo_service.ingestions import services as ingestion_services
    from open_geo_service.shared.thumbnails import (
        THUMBNAIL_LONG_SIDE_PIXELS,
        publish_thumbnail,
        render_features_png,
        resolve_colormap,
    )

    # The thumbnail is served to the table's readers, so it never draws geometry they may not read,
    # and one drawn before the collection was restricted goes (`redraw_table_thumbnails`).
    if not access.readers_may_read(record.dataset_id, collection):
        logger.info("Table '%s' reports on restricted '%s'; no thumbnail", record.dataset_id, collection)
        return None
    features = ingestion_services.stac_eligible_artifact(collection)
    if features is None or features.features is None:
        logger.info("Table '%s' reports on '%s', which is not published; no thumbnail", record.dataset_id, collection)
        return None
    path = features.path or (features.asset_paths[0] if features.asset_paths else None)
    if path is None:
        return None
    frame = gpd.read_parquet(storage.key(path), filesystem=storage.parquet_filesystem())
    frame = frame[frame.geometry.notna() & ~frame.geometry.is_empty].to_crs(api_config.get_crs())
    colormap = resolve_colormap(source_colormap(record))
    scale = Normalize(vmin=low, vmax=high if high > low else low + 1)
    ids = frame[features.features.id_property].astype(str)
    frame = frame.assign(_fill=[to_hex(colormap(scale(values[i]))) if i in values else "none" for i in ids])
    return publish_thumbnail(
        layout.Kind.TABLE,
        record.dataset_id,
        lambda pending: render_features_png(frame, pending, long_side=THUMBNAIL_LONG_SIDE_PIXELS, fill_column="_fill"),
    )
