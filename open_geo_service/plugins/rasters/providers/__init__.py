"""Helpers shared by the built-in raster plugins that read from the same upstream provider.

Internal to the built-in raster plugins: external plugins need not import these. A credential
is read from the environment, which OGS fills from ``.env``, when a plugin opens a source, so
listing data sources needs no keys.
"""

import os
from collections.abc import Generator, Mapping
from contextlib import contextmanager

from open_geo_service.shared.upstream_errors import http_failure

DOCS_URL = "https://open-geo-service.dhis2.org/"


def credentials_url(anchor: str) -> str:
    """The provider's section of the data source credentials page."""
    return f"{DOCS_URL}credentials/#{anchor}"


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


@contextmanager
def permission_errors(refusals: Mapping[int, str], anchor: str) -> Generator[None]:
    """Raise a provider's refusal as a ``PermissionError`` with what to fix, from ``refusals`` by status.

    The status decides, since the HTTP client may drop the body that says why (aiohttp, which fsspec
    reads remote stores with, does). An error with any other status, or none, is raised as it is, for
    the generic handling in ``shared/upstream_errors.py``.
    """
    try:
        yield
    except Exception as exc:
        status, _, _ = http_failure(exc)
        refusal = refusals.get(status) if status is not None else None
        if refusal is None:
            raise
        raise PermissionError(f"{refusal} See {credentials_url(anchor)}.") from exc
