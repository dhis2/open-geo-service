"""`/mcp` as an OAuth protected resource: the metadata that names the providers it accepts tokens from (RFC 9728).

An MCP client that is refused at `/mcp` follows the `WWW-Authenticate` header to this metadata, signs
in at one of the providers listed there, and comes back with an access token for `/mcp`
(docs/security/authentication.md#mcp-clients).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from open_geo_service import config as api_config
from open_geo_service.auth.tokens import OidcProvider, access_settings
from open_geo_service.shared.urls import absolute_base

MCP_PATH = "/mcp"
# RFC 9728 puts the well-known segment before the resource's path. Under a mount prefix the
# metadata lies below it instead, which a client still finds through the header.
METADATA_PATH = f"/.well-known/oauth-protected-resource{MCP_PATH}"

router = APIRouter(include_in_schema=False)


def is_mcp(path: str) -> bool:
    """Whether *path*, as the routes see it, is the MCP endpoint."""
    return path.rstrip("/") == MCP_PATH


def _mcp_providers() -> tuple[OidcProvider, ...]:
    """The providers that sign people in to `/mcp`; none while MCP is off."""
    if not api_config.is_mcp_enabled():
        return ()
    return tuple(provider for provider in access_settings().providers if provider.mcp_audience)


def challenge(request: Request) -> str:
    """The `WWW-Authenticate` value for a 401 on `/mcp`, naming the metadata when a provider signs people in to it."""
    if not _mcp_providers():
        return "Bearer"
    return f'Bearer resource_metadata="{absolute_base(request)}{METADATA_PATH}"'


@router.get(METADATA_PATH)
def protected_resource_metadata(request: Request) -> dict[str, object]:
    """The resource `/mcp` is, the providers that issue tokens for it, and the scopes to ask them for."""
    providers = _mcp_providers()
    if not providers:
        raise HTTPException(status_code=404, detail="No sign-in provider issues tokens for /mcp on this instance.")
    return {
        "resource": f"{absolute_base(request)}{MCP_PATH}",
        "authorization_servers": list(dict.fromkeys(provider.issuer for provider in providers)),
        "scopes_supported": list(dict.fromkeys(scope for provider in providers for scope in provider.scopes)),
        "bearer_methods_supported": ["header"],
    }
