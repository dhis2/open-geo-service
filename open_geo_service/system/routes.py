"""Root API endpoints."""

import importlib.resources
import sys
import urllib.parse
from importlib.metadata import version as _pkg_version

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.responses import RedirectResponse

from open_geo_service import config as api_config
from open_geo_service.openeo.schemas import OpenEOCapabilities
from open_geo_service.shared.negotiation import wants_json
from open_geo_service.shared.urls import absolute_base, mount_prefix

from .app import APP_PATH
from .schemas import AppInfo, HealthStatus, Status
from .templates import render_maps

router = APIRouter()


@router.get(
    "/",
    response_class=Response,
    responses={
        200: {"model": OpenEOCapabilities, "description": "openEO capabilities"},
        307: {"description": "A browser is sent to the web interface at `/app/`."},
    },
)
def read_index(request: Request) -> Response:
    """Return openEO capabilities; a browser is sent to the web interface instead.

    The one address that answers a browser differently: the instance's address opens its web
    interface. Every other API route answers JSON only.
    """
    if not wants_json(request):
        return RedirectResponse(f"{mount_prefix(request)}{APP_PATH}/", status_code=307)
    from open_geo_service.openeo.capabilities import build_capabilities

    # openEO capabilities are consumed by other processes, so their links must be absolute
    # and must name the public origin.
    caps = build_capabilities(absolute_base(request))
    return JSONResponse(caps.model_dump())


@router.get("/map", response_class=HTMLResponse, include_in_schema=False)
def maps(request: Request) -> HTMLResponse:
    """Return the interactive map viewer."""
    return HTMLResponse(render_maps(mount_prefix(request)))


@router.get("/map/{module}.js", include_in_schema=False)
def map_module(module: str) -> Response:
    """Return one of the map viewer's JavaScript modules (`open_geo_service/static/map/`).

    Revalidated on every load, so a page never runs a module from before an upgrade.
    """
    resource = importlib.resources.files("open_geo_service") / "static" / "map" / f"{module}.js"
    if not module.replace("_", "").isalnum() or not resource.is_file():
        raise HTTPException(status_code=404, detail=f"No map module '{module}'")
    return Response(
        resource.read_text(encoding="utf-8"),
        media_type="text/javascript",
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/openeo", response_class=HTMLResponse, include_in_schema=False)
def openeo_editor(request: Request) -> RedirectResponse:
    """Redirect to the openEO Web Editor pre-connected to this backend."""
    base = absolute_base(request)
    params = urllib.parse.urlencode({"server": base, "server-title": api_config.get_name()})
    return RedirectResponse(f"https://editor.openeo.org/?{params}", status_code=302)


@router.get("/health")
def health() -> HealthStatus:
    """Return health status for container health checks."""
    return HealthStatus(status=Status.HEALTHY)


@router.get("/info")
def info() -> AppInfo:
    """Return application version and environment info."""
    return AppInfo(
        app_version=_pkg_version("open-geo-service"),
        python_version=sys.version,
        uvicorn_version=_pkg_version("uvicorn"),
        read_only=api_config.is_read_only(),
    )
