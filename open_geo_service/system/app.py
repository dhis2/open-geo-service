"""The web interface: a React app on the public API, under `/app/`.

The app's pages are at `/app/...` (`/app/datasets/x`), and the app reads the API (`GET /datasets/x`)
as any client would; an API route answers JSON only. The app's source is in `app/`;
`make build-app` builds it into `open_geo_service/app/`, and the Docker image and the published
package build it there too. Without a build the API is unaffected and the app's addresses say how
to build it. With `app: false` in the instance config, every address of the app answers 404
(`require_app`). See docs/reference/web-app.md.
"""

from __future__ import annotations

import html
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from starlette.staticfiles import StaticFiles

from open_geo_service import config as api_config
from open_geo_service.shared.negotiation import wants_json
from open_geo_service.shared.urls import mount_prefix

APP_DIR = Path(__file__).parent.parent / "app"

APP_PATH = "/app"
"""Where the app's pages are, relative to the mount: a dataset's page is `{APP_PATH}/datasets/{id}`."""


def require_app() -> None:
    """Answer 404 for an address that belongs to the web app when the instance serves none."""
    if not api_config.is_app_enabled():
        raise HTTPException(status_code=404)


def opens_app(request: Request) -> bool:
    """Whether the instance's address (`/`) sends this request to the web app: a browser, if there is one."""
    return api_config.is_app_enabled() and not wants_json(request)


router = APIRouter(include_in_schema=False, dependencies=[Depends(require_app)])
_files = StaticFiles(directory=APP_DIR, check_dir=False)

NOT_BUILT = "The web app is not built. Run `make build-app`, or use the Docker image, which builds it."


@router.get(APP_PATH)
def app_root(request: Request) -> RedirectResponse:
    """Send the app's address without its trailing slash to the one with it, where its files resolve."""
    return RedirectResponse(f"{mount_prefix(request)}{APP_PATH}/", status_code=307)


@router.get(APP_PATH + "/{file_path:path}")
async def app_file(file_path: str, request: Request) -> Response:
    """One of the app's files, or its page for any other address under `/app/`.

    The build's files are in `assets/` or at the top (`licenses.md`), where no page is, so a missing
    one is a 404. Below a page's first segment any name is a page, dotted ids (`workflows/rain.v2`)
    included.
    """
    top_level_file = "/" not in file_path and "." in file_path and file_path != "index.html"
    if file_path.startswith("assets/") or top_level_file:
        return await _files.get_response(file_path, request.scope)
    return _page(request)


def _page(request: Request) -> Response:
    """The app's page, which shows the page its address names. Without a build, says how to make one."""
    if not (APP_DIR / "index.html").is_file():
        return PlainTextResponse(NOT_BUILT, status_code=503)
    mount = html.escape(mount_prefix(request), quote=True)
    # The build refers to its files by relative paths; the `<base>` makes them resolve from any of
    # the app's addresses. The router's base is where the pages start.
    tags = (
        f'<base href="{mount}{APP_PATH}/">'
        f'<meta name="geoservice-mount" content="{mount}">'
        f'<meta name="geoservice-app-base" content="{mount}{APP_PATH}">'
    )
    page = (APP_DIR / "index.html").read_text(encoding="utf-8").replace("<head>", f"<head>{tags}", 1)
    return HTMLResponse(page, headers={"Cache-Control": "no-cache"})
