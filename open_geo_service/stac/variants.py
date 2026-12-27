"""The `related` links between the collections of a raster and its variants (`data_registry.variants`)."""

from __future__ import annotations

from open_geo_service.data_registry.services import datasets as registry_datasets
from open_geo_service.data_registry.variants import main_of
from open_geo_service.ingestions import services as ingestion_services
from open_geo_service.stac import links as stac_links
from open_geo_service.storage import layout


def variant_links(dataset_id: str, where: stac_links.Links) -> list[dict[str, str]]:
    """A `related` link to each other published raster of *dataset_id*'s group.

    Every collection of a group links all the others, so a client reaches the whole group from any
    of them. The catalog is rewritten from the records on each publish, so a variant published
    later is linked from the collections published before it.
    """
    # One read of the templates per collection: each lookup through `get_dataset` reads them all.
    template_of = {template["id"]: template for template in registry_datasets.list_datasets()}.get
    main = main_of(dataset_id, template_of)
    links: list[dict[str, str]] = []
    for other_id, other in sorted(ingestion_services.stac_eligible_artifacts_by_dataset().items()):
        kind = layout.kind_of(other.format)
        if other_id != dataset_id and kind == layout.Kind.RASTER and main_of(other_id, template_of) == main:
            href = where.document(stac_links.collection(kind, other_id))
            links.append({"rel": "related", "href": href, "type": "application/json", "title": other.dataset_name})
    return links
