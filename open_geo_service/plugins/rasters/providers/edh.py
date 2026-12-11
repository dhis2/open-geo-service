"""DestinE Earth Data Hub (EDH) credentials."""

import base64
from contextlib import AbstractContextManager

from open_geo_service.plugins.rasters import providers
from open_geo_service.plugins.rasters.providers import require_env

_MISSING_KEY_HINT = (
    "Set the EDH_API_KEY environment variable to your Earth Data Hub personal access token (Quota & API keys)."
)
# What each refusal means, from EDH's troubleshooting page
# (https://earthdatahub.destine.eu/docs/help/troubleshooting.html).
_REFUSALS = {
    401: "Earth Data Hub refused EDH_API_KEY (HTTP 401): the key is wrong or revoked. Copy your personal "
    "access token again from Quota & API keys on earthdatahub.destine.eu.",
    403: "Earth Data Hub accepted EDH_API_KEY but refused this dataset (HTTP 403): your DestinE account "
    "needs upgraded access for it.",
    426: "Earth Data Hub refused EDH_API_KEY (HTTP 426): it is a DestinE Platform API key, which Earth Data "
    "Hub's data domain does not accept. Set it to a personal access token from Quota & API keys on "
    "earthdatahub.destine.eu.",
    429: "Earth Data Hub refused the request (HTTP 429): the account's monthly quota of 500,000 requests is "
    "used up. It resets on the first of the month.",
}


def api_key() -> str:
    """The EDH personal access token."""
    return require_env("EDH_API_KEY", hint=_MISSING_KEY_HINT, anchor="edh")


def auth_headers() -> dict[str, str]:
    """Basic Auth headers for EDH, which takes the login ``edh`` and the API key as password."""
    encoded = base64.b64encode(f"edh:{api_key()}".encode()).decode()
    return {"Authorization": f"Basic {encoded}"}


def permission_errors() -> AbstractContextManager[None]:
    """Raise an EDH refusal as a ``PermissionError`` saying what to fix (``providers.permission_errors``)."""
    return providers.permission_errors(_REFUSALS, "edh")
