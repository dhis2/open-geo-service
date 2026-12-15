"""Helpers shared by the built-in raster plugins that read from the same upstream provider.

Internal to the built-in raster plugins: external plugins need not import these. A credential
is read from the environment, which OGS fills from ``.env``, when a plugin opens a source, so
listing data sources needs no keys.
"""

import os

DOCS_URL = "https://open-geo-service.dhis2.org/"


def credentials_url(anchor: str) -> str:
    """The provider's section of the data source credentials page."""
    return f"{DOCS_URL}operate/credentials/#{anchor}"


def require_env(name: str, *, hint: str, anchor: str) -> str:
    """Return a non-empty environment variable, or raise naming it, ``hint`` and the provider's docs section.

    ``hint`` is one sentence saying what to set the variable to.
    """
    value = os.environ.get(name, "").strip()
    if not value:
        raise PermissionError(
            f"{name} is not set. {hint} Then restart Open Geo Service. See {credentials_url(anchor)}."
        )
    return value
