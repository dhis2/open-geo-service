"""Root API endpoints."""

import sys
import urllib.parse
from importlib.metadata import version as _pkg_version

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.responses import RedirectResponse

from open_geo_service import config as api_config
from open_geo_service.ingestions import access
from open_geo_service.openeo.schemas import OpenEOCapabilities
from open_geo_service.shared.urls import absolute_base, mount_prefix

from .app import APP_PATH, opens_app, require_app
from .schemas import AppInfo, HealthStatus, Status

router = APIRouter()


@router.get(
    "/",
    response_class=Response,
    responses={
        200: {"model": OpenEOCapabilities, "description": "openEO capabilities"},
        307: {"description": "A browser is sent to the web interface at `/app/`, if the instance serves it."},
    },
)
def read_index(request: Request) -> Response:
    """Return openEO capabilities; a browser is sent to the web interface instead.

    The one address that answers a browser differently: the instance's address opens its web
    interface. Every other API route answers JSON only.
    """
    if opens_app(request):
        return RedirectResponse(f"{mount_prefix(request)}{APP_PATH}/", status_code=307)
    from open_geo_service.openeo.capabilities import build_capabilities

    # openEO capabilities are consumed by other processes, so their links must be absolute
    # and must name the public origin.
    caps = build_capabilities(absolute_base(request))
    return JSONResponse(caps.model_dump())


@router.get("/map", include_in_schema=False, dependencies=[Depends(require_app)])
def maps(request: Request) -> RedirectResponse:
    """Send the map viewer's former address, and its `?dataset=`, to the web interface's map."""
    query = f"?{request.url.query}" if request.url.query else ""
    return RedirectResponse(f"{mount_prefix(request)}{APP_PATH}/map{query}", status_code=307)


@router.get("/openeo", response_class=HTMLResponse, include_in_schema=False)
def openeo_editor(request: Request) -> RedirectResponse:
    """Redirect to the openEO Web Editor pre-connected to this backend."""
    base = absolute_base(request)
    params = urllib.parse.urlencode({"server": base, "server-title": api_config.get_name()})
    return RedirectResponse(f"https://editor.openeo.org/?{params}", status_code=302)


@router.get("/health")
def health() -> HealthStatus:
    """Say the process answers, for a liveness check; `/ready` says whether it can serve."""
    return HealthStatus(status=Status.HEALTHY)


@router.get("/ready", responses={503: {"description": "This server cannot serve datasets yet; the reason."}})
def ready() -> HealthStatus:
    """Say whether this server can serve datasets, for a readiness check and the container's.

    503 with the reason while it cannot read the state database, as on a reader started before
    the writer has created it, or cannot enforce the stored restrictions, with no token or OIDC
    provider configured.
    """
    access.restricted_datasets()
    return HealthStatus(status=Status.HEALTHY)


@router.get("/info")
def info() -> AppInfo:
    """Return application version and environment info."""
    return AppInfo(
        app_version=_pkg_version("open-geo-service"),
        python_version=sys.version,
        uvicorn_version=_pkg_version("uvicorn"),
        role="reader" if api_config.is_reader() else "writer",
    )
