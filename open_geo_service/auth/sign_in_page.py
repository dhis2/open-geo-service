"""The sign-in page: the instance's name and mark, a button per OIDC provider and the token form.

Served by the instance itself rather than the web app, so a browser can sign in whether or not the
app is built or used: the openEO editor takes its token from the session, and a browser opening a
gated read is sent here. A page this small is written out directly, every value escaped.
"""

from __future__ import annotations

import functools
import importlib.resources
import urllib.parse
from html import escape

from open_geo_service import config as api_config
from open_geo_service.auth.tokens import access_settings

SIGN_IN_NEEDS_HTTPS = "Sign-in needs HTTPS, so the token is not sent in clear. Open this instance over https://."

# DHIS2 design tokens, as the web app uses them.
_STYLES = """
:root { color-scheme: light; }
body { margin: 0; font: 14px/1.5 Roboto, sans-serif; color: #212934; background: #f3f5f7; }
header { display: flex; align-items: center; height: 48px; padding: 0 24px; background: #1b5e20; color: #fff; }
header a { display: flex; align-items: center; gap: 8px; color: inherit; text-decoration: none; }
header h1 { margin: 0; font-size: 18px; font-weight: 500; }
main { max-width: 480px; margin: 48px auto; padding: 24px; background: #fff; border: 1px solid #e8edf2;
       border-radius: 6px; }
h2 { margin: 0 0 12px; font-size: 22px; font-weight: 500; }
.notice { margin: 12px 0; padding: 8px 12px; border-left: 4px solid #c62828; background: #fff5f6; color: #891515; }
.providers { display: flex; flex-direction: column; gap: 8px; margin: 16px 0; }
a.button, button { display: inline-block; padding: 8px 12px; border: 1px solid #a0adba; border-radius: 4px;
                   background: #fff; color: #212934; font: inherit; text-align: center; text-decoration: none;
                   cursor: pointer; }
.primary { background: #147cd7; border-color: #147cd7; color: #fff; }
label { display: block; margin: 16px 0 4px; font-weight: 500; }
input { box-sizing: border-box; width: 100%; padding: 8px; border: 1px solid #a0adba; border-radius: 4px;
        font: inherit; margin-bottom: 12px; }
"""


@functools.cache
def _logo() -> str:
    # The instance mark, white in the header; inlined, so the page needs no other request.
    resource = importlib.resources.files("open_geo_service") / "static" / "geoservice_logo.svg"
    return resource.read_text(encoding="utf-8")


def render_sign_in_page(mount: str, *, next_path: str, error: str | None = None, form: bool = True) -> str:
    """The sign-in page, returning to *next_path*; without *form*, only *error*."""
    settings = access_settings()
    name = escape(api_config.get_name())
    m = escape(mount)
    providers = settings.providers
    tokens = bool(settings.tokens)
    with_token = "with an API token from this instance's configuration"
    if providers:
        lead = f"Sign in with your account{f', or {with_token}' if tokens else ''}."
    elif tokens:
        lead = f"Sign in {with_token}."
    else:
        # `authentication.enabled` with nothing to sign in with: a public instance that changes nothing.
        lead = "This instance offers no sign-in."
        form = False
    parts = [f"<p>{escape(lead)} Ingesting, syncing and pipelines need an operator's sign-in.</p>"]
    if error:
        parts.append(f'<div class="notice" role="alert">{escape(error)}</div>')
    if form:
        parts.append(_form(m, next_path, providers=[(p.id, p.title) for p in providers], tokens=tokens))
    return (
        '<!doctype html><html lang="en"><head><meta charset="UTF-8" />'
        '<meta name="viewport" content="width=device-width, initial-scale=1.0" />'
        f"<title>Sign in · {name}</title><style>{_STYLES}</style></head><body>"
        f'<header><a class="home" href="{m}/app/">{_logo()}<h1>{name}</h1></a></header>'
        f'<main id="content"><h2>Sign in</h2>{"".join(parts)}</main></body></html>'
    )


def _form(mount: str, next_path: str, *, providers: list[tuple[str, str]], tokens: bool) -> str:
    """The provider buttons and the token form, shown only in a secure context (HTTPS or this machine).

    That is the rule browsers apply to the session's Secure cookie. A proxy can make plain HTTP
    look local to the server, never to the browser.
    """
    back = escape(urllib.parse.quote(next_path, safe="/"))
    buttons = "".join(
        f'<a class="button primary" href="{mount}/sign-in/oidc/{escape(id_)}?next={back}">'
        f"Sign in with {escape(title)}</a>"
        for id_, title in providers
    )
    # The token form is the main way in when there is no provider.
    main = "" if providers else " autofocus"
    primary = "" if providers else ' class="primary"'
    token_form = (
        f'<form method="post" action="{mount}/sign-in">'
        f'<input type="hidden" name="next" value="{escape(next_path)}" />'
        '<label for="token">Token</label>'
        f'<input id="token" name="token" type="password" autocomplete="current-password" required{main} />'
        f'<button type="submit"{primary}>Sign in with a token</button></form>'
    )
    return (
        f'<div class="notice" role="alert" id="needs-https" hidden>{escape(SIGN_IN_NEEDS_HTTPS)}</div>'
        '<div id="sign-in" hidden>'
        + (f'<div class="providers">{buttons}</div>' if buttons else "")
        + (token_form if tokens else "")
        + "</div>"
        '<script>document.getElementById(window.isSecureContext ? "sign-in" : "needs-https").hidden = false;</script>'
    )
