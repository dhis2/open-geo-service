"""Copernicus Climate Data Store (CDS) credentials."""

from contextlib import AbstractContextManager

from open_geo_service.plugins.rasters import providers
from open_geo_service.plugins.rasters.providers import require_env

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


def permission_errors() -> AbstractContextManager[None]:
    """Raise a CDS refusal as a ``PermissionError`` saying what to fix (``providers.permission_errors``)."""
    return providers.permission_errors(_REFUSALS, "cds")
