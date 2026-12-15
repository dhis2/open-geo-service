"""A data provider's failure, told to the caller instead of a bare Internal Server Error.

Plugins and adapters raise what their HTTP client raises when a provider refuses or fails, or
cannot be reached at all; a ``PermissionError`` of their own saying what the instance lacks (a
key, an accepted licence, an approved application); or a ``SourceRefusedError`` when they find
for themselves that the source cannot serve the request. Each reaches the caller as a 502 naming
the provider and the reason, or a 504 when it did not answer in time, and an async job's error
says the same. The request's URL is left out: it may carry credentials. Everything else stays a
500, with its traceback in the log.
"""

from __future__ import annotations

import logging
import urllib.error
from collections.abc import Iterator
from http import HTTPStatus
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

_MAX_REASON_CHARS = 500


class SourceRefusedError(Exception):
    """A source cannot serve what was asked, as a plugin found out for itself; the message says why.

    For a refusal the plugin detects without an HTTP error to pass on: Overture no longer
    publishing the release a template pins, say. The caller gets the message as a 502.
    """


def upstream_failure(exc: BaseException) -> str | None:
    """What to tell the caller about ``exc``, or ``None`` when it is not a provider's failure."""
    if isinstance(exc, SourceRefusedError):
        return str(exc)
    if isinstance(exc, PermissionError):
        # The operating system's own carries an errno: a local file, not a provider.
        return str(exc) if exc.errno is None else None
    if _is_unreachable(exc):
        host = _unreachable_host(exc)
        verb = "did not answer in time" if _is_timeout(exc) else "could not be reached"
        return f"The data provider {host or '(unknown host)'} {verb}"
    status, url, reason = http_failure(exc)
    if status is None:
        return None
    host = urlsplit(url).hostname if url else None
    try:
        phrase = f"{status} {HTTPStatus(status).phrase}"
    except ValueError:
        phrase = str(status)
    message = f"The data provider {host or '(unknown host)'} answered {phrase}"
    return f"{message}: {reason}" if reason else message


def http_failure(exc: BaseException) -> tuple[int | None, str | None, str | None]:
    """The status, URL and provider's own explanation of an HTTP error from any client used here.

    All ``None`` when ``exc`` is not an HTTP error. Plugins use the status to say what to fix.
    """
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code, exc.url, None
    # aiohttp.ClientResponseError, as fsspec raises it reading a remote Zarr store.
    request_info: Any = getattr(exc, "request_info", None)
    status = getattr(exc, "status", None)
    if request_info is not None and isinstance(status, int) and status >= 400:
        return status, str(request_info.real_url), None
    # httpx.HTTPStatusError and requests.HTTPError both carry the response.
    response: Any = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if not isinstance(status, int) or status < 400:
        return None, None, None
    try:
        url = str(response.url)
    except Exception:  # noqa: BLE001 - an httpx response built without a request has no URL
        url = None
    return status, url, _provider_reason(response)


def upstream_status(exc: BaseException) -> int:
    """The status to answer a provider's failure with: 504 when it did not answer in time, else 502."""
    return 504 if _is_unreachable(exc) and _is_timeout(exc) else 502


def _unreachable_types() -> tuple[type[Exception], ...]:
    """What the HTTP clients used here raise when no answer came back: no connection, or a timeout.

    Not the built-in ``TimeoutError``, which GeoService's own locks raise too.
    """
    import aiohttp
    import httpx

    types: list[type[Exception]] = [httpx.TransportError, aiohttp.ClientConnectionError]
    try:
        import requests
    except ImportError:  # pragma: no cover
        return tuple(types)
    return (*types, requests.ConnectionError, requests.Timeout)


def _is_unreachable(exc: BaseException) -> bool:
    # An HTTP status error answered; a non-HTTP URLError (no route, refused, DNS) did not.
    if isinstance(exc, urllib.error.URLError) and not isinstance(exc, urllib.error.HTTPError):
        return True
    return isinstance(exc, _unreachable_types())


def _is_timeout(exc: BaseException) -> bool:
    import aiohttp
    import httpx

    # urllib wraps a connection timeout as URLError(TimeoutError); a bare TimeoutError is not a provider's.
    if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, TimeoutError):
        return True

    timeouts: list[type[BaseException]] = [httpx.TimeoutException, aiohttp.ServerTimeoutError]
    try:
        import requests
    except ImportError:  # pragma: no cover
        return isinstance(exc, tuple(timeouts))
    return isinstance(exc, (*timeouts, requests.Timeout))


def _unreachable_host(exc: BaseException) -> str | None:
    """The host a client could not reach, without the rest of its URL, when the error carries it."""
    host = getattr(exc, "host", None)  # aiohttp's connector errors
    if isinstance(host, str):
        return host
    try:
        request: Any = getattr(exc, "request", None)  # httpx raises reading an unset request
    except RuntimeError:
        return None
    url = getattr(request, "url", None)
    return urlsplit(str(url)).hostname if url is not None else None


def _provider_reason(response: Any) -> str | None:
    """The explanation in a JSON error body, as ECMWF's data stores and most APIs give one."""
    try:
        body = response.json()
    except Exception:  # noqa: BLE001 - no body, an unread stream, or not JSON
        return None
    if not isinstance(body, dict):
        return None
    parts = [value.strip() for key in ("title", "detail", "message") if isinstance(value := body.get(key), str)]
    reason = ". ".join(dict.fromkeys(part for part in parts if part))
    return reason[:_MAX_REASON_CHARS] or None


def _exception_types() -> Iterator[type[Exception]]:
    import aiohttp
    import httpx

    yield SourceRefusedError
    yield PermissionError
    yield urllib.error.URLError
    yield httpx.TransportError
    yield aiohttp.ClientConnectionError
    yield httpx.HTTPStatusError
    yield aiohttp.ClientResponseError
    try:
        import requests  # not a dependency of its own: installed with the ECMWF client
    except ImportError:  # pragma: no cover
        return
    yield requests.HTTPError
    yield requests.ConnectionError
    yield requests.Timeout


async def _answer(request: Request, exc: Exception) -> JSONResponse:
    message = upstream_failure(exc)
    if message is None:
        raise exc
    logger.warning("%s %s failed upstream: %s", request.method, request.url.path, message, exc_info=exc)
    return JSONResponse(status_code=upstream_status(exc), content={"detail": message})


def install_handlers(app: FastAPI) -> None:
    """Answer a provider's failure on any route with a 502 (or 504) that says why."""
    for exception_type in _exception_types():
        app.add_exception_handler(exception_type, _answer)
