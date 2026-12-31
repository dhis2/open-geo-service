"""The STAC collection of a raster.

An Icechunk store described as a datacube, from xstac's reading of the store, cached per artifact,
with the renders the map viewer draws it with. The datacube fields themselves are built in
`datacube.py`.
"""

from __future__ import annotations

import logging
from copy import deepcopy
from typing import Any, TypeVar

import pystac
import xarray as xr
from fastapi import HTTPException
from xstac import xarray_to_stac

from open_geo_service.data_accessor.services.accessor import open_icechunk_dataset
from open_geo_service.data_manager.services.utils import get_time_dim, get_x_y_dims
from open_geo_service.data_registry.services import datasets as registry_datasets
from open_geo_service.data_registry.variants import keywords_of
from open_geo_service.ingestions.schemas import ArtifactRecord
from open_geo_service.shared.classes import (
    STAC_CLASSIFICATION_EXTENSION,
    classification_from_template,
    stac_classes,
)
from open_geo_service.shared.crs import canonical_crs_code, is_builtin_crs
from open_geo_service.shared.display import display_range
from open_geo_service.shared.licences import DatasetLicence, parse_licence
from open_geo_service.shared.thumbnails import colormap_stops
from open_geo_service.shared.time import (
    parse_period_string_to_datetime,
    period_cadence,
    period_type_to_iso_step,
    resolve_iso_period_step,
)
from open_geo_service.shared.urls import path_segment
from open_geo_service.stac import datacube, document_parts, file_fields, provenance
from open_geo_service.stac import links as stac_links
from open_geo_service.stac.media_types import ZARR_V3_MEDIA_TYPE, data_group_open_kwargs, zarr_media_type
from open_geo_service.stac.variants import variant_links
from open_geo_service.storage import layout

logger = logging.getLogger(__name__)

ARTIFACT_CACHE_MAXSIZE = 128


_xstac_collection_cache: dict[str, dict[str, Any]] = {}


# Media type per artifact id — see _zarr_media_type for why this needs its own cache.
_zarr_media_type_cache: dict[str, str] = {}


_V = TypeVar("_V")


def _build_raster_collection(dataset_id: str, artifact: ArtifactRecord, where: stac_links.Links) -> dict[str, object]:
    """Build the STAC collection for a Zarr- or Icechunk-backed datacube."""
    source_dataset = registry_datasets.get_dataset(artifact.dataset_id) or {}
    _artifact_store_path(artifact)  # a record naming no store fails with that, before its place is checked
    store_key = stac_links.data_key(dataset_id, artifact)
    if store_key is None:
        raise HTTPException(status_code=500, detail=f"The store of '{dataset_id}' is outside its folder")
    # Only when the file is actually there: a collection that advertises a thumbnail a client
    # then 404s on is worse than one that advertises none. A render that failed or found
    # nothing to draw leaves an otherwise complete collection without the asset.
    thumbnail = layout.find_thumbnail(artifact.format, dataset_id)
    licence = parse_licence(source_dataset.get("license"))

    template = _build_collection_template(
        dataset_id=dataset_id,
        artifact=artifact,
        collection_href=where.self_link(stac_links.collection(layout.Kind.RASTER, dataset_id)),
        catalog_href=where.document(stac_links.CATALOG),
        parent_href=where.document(stac_links.subcatalog(layout.Kind.RASTER)),
        dataset_href=where.instance(f"/datasets/{path_segment(dataset_id)}"),
        icechunk_href=where.file(store_key),
        source_dataset=source_dataset,
        description=_collection_description(dataset_id, artifact, source_dataset),
        licence=licence,
    )
    template_links = [_link_to_dict(link) for link in template.links]
    period_type = source_dataset.get("period_type")

    collection_payload = _build_collection_with_xstac(artifact=artifact, template=template, period_type=period_type)
    collection_payload["type"] = "Collection"
    collection_payload["stac_version"] = document_parts.STAC_VERSION
    collection_payload["description"] = template.description
    collection_payload["title"] = template.title
    collection_payload["renders"] = _build_renders(artifact, source_dataset)
    extensions = {
        document_parts.DATACUBE_EXTENSION,
        document_parts.ZARR_EXTENSION,
        document_parts.RENDER_EXTENSION,
        document_parts.PORTOLAN_SCHEMA,
    }
    existing_extensions = collection_payload.get("stac_extensions", [])
    if isinstance(existing_extensions, list):
        collection_payload["stac_extensions"] = sorted({*existing_extensions, *extensions})
    else:
        collection_payload["stac_extensions"] = sorted(extensions)
    # STAC defines `rel: license` for exactly this, and it is the only way a bespoke licence
    # travels: the `license` field can only say `other`, so without the link a client learns
    # nothing about the Copernicus terms beyond "not SPDX".
    if licence.url:
        template_links.append(
            {
                "rel": "license",
                "href": licence.url,
                "type": "text/html",
                "title": licence.name or licence.identifier or "Licence",
            }
        )
    template_links.extend(provenance._derived_from(artifact, where))
    template_links.extend(provenance._source_for(artifact.dataset_id, where))
    template_links.extend(variant_links(artifact.dataset_id, where))
    # As for a feature collection: the original source this collection mirrors, and when the copy
    # was last synced from it. A workflow output names the sources of the data it was made from.
    template_links.extend(provenance._source_links(artifact.dataset_id, source_dataset))
    collection_payload["updated"] = document_parts._stac_datetime(artifact.created_at)
    # Relative, as for the catalog and feature collections, so they resolve beside the document.
    template_links.extend(document_parts._document_links())
    collection_payload["links"] = template_links
    assets = collection_payload.setdefault("assets", {})
    from_xstac = assets.get("icechunk", {}) if isinstance(assets, dict) else {}
    template_asset = _asset_to_dict(_required_data_asset(template))
    collection_payload["assets"]["icechunk"] = {
        **from_xstac,
        **template_asset,
        "zarr:node_type": "group",
        "zarr:zarr_format": 3,
        # A pyramid's root has no data variables, so a client following the catalogue is sent to
        # its full-resolution level.
        "xarray:open_kwargs": {
            "zarr_format": 3,
            "consolidated": False,
            **data_group(artifact),
        },
    }
    # As recorded when the store was written, so no catalog write lists a store (CLIM-2137). 0 is
    # what a store that could not be read records, so it is left out rather than published.
    if artifact.size_bytes:
        collection_payload["assets"]["icechunk"]["file:size"] = artifact.size_bytes
        collection_payload["stac_extensions"] = sorted(
            {*collection_payload.get("stac_extensions", []), document_parts.FILE_EXTENSION}
        )
    if thumbnail is not None:
        # `thumbnail` is a standardised STAC asset role, and a Collection may carry assets —
        # the spec recommends collection-level assets for exactly this shape, a standalone
        # collection fronting a Zarr store with no items. So no extension is needed and any
        # STAC client (STAC Browser among them) picks the image up unaided. Added here rather
        # than on the pystac template because only the assets assembled here reach the
        # payload; the template's are rebuilt from the xstac output above.
        collection_payload["assets"]["thumbnail"] = {
            "href": where.file(document_parts._thumbnail_key(layout.Kind.RASTER, dataset_id)),
            "type": "image/png",
            "title": "Thumbnail",
            "description": document_parts.THUMBNAIL_DESCRIPTION,
            "roles": ["thumbnail"],
            **file_fields.file_fields(thumbnail),
        }
        collection_payload["stac_extensions"] = sorted(
            {*collection_payload["stac_extensions"], document_parts.FILE_EXTENSION}
        )
    # A categorical dataset's classes, so a client can label and colour the codes rather than
    # read them as a continuous scale (CLIM-895).
    classification = classification_from_template(source_dataset)
    if classification is not None:
        collection_payload["assets"]["icechunk"]["classification:classes"] = stac_classes(classification)
        collection_payload["stac_extensions"] = sorted(
            {*collection_payload.get("stac_extensions", []), STAC_CLASSIFICATION_EXTENSION}
        )
    collection_payload["license"] = template.license
    if artifact.version is not None:
        collection_payload["version"] = artifact.version.value
        collection_payload["stac_extensions"] = sorted(
            {*collection_payload["stac_extensions"], document_parts.VERSION_EXTENSION}
        )
    citation = document_parts.citation_fields(source_dataset)
    if citation:
        collection_payload.update(citation)
        collection_payload["stac_extensions"] = sorted(
            {*collection_payload.get("stac_extensions", []), document_parts.SCIENTIFIC_EXTENSION}
        )
    collection_payload["stac_extensions"] = sorted(
        {*collection_payload.get("stac_extensions", []), document_parts.PROCESSING_EXTENSION}
    )
    collection_payload["providers"] = provenance._published_providers(
        source_dataset, where, provenance._processor_provider(artifact, where)
    )
    datacube._remove_helper_variables(collection_payload)
    datacube._add_band_statistics(collection_payload, artifact)
    datacube._round_spatial_steps(collection_payload)
    # Prefer an explicit extents.temporal.resolution; fall back to the dataset's
    # period_type so openEO save_result outputs (which omit the extents block) still
    # get a temporal step — the map viewer needs it to build the time slider.
    datacube._override_time_step(
        collection_payload,
        resolve_iso_period_step(source_dataset) or period_type_to_iso_step(period_type),
        cadence=period_cadence(period_type),
    )
    # Spatial extent comes from the live store (set in _build_collection_with_xstac),
    # not the artifact coverage — see _wgs84_extent_from_store. Temporal still tracks the
    # artifact's materialized coverage.
    datacube._override_temporal_extent_from_artifact(collection_payload, artifact)
    datacube._sanitize_variable_attrs(collection_payload)
    datacube._add_template_attrs(collection_payload, artifact.variable, source_dataset)
    # Last, because the cf: fields are only known after the variables are built and sanitized.
    datacube._declare_cf_extension_if_used(collection_payload)
    return collection_payload


def _collection_description(dataset_id: str, artifact: ArtifactRecord, source_dataset: dict[str, Any]) -> str:
    """The collection description: the template's own text when it has one (CLIM-973).

    A dataset template can carry a `description`, and until this it had no reader anywhere —
    the collection always published a generated sentence, so a template author wrote a
    description, saw it accepted, and it went nowhere. That matters most for datasets whose
    values mislead without a caveat: Meta RWI ranks micro-regions *within one country*, MODIS
    LST is surface rather than 2 m air temperature. Each is a trap that produces plausible-looking
    output when missed, and
    the published collection is the only place an API consumer would look.

    The generated fallback stays for templates without one, and notably for openEO
    `save_result` outputs, which have no template block at all.
    """
    description = source_dataset.get("description")
    if isinstance(description, str) and description.strip():
        return description.strip()
    logger.debug("Dataset %s declares no description; using the generated one", dataset_id)
    return f"Published GeoZarr dataset for {artifact.dataset_name}"


def _build_collection_template(
    *,
    dataset_id: str,
    artifact: ArtifactRecord,
    collection_href: str | None,
    catalog_href: str,
    parent_href: str,
    dataset_href: str | None,
    icechunk_href: str,
    source_dataset: dict[str, Any],
    description: str,
    licence: DatasetLicence,
) -> pystac.Collection:
    spatial = artifact.coverage.spatial_wgs84 or artifact.coverage.spatial
    temporal = artifact.coverage.temporal
    template = pystac.Collection(
        id=dataset_id,
        description=description,
        extent=pystac.Extent(
            spatial=pystac.SpatialExtent([[spatial.xmin, spatial.ymin, spatial.xmax, spatial.ymax]]),
            temporal=pystac.TemporalExtent(
                [
                    [
                        parse_period_string_to_datetime(temporal.start) if temporal.start else None,
                        parse_period_string_to_datetime(temporal.end) if temporal.end else None,
                    ]
                ]
            ),
        ),
        title=artifact.dataset_name,
        stac_extensions=[
            document_parts.DATACUBE_EXTENSION,
            document_parts.PROJECTION_EXTENSION,
            document_parts.ZARR_EXTENSION,
        ],
        license=licence.stac_license,
    )
    # WGS84 default; the store's native CRS (read from its proj:code attr in
    # _build_collection_with_xstac) overrides this. The instance config CRS is
    # never used — every dataset reports the CRS it was stored in.
    template.extra_fields["keywords"] = _keywords(artifact, source_dataset)
    template.extra_fields["proj:code"] = "EPSG:4326"
    template.clear_links()
    if collection_href is not None:
        template.add_link(pystac.Link(rel="self", target=collection_href, media_type="application/json"))
    template.add_link(pystac.Link(rel="root", target=catalog_href, media_type="application/json"))
    template.add_link(pystac.Link(rel="parent", target=parent_href, media_type="application/json"))
    document_parts._add_alternate(template, dataset_href, "Dataset detail")
    template.add_asset(
        "icechunk",
        pystac.Asset(
            href=icechunk_href,
            # As the STAC Zarr best practices and xpystac name an Icechunk repository.
            media_type="application/vnd.zarr+icechunk",
            title="Icechunk repository",
            description=(
                "The data as an Icechunk repository of a Zarr v3 store, for the Icechunk libraries in Python "
                "and JavaScript, with the dataset's version history. Its main branch is the published version. "
                "xarray:open_kwargs says how to open it."
            ),
            roles=["data"],
        ),
    )
    return template


def _add_crs_render_hints(*, template: pystac.Collection, ds: xr.Dataset, store_crs: str) -> None:
    """Surface CRS render hints on the collection for projected (non-built-in) stores.

    A client reprojecting Zarr on the fly needs to resolve the store's CRS. We used to hand
    it a proj4 string under ``ogs:proj4`` because zarr-layer 0.6.1 accepted
    only its two built-in codes or an explicit proj4 definition. From 0.8.0 it resolves a
    code through proj4's own registry, and a code proj4 does not ship through the full
    definition the store publishes for itself (``shared/crs.py``, ``store_crs_attrs``) — so
    that non-standard field and the viewer's epsg.io fallback are both retired (CLIM-833)
    and only standard fields remain.

    Three fields are emitted:

    * ``proj:wkt2`` — the STAC Projection-extension standard, lossless CRS
      representation. It is the same information the store already carries, in the CF
      ``spatial_ref`` grid-mapping's ``crs_wkt`` attribute and in its own ``proj:wkt2``
      root attribute (``shared/crs.py``, ``store_crs_attrs``); this is the copy a client
      that reads the catalogue and never opens the Zarr can see.
    * ``proj:projjson`` — the same CRS as PROJJSON. Also a STAC Projection-extension
      standard (and the GeoZarr ``proj:`` convention), but a JSON object a JS/STAC
      client can consume directly instead of parsing WKT2.
    * ``proj:bbox`` — the data extent in the store's native CRS, as an optional hint for
      STAC clients. It is *not* how our own viewer places a layer, and not the primary
      record of a store's geometry: both write paths already write the GeoZarr
      ``spatial:bbox`` — and ``spatial:transform`` whenever the cell size is derivable from
      the coordinates, so all but a degenerate single-cell axis — into the store itself
      (``shared/geozarr.py``, via ``data_manager/services/downloader.py`` and
      ``streaming/store.py``), and from 0.8.0 zarr-layer reads those directly. The viewer
      therefore passes no ``bounds`` and lets the library read the store.

      Publishing the extent here still helps a STAC client that has the catalogue but has
      not opened the store, and spares a reprojecting client the coordinate-array read it
      would otherwise need. Note the two describe the extent differently: ``spatial:bbox``
      is edge-based under ``pixel`` registration, whereas this falls back to the coordinate
      min/max — cell centres — when the store declares no ``spatial:bbox``.

      Stores written before CLIM-852 declare their ``spatial:*`` axes transposed, which now
      misplaces them for any client that trusts the convention; see CLIM-1008.
    """
    if is_builtin_crs(store_crs):
        return
    try:
        from pyproj import CRS

        # Prefer the CRS the data was actually written with (the CF grid-mapping WKT)
        # over re-deriving from the code, when the store carries it.
        wkt: str | None = None
        spatial_ref = ds.get("spatial_ref")
        if spatial_ref is not None:
            wkt = spatial_ref.attrs.get("crs_wkt") or spatial_ref.attrs.get("spatial_ref")
        crs = CRS.from_wkt(wkt) if wkt else CRS.from_user_input(store_crs)

        # Force WKT2 explicitly — pyproj's to_wkt() default can vary by version and could
        # emit WKT1 (PROJCS); the STAC Projection extension defines proj:wkt2 as WKT2.
        template.extra_fields["proj:wkt2"] = crs.to_wkt(version="WKT2_2019")
        # PROJJSON alongside it — the same CRS as a JSON object, cheaper for JS/STAC
        # clients than parsing WKT2. Cheap to emit next to the WKT2 above.
        template.extra_fields["proj:projjson"] = crs.to_json_dict()
    except Exception:
        logger.warning("Could not derive CRS render hints for '%s'", store_crs, exc_info=True)

    # proj:bbox — the native-CRS extent. Prefer the GeoZarr ``spatial:bbox`` the store
    # root already carries; fall back to the x/y coordinate arrays for stores that lack it.
    try:
        bbox = ds.attrs.get("spatial:bbox")
        if not (isinstance(bbox, (list, tuple)) and len(bbox) == 4):
            x_dim, y_dim = get_x_y_dims(ds)
            xs, ys = ds[x_dim].values, ds[y_dim].values
            # Coordinates are cell centres, so this bbox sits a half-pixel inside the
            # true data edge — acceptable for a render/placement hint.
            bbox = [xs.min(), ys.min(), xs.max(), ys.max()]
        template.extra_fields["proj:bbox"] = [float(v) for v in bbox]
    except Exception:
        logger.warning("Could not derive proj:bbox for '%s'", store_crs, exc_info=True)


def _wgs84_extent_from_store(ds: xr.Dataset, store_crs: str, x_dim: str, y_dim: str) -> list[float] | None:
    """Return the store's spatial extent as WGS84 ``[west, south, east, north]``.

    STAC collections must report their spatial extent in WGS84. Deriving it live from the
    published store (the same coordinates ``cube:dimensions`` reads) keeps the two
    consistent and avoids the cached ``coverage`` record, which can go stale or hold a
    native-CRS (metre) bbox for projected stores.
    """
    try:
        xmin, xmax = float(ds[x_dim].min()), float(ds[x_dim].max())
        ymin, ymax = float(ds[y_dim].min()), float(ds[y_dim].max())
        if canonical_crs_code(store_crs) == "EPSG:4326":
            return [xmin, ymin, xmax, ymax]
        from pyproj import Transformer

        transformer = Transformer.from_crs(store_crs, "EPSG:4326", always_xy=True)
        west, south, east, north = transformer.transform_bounds(xmin, ymin, xmax, ymax)
        return [west, south, east, north]
    except Exception:
        logger.warning("Could not derive WGS84 extent from store for '%s'", store_crs, exc_info=True)
        return None


def _build_collection_with_xstac(
    *, artifact: ArtifactRecord, template: pystac.Collection, period_type: Any = None
) -> dict[str, Any]:
    # Keyed on period_type as well as the artifact: correcting a template's cadence
    # changes the payload (an irregular one gains `values`) without producing a new artifact.
    cache_key = f"{_written(artifact)}:{period_type}"
    cached_payload = _xstac_collection_cache.get(cache_key)
    if cached_payload is not None:
        return deepcopy(cached_payload)

    try:
        ds = _open_published_store(artifact)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to open published Zarr store for artifact '%s'", artifact.artifact_id)
        raise HTTPException(
            status_code=503,
            detail=f"Published Zarr store for artifact '{artifact.artifact_id}' is temporarily unavailable",
        ) from exc
    try:
        # The store's native CRS (written by the ingest orchestrator) takes precedence
        # over the instance-wide CRS set in _build_collection_template. Plugins that
        # store data in WGS84 (e.g. CHIRPS3) should not inherit the instance UTM CRS.
        store_crs = ds.attrs.get("proj:code")
        if store_crs:
            store_crs = canonical_crs_code(store_crs)
            template.extra_fields["proj:code"] = store_crs
            _add_crs_render_hints(template=template, ds=ds, store_crs=store_crs)
        x_dimension, y_dimension = get_x_y_dims(ds)
        try:
            time_dimension: str | None = get_time_dim(ds)
        except ValueError:
            time_dimension = None  # static dataset with no time dimension
        if time_dimension is not None:
            result = xarray_to_stac(
                ds,
                template,
                temporal_dimension=time_dimension,
                x_dimension=x_dimension,
                y_dimension=y_dimension,
                x_step=datacube._regular_step(ds[x_dimension].values),
                y_step=datacube._regular_step(ds[y_dimension].values),
                # The store's own CRS, not a constant: these axes are in whatever the store
                # uses, and seNorge's are UTM33 metres. See reference_system_for.
                reference_system=datacube.reference_system_for(store_crs),
                # Schema validation can trigger outbound fetches for STAC extension schemas.
                validate=False,
            )
        else:
            # xarray_to_stac raises KeyError when temporal_dimension is None and the
            # dataset has no CF time axis (e.g. after reduce_dimension removes it).
            # Fall back to the template and build cube metadata manually so the
            # map viewer can identify the correct variable and dimensions.
            result = template
        # build_collection replaces links from the template after xstac runs, so
        # clear xstac/pystac-owned links before serialization to avoid root-link
        # resolution attempts during to_dict().
        result.clear_links()
        payload: dict[str, Any] = result.to_dict(include_self_link=False)
        if time_dimension is None:
            # xstac was skipped — inject minimal cube:dimensions and cube:variables
            # so the map viewer can resolve the variable name and spatial axes.
            payload.setdefault("cube:dimensions", datacube._build_static_cube_dimensions(ds, x_dimension, y_dimension))
            payload.setdefault("cube:variables", datacube._build_cube_variables(ds))
        # Declare ordinal (non-spatial, non-temporal) axes — e.g. a day-of-year
        # climatology — that xstac/the static path would otherwise drop, so the map
        # viewer can offer a slider over them.
        ordinal_dims = datacube._build_ordinal_dimensions(ds, x_dimension, y_dimension, time_dimension)
        if ordinal_dims:
            payload.setdefault("cube:dimensions", {}).update(ordinal_dims)
        # After the ordinal dims, so the forecast axes replace the anonymous integer entry the
        # ordinal builder makes for `lead_time` and add the `reference_time` xstac cannot see.
        forecast_dims = datacube._build_forecast_dimensions(ds)
        if forecast_dims:
            payload.setdefault("cube:dimensions", {}).update(forecast_dims)
        # WGS84 spatial extent from the live store — consistent with cube:dimensions and
        # immune to a stale/native-CRS cached coverage record (see _wgs84_extent_from_store).
        extent_bbox = _wgs84_extent_from_store(ds, store_crs or "EPSG:4326", x_dimension, y_dimension)
        if extent_bbox is not None:
            payload.setdefault("extent", {}).setdefault("spatial", {})["bbox"] = [extent_bbox]
        if time_dimension is not None and datacube._lists_temporal_values(payload, time_dimension, period_type):
            datacube._add_temporal_values(payload, ds, time_dimension)
        payload.setdefault("assets", {}).setdefault("icechunk", {})["bands"] = datacube._store_bands(ds)
        _cache_xstac_collection_payload(cache_key, payload)
        return deepcopy(payload)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to derive STAC metadata from artifact '%s'", artifact.artifact_id)
        raise HTTPException(
            status_code=503,
            detail=f"Published Zarr store for artifact '{artifact.artifact_id}' is temporarily unavailable",
        ) from exc
    finally:
        ds.close()


def data_group(artifact: ArtifactRecord) -> dict[str, str]:
    """The `xarray:open_kwargs` that reach the artifact's data: its full-resolution level, for a pyramid.

    What every asset naming the store says, the STAC collection's and an openEO job result's. A
    503 when the store's root can't be read (`_zarr_media_type`).
    """
    return data_group_open_kwargs(_zarr_media_type(artifact))


def _zarr_media_type(artifact: ArtifactRecord) -> str:
    """The Zarr media type of the artifact's store, naming a pyramid only when there is one.

    Decides which group the `icechunk` asset tells xarray to open (`data_group_open_kwargs`).
    A store whose root can't be read is a 503, as for a store that can't be opened, so no
    collection describes a pyramid as flat.

    Cached because detection reads the store's root group, and this is called from the collection
    *template*, which is rebuilt on every request — so it sits outside the xstac payload cache.
    See :func:`_cache_by_artifact` for why the key is the artifact id.
    """
    cached = _zarr_media_type_cache.get(_written(artifact))
    if cached is not None:
        return cached
    try:
        store_path = _artifact_store_path(artifact)
    except HTTPException:
        return ZARR_V3_MEDIA_TYPE
    try:
        media_type = zarr_media_type(store_path)
    except Exception as exc:
        logger.exception("Failed to read the root group of artifact '%s'", artifact.artifact_id)
        raise HTTPException(
            status_code=503,
            detail=f"Published Zarr store for artifact '{artifact.artifact_id}' is temporarily unavailable",
        ) from exc
    _cache_by_artifact(_zarr_media_type_cache, _written(artifact), media_type)
    return media_type


def _written(artifact: ArtifactRecord) -> str:
    """What a cache of one store's metadata is keyed on: the record and when it was written.

    Not the store path, which a re-ingest reuses, and not the artifact id alone, which an
    overwrite or a store replacement keeps (`_upsert_artifact_record`) while the store changes.
    Each write gives the record a new `created_at`; a publication or rollback moves the published
    snapshot without one.
    """
    return f"{artifact.artifact_id}@{artifact.created_at.isoformat()}@{artifact.publication.snapshot_id}"


def _cache_by_artifact(cache: dict[str, _V], artifact_id: str, value: _V) -> None:
    """Store *value* under *artifact_id* (see `_written`), evicting the oldest entry past the size bound.

    Refreshing an existing key keeps its insertion position, so a frequently-rebuilt collection
    is not treated as newest and does not evict others.
    """
    if artifact_id in cache:
        cache[artifact_id] = value
        return
    if len(cache) >= ARTIFACT_CACHE_MAXSIZE:
        cache.pop(next(iter(cache)), None)
    cache[artifact_id] = value


def _cache_xstac_collection_payload(artifact_id: str, payload: dict[str, Any]) -> None:
    _cache_by_artifact(_xstac_collection_cache, artifact_id, deepcopy(payload))


def _clear_xstac_collection_cache() -> None:
    _xstac_collection_cache.clear()
    _zarr_media_type_cache.clear()


def _link_to_dict(link: pystac.Link) -> dict[str, Any]:
    target = link.target
    href = target if isinstance(target, str) else link.href
    payload = {"rel": link.rel, "href": str(href)}
    if link.media_type is not None:
        payload["type"] = link.media_type
    if link.title is not None:
        payload["title"] = link.title
    return payload


def _asset_to_dict(asset: pystac.Asset) -> dict[str, Any]:
    payload: dict[str, Any] = {"href": asset.href}
    if asset.media_type is not None:
        payload["type"] = asset.media_type
    if asset.title is not None:
        payload["title"] = asset.title
    if asset.description is not None:
        payload["description"] = asset.description
    if asset.roles is not None:
        payload["roles"] = asset.roles
    payload.update(asset.extra_fields)
    return payload


def _required_data_asset(template: pystac.Collection) -> pystac.Asset:
    asset = template.assets.get("icechunk")
    if asset is None:
        raise HTTPException(status_code=500, detail="STAC template is missing the required icechunk asset")
    return asset


def _artifact_store_path(artifact: ArtifactRecord) -> str:
    if artifact.path:
        return artifact.path
    if artifact.asset_paths:
        return artifact.asset_paths[0]
    raise HTTPException(
        status_code=500,
        detail=f"Published artifact '{artifact.artifact_id}' has no readable storage path metadata",
    )


def _keywords(artifact: ArtifactRecord, source_dataset: dict[str, Any]) -> list[str]:
    # `variable` is optional on the record since CLIM-1067, so it is only a keyword when the
    # artifact actually names one. Reached only for a raster, which normally does.
    keywords = [artifact.dataset_id, *([artifact.variable] if artifact.variable else [])]
    for key in ("source", "short_name"):
        value = source_dataset.get(key)
        if isinstance(value, str) and value:
            keywords.append(value)
    return list(dict.fromkeys([*keywords, *keywords_of(source_dataset)]))


def _open_published_store(artifact: ArtifactRecord) -> xr.Dataset:
    return open_icechunk_dataset(_artifact_store_path(artifact))


def _build_renders(artifact: ArtifactRecord, source_dataset: dict[str, Any]) -> dict[str, Any]:
    display = source_dataset.get("display")
    display = display if isinstance(display, dict) else {}
    colormap = display.get("colormap")
    # The colours themselves, keyed 0-255 across `rescale` as the render extension and titiler
    # read a custom colormap, so a client needs no colormap library that knows the name.
    render: dict[str, Any] = {
        "title": artifact.dataset_name,
        "assets": ["icechunk"],
        "colormap": {str(i): color for i, color in enumerate(colormap_stops(colormap))},
    }
    if isinstance(colormap, str):
        render["colormap_name"] = colormap
    # The one hint that needs data, so the only one left out without it: until a range is
    # declared or measured, the colormap and nodata still hold.
    value_range = display_range(display, artifact.statistics)
    if value_range is not None:
        render["rescale"] = [list(value_range)]
    nodata = display.get("nodata")
    if nodata is not None:
        render["nodata"] = float(nodata)
    # Units aren't duplicated here: they're published on the datacube-standard
    # ``cube:variables[<var>].unit``, which clients read instead.
    return {"default": render}
