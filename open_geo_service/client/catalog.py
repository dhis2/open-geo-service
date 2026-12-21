"""Walking a catalog for its datasets, and reading a collection with its files' addresses.

The same walk as the JavaScript library's `readCatalog`, so both list the same datasets.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

import httpx

from open_geo_service.client.assets import Kind, kind_of

# Reads the JSON document at a URL; raises httpx.HTTPStatusError when the server refuses.
GetJson = Callable[[str], Any]

# A catalog that names a kind, as Open Geo Service's `rasters`, `vectors` and `tables` catalogs do,
# gives it to every collection it lists, so they need not be read to be listed.
_CATALOG_KINDS: dict[str, Kind] = {"rasters": "raster", "vectors": "vector", "tables": "table"}


def catalog_url(address: str) -> str:
    """Where the catalog is: *address* itself when it names a JSON document, else ``stac/catalog.json`` under it."""
    if urlparse(address).path.endswith(".json"):
        return address
    return urljoin(address.rstrip("/") + "/", "stac/catalog.json")


def _collection_id(href: str) -> str:
    """A dataset's id: the folder its collection is written in (``.../<id>/collection.json``)."""
    segments = [segment for segment in urlparse(href).path.split("/") if segment]
    if segments and segments[-1] == "collection.json":
        segments.pop()
    return unquote(segments[-1]) if segments else ""


def _child_links(document: dict[str, Any], url: str) -> list[tuple[str, str | None]]:
    """The children of a catalog, each href resolved against the catalog that names it."""
    links = document.get("links")
    return [
        (urljoin(url, link["href"]), link.get("title"))
        for link in links or []
        if isinstance(link, dict) and link.get("rel") == "child" and link.get("href")
    ]


def read_catalog(get: GetJson, address: str) -> list[dict[str, Any]]:
    """Every dataset in the catalog at *address* and the catalogs under it: id, title, href and kind.

    A collection's kind is the one its catalog names, else read from its files; one that cannot
    be read, or holds nothing the client reads, is left out.
    """
    seen: set[str] = set()
    found: list[dict[str, Any]] = []

    def entry(href: str, title: str | None, kind: Kind) -> None:
        dataset_id = _collection_id(href)
        if dataset_id:
            found.append({"id": dataset_id, "title": title or dataset_id, "href": href, "kind": kind})

    def walk(url: str, document: dict[str, Any], named: Kind | None) -> None:
        kind: Kind | None = _CATALOG_KINDS.get(str(document.get("id", ""))) or named
        for href, title in _child_links(document, url):
            if href in seen:
                continue
            seen.add(href)
            is_collection = href.endswith("/collection.json")
            # A collection is named collection.json, so one in a kind's catalog is listed unread.
            if kind and is_collection:
                entry(href, title, kind)
                continue
            try:
                child = get(href)
            except (httpx.HTTPError, ValueError):
                if is_collection:
                    continue
                raise
            if not isinstance(child, dict):
                continue
            if child.get("type") != "Collection":
                walk(href, child, kind)
            elif child_kind := kind or kind_of(child):
                entry(href, title or child.get("title"), child_kind)

    root = catalog_url(address)
    seen.add(root)
    walk(root, get(root), None)
    return found


def with_absolute_hrefs(collection: dict[str, Any], url: str) -> dict[str, Any]:
    """A collection with its assets' and links' hrefs made absolute, against the URL it was read from."""

    def absolute(item: Any) -> Any:
        if isinstance(item, dict) and isinstance(item.get("href"), str):
            return {**item, "href": urljoin(url, item["href"])}
        return item

    assets = collection.get("assets") or {}
    return {
        **collection,
        "assets": {name: absolute(asset) for name, asset in assets.items()},
        "links": [absolute(link) for link in collection.get("links") or []],
    }
