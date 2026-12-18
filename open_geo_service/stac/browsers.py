"""Links that open a dataset's STAC collection in a public STAC browser."""

from __future__ import annotations

import urllib.parse

from open_geo_service.shared.urls import configured_base, configured_public_root
from open_geo_service.storage import layout

PORTOLAN_BROWSER = "https://browser.portolan-sdi.org/"
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})


def portolan_browser_url(kind: layout.Kind, dataset_id: str) -> str | None:
    """Where Portolan Browser opens the dataset's collection, or None when it could not read it.

    Portolan Browser is a public site that reads the collection from the visitor's browser, so
    the dataset must be one anyone may read, at the bucket's public URL or at the instance's public
    address (`GEOSERVICE_BASE_URL`), over https unless the instance runs on the visitor's machine;
    without such an address, the collection has none Portolan Browser can reach.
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
    parts = urllib.parse.urlsplit(url)
    rest = parts.netloc + parts.path
    if parts.scheme == "https":
        return f"{PORTOLAN_BROWSER}#/external/{rest}"
    # The browser blocks an https page's reads over http, except from the visitor's own machine.
    if parts.hostname in _LOOPBACK:
        return f"{PORTOLAN_BROWSER}#/external/{parts.scheme}:/{rest}"
    return None
