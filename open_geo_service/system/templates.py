"""The pages the server still renders itself: the map viewer and the sign-in page.

Every other page is the web app's (system/app.py). Both pages share the app's frame: the
header and the rail of sections, drawn here from the same list.
"""

import functools
import importlib.resources
import logging
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version
from typing import Any, cast

import jinja2
from markupsafe import Markup

from open_geo_service import config as api_config
from open_geo_service.auth.middleware import current_viewer
from open_geo_service.auth.tokens import Tier, access_settings, authentication_on
from open_geo_service.system.app import APP_PATH

_env = jinja2.Environment(autoescape=True)


_cache: dict[str, jinja2.Template] = {}

_log = logging.getLogger(__name__)

try:
    app_version = _pkg_version("open-geo-service")
except PackageNotFoundError:
    app_version = "unknown"


def get_template(name: str) -> jinja2.Template:
    """Load and cache a Jinja2 template from the bundled templates/ directory."""
    if name not in _cache:
        resource = importlib.resources.files("open_geo_service") / "templates" / name
        _cache[name] = _env.from_string(resource.read_text(encoding="utf-8"))
    return _cache[name]


@functools.lru_cache(maxsize=4)
def _read_asset(name: str) -> str:
    resource = importlib.resources.files("open_geo_service") / "templates" / name
    return resource.read_text(encoding="utf-8")


# The instance mark: a climate over a globe. Monochrome in `currentColor` so it takes the header
# bar's white, with the sun in the DHIS2 yellow400 token; sized for the 48px bar, and legible at
# that size because it is three shapes. Inlined into the page rather than linked, so it costs no
# request and works offline — the rationale lives here rather than in the file, because an XML
# comment in the file would be served to every viewer.
LOGO = Markup(_read_asset("geoservice_logo.svg"))

_NAV_ITEMS = (
    ("overview", "Overview", f"{APP_PATH}/"),
    ("datasets", "Datasets", f"{APP_PATH}/datasets"),
    ("data-sources", "Data sources", f"{APP_PATH}/data-sources"),
    ("automation", "Pipelines", f"{APP_PATH}/pipelines"),
    ("workflows", "Workflows", f"{APP_PATH}/workflows"),
    ("processes", "Processes", f"{APP_PATH}/processes"),
    ("map", "Map viewer", "/map"),
    ("api", "API", f"{APP_PATH}/api"),
    ("openeo", "openEO editor", "/openeo/"),
)

# Set apart by a gap: the only entry that is an application of its own rather than a page.
_NAV_GAP_BEFORE = frozenset({"openeo"})

# The openEO Web Editor fills the window with its own interface, so it opens in a new tab.
_EXTERNAL_NAV_ITEMS = frozenset({"openeo"})


def page_nav(mount: str, current: str) -> Markup:
    """The left navigation for pages outside the landing page, with *current* marked.

    The landing page renders its own, because its links switch areas in place rather than
    navigate.
    """
    items = Markup("").join(
        Markup('<li{}><a href="{}{}"{}{}>{}</a></li>').format(
            Markup(' class="gap"') if key in _NAV_GAP_BEFORE else "",
            mount,
            path,
            Markup(' aria-current="page"') if key == current else "",
            Markup(' target="_blank" rel="noopener"') if key in _EXTERNAL_NAV_ITEMS else "",
            label,
        )
        for key, label, path in _NAV_ITEMS
    )
    return Markup('<nav class="rail" aria-label="Sections"><ul>{}</ul></nav>').format(items)


def account(mount: str) -> Markup:
    """The header's sign-in link, or who is signed in and a sign-out button; empty with authentication off."""
    if not authentication_on():
        return Markup("")
    viewer = current_viewer()
    if viewer.tier is Tier.PUBLIC:
        return Markup('<div class="account"><a href="{}/sign-in">Sign in</a></div>').format(mount)
    return Markup(
        '<form class="account" method="post" action="{}/sign-out">'
        '<span>{}</span><button type="submit">Sign out</button></form>'
    ).format(mount, viewer.label)


# Jinja types its globals as its own defaults, so a function of ours needs the cast.
cast(dict[str, Any], _env.globals)["account"] = account


SIGN_IN_NEEDS_HTTPS = "Sign-in needs HTTPS, so the token is not sent in clear. Open this instance over https://."


def render_sign_in_page(mount: str, *, next_path: str, error: str | None = None, form: bool = True) -> str:
    """Render the sign-in page: a button per OIDC provider and the token form; without *form*, only *error*."""
    settings = access_settings()
    return get_template("sign_in_page.html").render(
        providers=settings.providers,
        tokens=bool(settings.tokens),
        mount=mount,
        name=api_config.get_name(),
        logo=LOGO,
        styles=_read_asset("geoservice_ui.css"),
        nav=page_nav(mount, ""),
        next_path=next_path,
        error=error,
        form=form,
        needs_https=SIGN_IN_NEEDS_HTTPS,
    )


def render_maps(mount: str) -> str:
    """Render the map viewer page.

    A mount prefix rather than a base URL, because every link and fetch target in the page is
    same-origin. A path carries no scheme or host and inherits both from the page, which fixes
    the mixed-content bug in CLIM-974 without the risk of naming a *different* origin — an
    operator on a port-forward would otherwise have the viewer fetch the public instance's
    catalogue. The prefix keeps those paths resolving under `--root-path`.

    Required rather than defaulted: an omitted mount gives links that work unmounted and 404
    behind a prefix, which is the failure this parameter exists to prevent.
    """
    return get_template("map-viewer.html").render(
        mount=mount,
        name=api_config.get_name(),
        logo=LOGO,
        version=app_version,
        styles=_read_asset("geoservice_ui.css"),
        nav=page_nav(mount, "map"),
    )
