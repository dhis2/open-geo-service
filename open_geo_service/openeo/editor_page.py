"""The openEO Web Editor, served from the instance at `/openeo/`, connected to it.

The editor's files are a pinned build made by `openeo-editor/build.mjs` (`make build-openeo-editor`),
which the Docker image and the published package include; without one, `/openeo/` says how to
build it and the API is unaffected. The one file built per request is `instance.js`, which gives
the editor this instance's address, name and extent, and whether its person is signed in
(docs/security/authentication.md#the-web-interface).
"""

from __future__ import annotations

import html
import json
import math
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse, RedirectResponse, Response
from starlette.staticfiles import StaticFiles

from open_geo_service import config as api_config
from open_geo_service.auth.middleware import principal_of
from open_geo_service.auth.tokens import ANONYMOUS, access_settings, authentication_on
from open_geo_service.extents.services import get_extent
from open_geo_service.shared.urls import absolute_base, mount_prefix
from open_geo_service.system.app import require_app

EDITOR_DIR = Path(__file__).parent / "editor"

# Part of the web interface: it signs in through the app's sign-in, so `app: false` turns it off too.
router = APIRouter(include_in_schema=False, dependencies=[Depends(require_app)])
_files = StaticFiles(directory=EDITOR_DIR, check_dir=False)

NOT_BUILT = "The openEO editor is not built. Run `make build-openeo-editor`, or use the Docker image, which builds it."


@router.get("/openeo")
def editor_root(request: Request) -> RedirectResponse:
    """Send the editor's address without its trailing slash to the one with it.

    The editor loads its files by relative paths, which resolve under `/openeo/` only.
    """
    query = f"?{request.url.query}" if request.url.query else ""
    return RedirectResponse(f"{mount_prefix(request)}/openeo/{query}", status_code=307)


@router.get("/openeo/instance.js")
def editor_instance_settings(request: Request) -> Response:
    """The editor's settings for this instance, read by its config.js before it starts.

    The header shows the instance's name, as its other pages do. The editor never shows its own
    sign-in: a person signed in to the web interface is signed in to the editor through their
    session, anyone else opens it as a guest and signs in on the instance's
    sign-in page (geoservice.js), and with authentication off there is no one to sign in.
    """
    base = absolute_base(request)
    name = api_config.get_name()
    settings: dict[str, object] = {
        "serverUrl": base,
        "skipLogin": True,
        "authentication": authentication_on(),
        "appName": name,
        # The editor renders it as HTML.
        "loginMessage": html.escape(f"Processing runs on {name}, at {base}."),
    }
    extent = get_extent()
    # The extent is for those who may read the instance, as at `/extent`.
    readable = not access_settings().require_for_read or principal_of(request) is not ANONYMOUS
    if extent is not None and readable:
        xmin, ymin, xmax, ymax = (float(value) for value in extent["bbox"])
        settings["mapLocation"] = [(ymin + ymax) / 2, (xmin + xmax) / 2]
        settings["mapZoom"] = _zoom_to_show(max(xmax - xmin, ymax - ymin))
    # Signed in, the editor sends `Bearer session//`, which the session cookie stands behind. With
    # authentication off every request runs as the open principal, and the editor only needs to
    # count itself signed in to show jobs and stored process graphs.
    settings["signedIn"] = not authentication_on() or principal_of(request) is not ANONYMOUS
    body = f"window.geoserviceEditor = {json.dumps(settings)};\n"
    return Response(body, media_type="text/javascript", headers={"Cache-Control": "no-store"})


@router.get("/openeo/{file_path:path}")
async def editor_file(file_path: str, request: Request) -> Response:
    """One of the editor's files, or its page at the editor's own address; 404 for anything else."""
    if not (EDITOR_DIR / "index.html").is_file():
        return PlainTextResponse(NOT_BUILT, status_code=503)
    return await _files.get_response(file_path or "index.html", request.scope)


def _zoom_to_show(span_degrees: float) -> int:
    """The web map zoom level at which a span of this many degrees fills most of the view."""
    if span_degrees <= 0:
        return 10
    return max(1, min(12, math.floor(math.log2(360 / span_degrees))))
