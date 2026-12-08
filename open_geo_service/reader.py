"""What a reader server (``role: reader``) refuses: every route above the public tier but one.

A reader serves a data folder that the instance's writer writes, so it cannot ingest, sync,
schedule, run pipelines, store workflows or keep batch jobs. The access middleware refuses those
routes with 503 after the caller's tier has been checked, so a caller learns first whether they
may make the change at all, and then that this server is not the one to ask. The decision is read
from the route table (`auth/route_table.py`), so a route the table adds is closed here too.

``POST /result`` stays open. It is a POST only because the process graph travels in the request
body, and it cannot publish a dataset: the synchronous handler rejects ZARR output
(``openeo/routes.py``). Who may call it is the route table's business, as for any route.
"""

from __future__ import annotations

from typing import Any

from open_geo_service.auth.route_table import route_tier
from open_geo_service.auth.tokens import Tier

MESSAGE = (
    "This server is a reader of data another GeoService process writes: {method} {path} is not "
    "available here. Data can be browsed via /collections, /stac/catalog.json, /icechunk and /datasets, "
    "and process graphs can be executed synchronously via POST /result."
)


def refuses(method: str, path: str) -> bool:
    """Return True when a reader refuses this request.

    A pure function of the request line, so the capabilities document and the API page can
    leave out what a reader will refuse.
    """
    method = method.upper()
    # A refused preflight surfaces in the browser as an opaque CORS failure instead of the refusal.
    if method == "OPTIONS":
        return False
    if method == "POST" and (path.rstrip("/") or "/") == "/result":
        return False
    return route_tier(method, path) > Tier.PUBLIC


CLOSED_MARK = "x-closed-on-reader"


def mark_closed_operations(schema: dict[str, Any]) -> dict[str, Any]:
    """Mark each OpenAPI operation `refuses` closes with `x-closed-on-reader: true`.

    Marked whatever the server's role, so the document is the same everywhere; a client reads
    `role` from `GET /info` to know whether the marks apply (the web app's API page).
    """
    for path, operations in schema.get("paths", {}).items():
        for method, operation in operations.items():
            if isinstance(operation, dict) and refuses(method, path):
                operation[CLOSED_MARK] = True
    return schema
