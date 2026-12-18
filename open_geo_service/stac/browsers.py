"""Links that open a dataset's STAC collection in a public STAC browser."""

from __future__ import annotations

from open_geo_service.shared.urls import configured_base, configured_public_root
from open_geo_service.storage import layout

PORTOLAN_BROWSER = "https://browser.portolan-sdi.org/"


def portolan_browser_url(kind: layout.Kind, dataset_id: str) -> str | None:
    """Where Portolan Browser opens the dataset's collection, or None when it could not read it.

    Portolan Browser is a public site that reads the collection from the visitor's browser, so
    the dataset must be one anyone may read, at the bucket's public URL or at the instance's public
    address (`GEOSERVICE_BASE_URL`); without either, the collection has no address it can reach.
    """
    from open_geo_service.stac import bucket_reads
    from open_geo_service.stac.services import collection_path

    if not bucket_reads.readable_by_anyone(dataset_id):
        return None
    url = bucket_reads.collection_url(kind, dataset_id)
    if url is None and configured_base():
        url = configured_public_root() + collection_path(kind, dataset_id)
    if url is None:
        return None
    # Portolan Browser reads `external/<host>/<path>` as https, and takes any other scheme first.
    scheme, _, rest = url.partition("://")
    return f"{PORTOLAN_BROWSER}#/external/{rest if scheme == 'https' else f'{scheme}:/{rest}'}"
