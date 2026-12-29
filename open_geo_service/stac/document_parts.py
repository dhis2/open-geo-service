"""What every STAC document of the catalog shares.

The STAC version and extension URIs, its timestamps, the instance's name, and the links that
place a collection in the catalog: `self`, `root`, `parent`, `alternate`, its README and AGENTS.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pystac

from open_geo_service.shared.cf import template_attribution
from open_geo_service.stac import links as stac_links
from open_geo_service.storage import layout
from open_geo_service.storage.headers import MARKDOWN_MEDIA_TYPE

STAC_VERSION = "1.1.0"


CF_EXTENSION = "https://stac-extensions.github.io/cf/v1.0.0/schema.json"


DATACUBE_EXTENSION = "https://stac-extensions.github.io/datacube/v2.3.0/schema.json"

TABLE_EXTENSION = "https://stac-extensions.github.io/table/v1.4.0/schema.json"
"""The table extension, from v1.4.0 for `table:primary_key`."""


VECTOR_EXTENSION = "https://stac-extensions.github.io/vector/v0.1.0/schema.json"
"""For `vector:geometry_types`, which the table extension recommends on a geometry column."""


# v2.0.0, whose `proj:code` is the field written here; v1.1.0 named it `proj:epsg`.
PROJECTION_EXTENSION = "https://stac-extensions.github.io/projection/v2.0.0/schema.json"


RENDER_EXTENSION = "https://stac-extensions.github.io/render/v2.0.0/schema.json"


ZARR_EXTENSION = "https://stac-extensions.github.io/zarr/v1.1.0/schema.json"


WEB_MAP_LINKS_EXTENSION = "https://stac-extensions.github.io/web-map-links/v1.3.0/schema.json"


PROCESSING_EXTENSION = "https://stac-extensions.github.io/processing/v1.3.0/schema.json"


FILE_EXTENSION = "https://stac-extensions.github.io/file/v2.1.0/schema.json"


# For `version`, the release the stored data was read from, when its source has releases.
VERSION_EXTENSION = "https://stac-extensions.github.io/version/v1.2.0/schema.json"


# The versioned profile URI is Portolan's only conformance signal; it defines no fields of its own.
AUTHENTICATION_EXTENSION = "https://stac-extensions.github.io/authentication/v1.2.0/schema.json"


PORTOLAN_SCHEMA = "https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json"


SCIENTIFIC_EXTENSION = "https://stac-extensions.github.io/scientific/v1.0.0/schema.json"


def citation_fields(template: dict[str, Any] | None) -> dict[str, str]:
    """The Scientific extension's ``sci:citation``, from the template's ``attribution``.

    No ``sci:doi``: a DOI the attribution names is its source's data, not this collection's.
    """
    attribution = template_attribution(template)
    return {"sci:citation": attribution} if attribution else {}


DEFAULT_STAC_LICENSE = "various"


def _get_catalog_title() -> str:
    from open_geo_service import config as api_config

    return api_config.get_name()


def _get_catalog_id() -> str:
    from open_geo_service import config as api_config

    return api_config.get_id()


THUMBNAIL_DESCRIPTION = "A small preview image of the data, for listings and search results."


def _stac_datetime(value: datetime) -> str:
    """An instant as STAC writes it: RFC 3339, with `Z` for UTC."""
    return value.isoformat().replace("+00:00", "Z")


def _add_structural_links(
    collection: pystac.Collection, kind: layout.Kind, dataset_id: str, where: stac_links.Links
) -> None:
    """Replace the collection's links with `self`, `root` and its sub-catalog as `parent`."""
    collection.clear_links()
    # Through `set_self_href`, not `add_link`: pystac emits the self link from that attribute,
    # and a rel="self" link added by hand is dropped by `to_dict`. STAC Browser navigates by it.
    collection.set_self_href(where.self_link(stac_links.collection(kind, dataset_id)))
    collection.add_link(
        pystac.Link(rel="root", target=where.document(stac_links.CATALOG), media_type="application/json")
    )
    collection.add_link(
        pystac.Link(rel="parent", target=where.document(stac_links.subcatalog(kind)), media_type="application/json")
    )


def _add_alternate(collection: pystac.Collection, href: str | None, title: str) -> None:
    """An `alternate` link to the dataset's detail on the instance, where the document can name it."""
    if href is not None:
        collection.add_link(pystac.Link(rel="alternate", target=href, media_type="application/json", title=title))


def _thumbnail_key(kind: layout.Kind, dataset_id: str) -> str:
    return f"{layout.dataset_key(kind, dataset_id)}/thumbnail.png"


def _document_links() -> list[dict[str, str]]:
    """A collection's `README.md` and `AGENTS.md`, relative so they resolve beside its document."""
    return [
        {"rel": rel, "href": f"./{name}", "type": MARKDOWN_MEDIA_TYPE, "title": title}
        for rel, name, title in (("describedby", "README.md", "README"), ("agents", "AGENTS.md", "Guide for agents"))
    ]
