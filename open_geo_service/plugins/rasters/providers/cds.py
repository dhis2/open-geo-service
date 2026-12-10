"""Copernicus Climate Data Store (CDS) credentials."""

from collections.abc import Generator
from contextlib import contextmanager

from open_geo_service.plugins.rasters.providers import credentials_url, require_env
from open_geo_service.shared.upstream_errors import http_failure

_MISSING_KEY_HINT = (
    "Set the CDS_API_KEY environment variable to the API key on your CDS profile, "
    "and accept the dataset's licence on its CDS page."
)
_REFUSALS = {
    401: "The CDS refused CDS_API_KEY (HTTP 401): the key is wrong or revoked. Set it to the API key on your "
    "CDS profile.",
    403: "The CDS refused this dataset (HTTP 403): accept its licence under Terms of use on its CDS page.",
}


def api_key() -> str:
    """The CDS API key, which both the retrieve API and the ARCO stores accept."""
    return require_env("CDS_API_KEY", hint=_MISSING_KEY_HINT, anchor="cds")


def auth_headers() -> dict[str, str]:
    """Bearer headers for the CDS ARCO stores."""
    return {"Authorization": f"Bearer {api_key()}"}


@contextmanager
def permission_errors() -> Generator[None]:
    """Raise a CDS refusal as a ``PermissionError`` saying what to fix.

    The status decides, since the HTTP client may drop the body that says why (aiohttp, which fsspec
    reads remote stores with, does). Any other error is raised as it is, for the generic handling.
    """
    try:
        yield
    except Exception as exc:
        status, _, _ = http_failure(exc)
        if status not in _REFUSALS:
            raise
        raise PermissionError(f"{_REFUSALS[status]} See {credentials_url('cds')}.") from exc
