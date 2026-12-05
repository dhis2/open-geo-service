"""The one table that gives every method and path the application serves a tier.

A route the application serves that the table does not list gets the operator tier, and
`tests/test_authentication.py` fails until it is listed. A path no route serves is left to the
application, which answers 404. HEAD is decided as GET.

With `authentication.require_for_read`, every public route outside `UNGATED` needs the authenticated
tier. The table's tiers stay as listed, since a reader's refusals (`reader.py`) read them.
"""

from __future__ import annotations

import re

from starlette.routing import compile_path

from open_geo_service.auth.tokens import Tier

ROUTE_TABLE: dict[Tier, frozenset[str]] = {
    Tier.PUBLIC: frozenset(
        {
            # The web app, the old map address that redirects to it, and the API reference
            "GET /",
            "GET /app",
            "GET /app/{file_path:path}",
            "GET /automation",
            "GET /automation/graph",
            "GET /docs",
            "GET /docs/oauth2-redirect",
            "GET /map",
            "GET /openapi.json",
            "GET /openeo",
            "GET /openeo/instance.js",
            "GET /openeo/{file_path:path}",
            "GET /redoc",
            # Instance and openEO discovery
            "GET /.well-known/openeo",
            "GET /credentials/basic",
            "GET /credentials/oidc",
            "GET /file_formats",
            "GET /health",
            "GET /ready",
            "GET /account",
            "GET /info",
            "GET /me",
            "GET /service_types",
            # Web interface sign-in; the middleware checks the posts come from this instance's pages
            "GET /sign-in",
            "GET /sign-in/oidc/{provider_id}",
            "GET /sign-in/oidc/{provider_id}/callback",
            "POST /sign-in",
            "POST /sign-out",
            # Catalogue and data reads
            "GET /collections",
            "GET /collections/{collection_id}",
            "GET /data-sources",
            "GET /data-sources/{dataset_id}",
            "GET /datasets",
            "GET /datasets/{dataset_id}",
            "GET /datasets/{dataset_id}/thumbnail.png",
            "GET /extent",
            "GET /features",
            "GET /features/{collection_id}",
            "GET /features/{collection_id}/data.parquet",
            "GET /features/{collection_id}/data.pmtiles",
            "GET /features/{collection_id}/styles/default.json",
            "GET /icechunk/{dataset_id}/{file_path:path}",
            "GET /stac/{path:path}",
            "GET /tables/{dataset_id}/data.parquet",
            "GET /tables/{dataset_id}/rows",
            "GET /processes",
            "GET /processes/{process_id}",
            "GET /process_graphs",
            "GET /process_graphs/{process_graph_id}",
            # Status of operator work, readable as the pages show it
            "GET /ingestions",
            "GET /ingestions/{ingestion_id}",
            "GET /ingestions/jobs/{job_id}",
            "GET /pipelines",
            "GET /pipelines/workflows",
            "GET /pipelines/destinations",
            "GET /pipelines/{pipeline_id}",
            "GET /pipelines/{pipeline_id}/runs",
            "GET /pipelines/{pipeline_id}/runs/{run_id}",
            "GET /schedules",
            "GET /schedules/sync/{dataset_id}",
            "GET /sync/{dataset_id}/plan",
            # MCP sends every message, a read as much as anything else, as a POST. Its tools
            # reach the rest of the API in-process, through the access middleware, so a tool can
            # do no more than the caller could do directly (CLIM-851).
            "GET /mcp",
            "POST /mcp",
            "DELETE /mcp",
        }
    ),
    Tier.AUTHENTICATED: frozenset(
        {
            "POST /result",
            "GET /jobs",
            "POST /jobs",
            "GET /jobs/{job_id}",
            "PATCH /jobs/{job_id}",
            "DELETE /jobs/{job_id}",
            "GET /jobs/{job_id}/results",
            "POST /jobs/{job_id}/results",
            "DELETE /jobs/{job_id}/results",
            "GET /jobs/{job_id}/logs",
            "GET /jobs/{job_id}/results/{filename}",
            "GET /jobs/{job_id}/results/result.geojson",
            "GET /jobs/{job_id}/results/result.zarr/{zarr_path:path}",
            "PUT /process_graphs/{process_graph_id}",
            "DELETE /process_graphs/{process_graph_id}",
        }
    ),
    Tier.OPERATOR: frozenset(
        {
            "POST /ingestions",
            "DELETE /ingestions/jobs/{job_id}",
            "POST /sync/{dataset_id}",
            "POST /features/{collection_id}/refresh",
            "GET /datasets/{dataset_id}/access",
            "PUT /datasets/{dataset_id}/access",
            "POST /exports/{export_id}",
            "GET /exports/{export_id}/jobs/{delivery_job_id}",
            "POST /schedules/sync",
            "PUT /schedules/sync/{dataset_id}",
            "DELETE /schedules/sync/{dataset_id}",
            "POST /schedules/sync/{dataset_id}/pause",
            "POST /schedules/sync/{dataset_id}/resume",
            "POST /pipelines",
            "PUT /pipelines/{pipeline_id}",
            "DELETE /pipelines/{pipeline_id}",
            "POST /pipelines/{pipeline_id}/validate",
            "POST /pipelines/{pipeline_id}/dry-run",
            "POST /pipelines/{pipeline_id}/mode/{mode}",
            "POST /pipelines/{pipeline_id}/runs",
            "POST /pipelines/{pipeline_id}/runs/{run_id}/acknowledge",
            "POST /pipelines/{pipeline_id}/runs/{run_id}/deliver",
            "POST /pipelines/{pipeline_id}/runs/{run_id}/redeliver",
            "POST /pipelines/{pipeline_id}/runs/{run_id}/retry",
            "POST /pipelines/lookups/{plugin_id}/{lookup}",
        }
    ),
}


# Public even with reads gated: what a client needs to find out how to sign in, and the sign-in
# itself. A public route added later is gated by default.
UNGATED: frozenset[str] = frozenset(
    {
        # `GET /` is openEO capabilities for a client; for a browser it is the landing page, which
        # lists the catalogue, so `gated` decides it by what the request asks for.
        "GET /",
        "GET /.well-known/openeo",
        "GET /account",
        "GET /credentials/basic",
        "GET /credentials/oidc",
        "GET /docs",
        "GET /docs/oauth2-redirect",
        "GET /file_formats",
        "GET /health",
        "GET /me",
        "GET /ready",
        # The openEO editor: a guest may open it; signed-in people get their credential from instance.js.
        "GET /openeo",
        "GET /openeo/instance.js",
        "GET /openeo/{file_path:path}",
        "GET /openapi.json",
        "GET /redoc",
        "GET /service_types",
        "GET /sign-in",
        "GET /sign-in/oidc/{provider_id}",
        "GET /sign-in/oidc/{provider_id}/callback",
        "POST /sign-in",
        "POST /sign-out",
    }
)


# openEO API routes that answer for the caller, where the session cookie is no credential: an
# openEO client, the editor at /openeo among them, signs in with a bearer token. Code served on
# the instance's own address sends the cookie with every request, so without this the editor
# would act as whoever is signed in to the web interface. The routes the web interface reads
# with the cookie, such as /collections for the map viewer, are not listed, and neither are the
# reads of `COOKIE_READS`.
COOKIELESS: frozenset[str] = frozenset(
    {
        "/me",
        "/result",
        "/jobs",
        "/jobs/{path:path}",
        "/process_graphs",
        "/process_graphs/{path:path}",
    }
)


def _compile() -> list[tuple[str, re.Pattern[str], Tier]]:
    entries: list[tuple[str, re.Pattern[str], Tier]] = []
    for tier, routes in ROUTE_TABLE.items():
        for route in routes:
            method, path = route.split(" ", 1)
            entries.append((method, compile_path(path)[0], tier))
    return entries


_ENTRIES = _compile()
# Reads on a `COOKIELESS` path that the web interface makes with the cookie: its Workflows and
# Overview pages list the workflows, the signed-in person's own among them. Storing or removing
# one still needs a bearer token.
COOKIE_READS: frozenset[str] = frozenset({"GET /process_graphs", "GET /process_graphs/{path:path}"})

_COOKIELESS = [compile_path(path)[0] for path in COOKIELESS]
_COOKIE_READS = [(route.split(" ", 1)[0], compile_path(route.split(" ", 1)[1])[0]) for route in COOKIE_READS]
_UNGATED = [(route.split(" ", 1)[0], compile_path(route.split(" ", 1)[1])[0]) for route in UNGATED]


def listed_tier(method: str, path: str) -> Tier | None:
    """The tier the table gives a method and a path as the app's routes see it; None when unlisted.

    Where two templates match, as `/pipelines/workflows` and `/pipelines/{pipeline_id}` do, the higher
    tier wins.
    """
    method = "GET" if method.upper() == "HEAD" else method.upper()
    # The path as requested first: `/icechunk/{id}/` is a route of its own, a store's root with an
    # empty file path, which the path without its slash does not match.
    for candidate in dict.fromkeys((path, path.rstrip("/") or "/")):
        tiers = [tier for verb, pattern, tier in _ENTRIES if verb == method and pattern.match(candidate)]
        if tiers:
            return max(tiers)
    return None


def route_tier(method: str, path: str) -> Tier:
    """The tier a request needs: the listed one, or the operator tier for an unlisted route."""
    tier = listed_tier(method, path)
    return Tier.OPERATOR if tier is None else tier


def gated(method: str, path: str, *, page: bool) -> bool:
    """Whether a public route needs the authenticated tier once reads are gated.

    *page* says the request asks for HTML, which makes `GET /` the landing page rather than
    openEO capabilities.
    """
    method = "GET" if method.upper() == "HEAD" else method.upper()
    path = path.rstrip("/") or "/"
    if (method, path) == ("GET", "/"):
        return page
    return not any(verb == method and pattern.match(path) for verb, pattern in _UNGATED)


def reads_cookie(method: str, path: str) -> bool:
    """Whether the session cookie identifies the caller of this request; see `COOKIELESS`."""
    if any(verb == method and pattern.match(path) for verb, pattern in _COOKIE_READS):
        return True
    return not any(pattern.match(path) for pattern in _COOKIELESS)
