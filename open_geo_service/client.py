"""Lightweight client for a running Open Geo Service instance.

The base install needs only ``httpx`` and ``pystac``. With it you can discover
published datasets, list the available processes and workflows, and run process
graphs over HTTP — everything that talks to a remote instance via REST::

    pip install open-geo-service             # talk to an instance (REST only)
    pip install open-geo-service[xarray]     # + open datasets as xarray
    pip install open-geo-service[server]     # run your own instance

Opening a published dataset as an in-memory :class:`xarray.Dataset` additionally
requires the optional ``xarray`` extra; :meth:`GeoService.open_dataset` raises a
clear error pointing to it when the dependency is missing.

Example:
    >>> from open_geo_service import GeoService
    >>> service = GeoService("https://my-instance.example.org")
    >>> service.datasets()  # discover published collections
    >>> ds = service.open_dataset("chirps3_precipitation_daily")  # needs [xarray]
    >>> service.workflows()  # list reusable workflows (UDPs)
    >>> service.execute(
    ...     {  # run a process graph synchronously
    ...         "agg": {
    ...             "process_id": "aggregate_to_dhis2_json",
    ...             "arguments": {...},
    ...             "result": True,
    ...         }
    ...     }
    ... )
"""

from __future__ import annotations

import importlib.util
import json
import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urljoin, urlparse

import httpx

if TYPE_CHECKING:
    import xarray as xr

_FALLBACK_BASE_URL = "http://127.0.0.1:9000"
_DEFAULT_TIMEOUT = 30.0
# Synchronous process graphs (POST /result) can run for minutes — allow more headroom.
_RESULT_TIMEOUT = 300.0

_XARRAY_INSTALL_HINT = (
    "Opening datasets as xarray needs extra dependencies that are not part of the "
    "base client. Install them with: pip install 'open-geo-service[xarray]'"
)


def _default_base_url() -> str:
    return os.environ.get("GEOSERVICE_BASE_URL", _FALLBACK_BASE_URL)


def _auth_headers(token: str | None) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"} if token else {}


def _id_from_href(href: str) -> str:
    """The id of a STAC child href: `{kind}/{id}` for a collection, `{kind}` for a sub-catalog."""
    segments = urlparse(href).path.rstrip("/").split("/")
    if segments[-1] == "collection.json":
        return "/".join(segments[-3:-1])
    return segments[-2] if segments[-1] == "catalog.json" else segments[-1]


def _collection_url(base_url: str, dataset_id: str) -> str:
    """The STAC collection of *dataset_id*: `{kind}/{id}`, or a raster's bare id."""
    collection_id = dataset_id if "/" in dataset_id else f"rasters/{dataset_id}"
    return f"{base_url}/stac/{collection_id}/collection.json"


def _catalogued_collections(get: Callable[[str], Any], base_url: str) -> list[dict]:
    """The child links of every sub-catalog of the root catalog: one per published collection."""
    root = f"{base_url}/stac/catalog.json"
    links: list[dict] = []
    for subcatalog in _child_links(get(root), base_url, root):
        links += _child_links(get(subcatalog["href"]), base_url, subcatalog["href"])
    return links


def _child_links(catalog: Any, source: str, url: str) -> list[dict]:
    """The child links of the catalog read from *url*, with their hrefs resolved against it."""
    raw_links = catalog.get("links") if isinstance(catalog, dict) else None
    if not isinstance(raw_links, list):
        raise ValueError(f"Invalid STAC catalog response from {source}: missing or non-list 'links' field")
    links = []
    for link in raw_links:
        if isinstance(link, dict) and link.get("rel") == "child":
            href = link.get("href")
            if not isinstance(href, str) or not href:
                raise ValueError(f"STAC child link from {source} has a missing or invalid href")
            resolved = urljoin(url, href)
            links.append({**link, "href": resolved, "id": _id_from_href(resolved)})
    return links


def _open_dataset(get: Callable[[str], Any], base_url: str, dataset_id: str, headers: dict[str, str]) -> xr.Dataset:
    """Open a raster from its STAC collection or, before it is written, openEO's.

    From the bucket when the collection offers credentials for it, so the chunks do not pass
    through the instance; else over HTTP. The href is resolved against the collection, as the
    written catalog names the repository relative to it.
    """
    url = _collection_url(base_url, dataset_id)
    try:
        collection = get(url)
    except httpx.HTTPStatusError as error:
        if error.response.status_code != 404:
            raise
        url = f"{base_url}/collections/{dataset_id.rpartition('/')[2]}"
        collection = get(url)
    href, open_kwargs = _icechunk_asset(collection, dataset_id, url)
    in_bucket = _in_bucket(collection)
    if in_bucket is not None:
        credentials = _BucketCredentials(urljoin(url, in_bucket[1]), headers)
        return _open_icechunk_in_bucket(in_bucket[0], credentials, open_kwargs)
    return _open_icechunk(urljoin(url, href), open_kwargs, headers)


def _in_bucket(collection: dict) -> tuple[str, str] | None:
    """The repository's `s3://` address and the link to credentials for it, when the collection offers both."""
    asset = collection["assets"]["icechunk"]
    alternate = asset.get("alternate", {}).get("s3", {}) if isinstance(asset.get("alternate"), dict) else {}
    credentials = next(
        (link.get("href") for link in collection.get("links", []) if link.get("rel") == "credentials"), None
    )
    s3_href = alternate.get("href") if isinstance(alternate, dict) else None
    if isinstance(s3_href, str) and s3_href.startswith("s3://") and isinstance(credentials, str):
        return s3_href, credentials
    return None


def _icechunk_asset(collection: Any, dataset_id: str, source: str) -> tuple[str, dict]:
    """Return the Icechunk asset ``(href, open_kwargs)`` from a STAC collection response."""
    assets = collection.get("assets") if isinstance(collection, dict) else None
    if not isinstance(assets, dict):
        raise ValueError(f"STAC collection for '{dataset_id}' from {source} has a missing or invalid 'assets' field")
    asset = assets.get("icechunk")
    if not isinstance(asset, dict):
        raise ValueError(f"Dataset '{dataset_id}' has no Icechunk asset in the STAC collection")
    href = asset.get("href")
    if not isinstance(href, str) or not href:
        raise ValueError(f"Icechunk asset for '{dataset_id}' has a missing or invalid href")
    open_kwargs = asset.get("xarray:open_kwargs", {})
    if not isinstance(open_kwargs, dict):
        raise ValueError(f"Icechunk asset for '{dataset_id}' has a malformed xarray:open_kwargs field")
    return href, open_kwargs


def _open_icechunk(href: str, open_kwargs: dict, headers: dict[str, str]) -> xr.Dataset:
    """Open the published version (branch ``main``) of a repository over HTTP, lazy-importing xarray."""
    if importlib.util.find_spec("xarray") is None or importlib.util.find_spec("icechunk") is None:
        raise ModuleNotFoundError(_XARRAY_INSTALL_HINT)
    import icechunk
    import xarray as xr

    repo = icechunk.Repository.open(icechunk.http_storage(href, headers=headers or None))
    session = repo.readonly_session("main")
    ds: xr.Dataset = xr.open_zarr(session.store, **open_kwargs)
    return ds


class _BucketCredentials:
    """The temporary credentials for one dataset in the bucket, fetched again each time Icechunk asks.

    A class rather than a closure, as Icechunk may pickle it with the repository. The first ones
    fetched say where the bucket is, and are handed to Icechunk first rather than fetched twice.
    """

    def __init__(self, url: str, headers: dict[str, str]) -> None:
        self.url = url
        self.headers = headers
        self._first: dict[str, Any] | None = None

    def fetch(self) -> dict[str, Any]:
        response = httpx.get(self.url, headers=self.headers, timeout=_DEFAULT_TIMEOUT)
        _raise_for_status(response)
        issued: dict[str, Any] = response.json()
        self._first = issued
        return issued

    def __call__(self) -> Any:
        import icechunk

        issued, self._first = self._first or self.fetch(), None
        return icechunk.S3StaticCredentials(
            access_key_id=issued["access_key_id"],
            secret_access_key=issued["secret_access_key"],
            session_token=issued["session_token"],
            expires_after=datetime.fromisoformat(issued["expiration"]),
        )


def _open_icechunk_in_bucket(href: str, credentials: _BucketCredentials, open_kwargs: dict) -> xr.Dataset:
    """Open the published version of the repository at *href*, `s3://bucket/key/`, with *credentials*."""
    if importlib.util.find_spec("xarray") is None or importlib.util.find_spec("icechunk") is None:
        raise ModuleNotFoundError(_XARRAY_INSTALL_HINT)
    import icechunk
    import xarray as xr

    issued = credentials.fetch()
    bucket, _, key = href.removeprefix("s3://").partition("/")
    endpoint = issued.get("endpoint")
    storage = icechunk.s3_storage(
        bucket=bucket,
        prefix=key.rstrip("/"),
        region=issued.get("region"),
        endpoint_url=endpoint,
        allow_http=bool(endpoint and endpoint.startswith("http://")),
        force_path_style=endpoint is not None,
        get_credentials=credentials,
        scatter_initial_credentials=True,
    )
    session = icechunk.Repository.open(storage).readonly_session("main")
    ds: xr.Dataset = xr.open_zarr(session.store, **open_kwargs)
    return ds


def _raise_for_status(response: httpx.Response) -> None:
    """Raise for a 4xx or 5xx response, with the server's reason in the message.

    ``raise_for_status()`` alone reports only the status and URL; why the request failed
    ("Collection 'x' not found") is in the body, which it drops. The error stays an
    :class:`httpx.HTTPStatusError`, with the response attached.
    """
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as error:
        reason = _error_reason(error.response)
        if not reason:
            raise
        request, failed = error.request, error.response
        message = f"{failed.status_code} {failed.reason_phrase} for {request.method} {request.url}: {reason}"
        raise httpx.HTTPStatusError(message, request=request, response=failed) from error


def _error_reason(response: httpx.Response) -> str:
    """The server's reason for an error: FastAPI's ``detail``, openEO's ``message``, or the body text."""
    try:
        body = response.json()
    except ValueError:
        return response.text.strip()[:500]
    if isinstance(body, dict):
        for key in ("detail", "message"):
            value = body.get(key)
            if isinstance(value, str) and value:
                return value
            if value:
                # FastAPI reports request validation errors as a list
                return json.dumps(value)
    return ""


def _process_graph_body(process_graph: dict[str, Any]) -> dict[str, Any]:
    """Wrap a process-graph nodes mapping into the POST /result request body.

    Accepts a bare nodes mapping (``{node_id: {...}}``, e.g. an openEO client's
    ``flat_graph()``) or a ``{"process_graph": {...}}`` wrapper.
    """
    pg = process_graph["process_graph"] if set(process_graph) == {"process_graph"} else process_graph
    return {"process": {"process_graph": pg}}


class GeoService:
    """Client for an Open Geo Service instance.

    Maintains a persistent HTTP connection for efficient repeated calls. Use as a
    context manager to ensure the connection is closed::

        with GeoService("http://localhost:9000") as service:
            datasets = service.datasets()

    Args:
        base_url: Base URL of the running Open Geo Service (e.g. ``http://localhost:9000``).
        timeout: Default HTTP request timeout in seconds (default: 30).
        token: An API token's secret or an OpenID Connect access token, sent as a Bearer token, to
            read what needs sign-in. A restricted dataset is then read from the bucket where the
            instance issues credentials for it.
    """

    def __init__(self, base_url: str, *, timeout: float = _DEFAULT_TIMEOUT, token: str | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self._headers = _auth_headers(token)
        self._http = httpx.Client(timeout=timeout, headers=self._headers)

    def close(self) -> None:
        """Close the underlying HTTP connection."""
        self._http.close()

    def __enter__(self) -> GeoService:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def datasets(self) -> list[dict]:
        """Return all published datasets from the STAC catalog.

        Each entry is a STAC child link dict with at least ``id``, ``title``, and ``href``. The
        ``id`` is the collection's path in the catalog, such as ``rasters/chirps3_precipitation_daily``.
        """

        def get(url: str) -> Any:
            response = self._http.get(url)
            _raise_for_status(response)
            return response.json()

        return _catalogued_collections(get, self.base_url)

    def open_dataset(self, dataset_id: str) -> xr.Dataset:
        """Open a published dataset as an xarray Dataset.

        Fetches the STAC collection for ``dataset_id``, opens the Icechunk repository it names,
        and returns the opened (lazy) dataset. Requires the ``xarray`` extra. ``dataset_id``
        is a raster's id, alone or as its collection id (``rasters/{id}``).
        """

        def get(url: str) -> Any:
            response = self._http.get(url)
            _raise_for_status(response)
            return response.json()

        return _open_dataset(get, self.base_url, dataset_id, self._headers)

    def processes(self) -> list[dict]:
        """Return all openEO processes available on the instance (``GET /processes``)."""
        response = self._http.get(f"{self.base_url}/processes")
        _raise_for_status(response)
        processes: list[dict] = response.json().get("processes", [])
        return processes

    def workflows(self) -> list[dict]:
        """Return the reusable workflows (stored process graphs / UDPs) (``GET /process_graphs``)."""
        response = self._http.get(f"{self.base_url}/process_graphs")
        _raise_for_status(response)
        workflows: list[dict] = response.json().get("processes", [])
        return workflows

    def execute(
        self,
        process_graph: dict[str, Any],
        *,
        timeout: float | None = _RESULT_TIMEOUT,
        path: str | Path | None = None,
    ) -> Any:
        """Run a process graph synchronously and return its result (``POST /result``).

        ``process_graph`` is a process-graph nodes mapping (e.g. an openEO client's
        ``flat_graph()``); one node must carry ``"result": true``.

        Returns a parsed object for JSON results (e.g. a DHIS2 ``dataValueSet`` from
        ``save_result`` ``format: "DHIS2JSON"``). For file results (CSV, GeoJSON,
        GeoTIFF, …) it returns the raw ``bytes``, or — when ``path`` is given — writes
        them there and returns the :class:`~pathlib.Path`.
        """
        response = self._http.post(
            f"{self.base_url}/result",
            json=_process_graph_body(process_graph),
            timeout=timeout,
        )
        _raise_for_status(response)
        if "application/json" in response.headers.get("content-type", ""):
            return response.json()
        if path is not None:
            Path(path).write_bytes(response.content)
            return Path(path)
        return response.content


def list_datasets(base_url: str | None = None) -> list[dict]:
    """Return all published datasets from the STAC catalog (one-shot, no persistent connection).

    Each entry is a STAC child link dict with at least ``id``, ``title``, and ``href``, as
    :meth:`GeoService.datasets` returns. ``base_url`` defaults to the ``GEOSERVICE_BASE_URL``
    environment variable, falling back to ``http://127.0.0.1:9000``.
    """
    url = (base_url or _default_base_url()).rstrip("/")

    def get(target: str) -> Any:
        response = httpx.get(target, timeout=_DEFAULT_TIMEOUT)
        _raise_for_status(response)
        return response.json()

    return _catalogued_collections(get, url)


def open_dataset(dataset_id: str, *, base_url: str | None = None, token: str | None = None) -> xr.Dataset:
    """Open a published dataset as an xarray Dataset (one-shot, no persistent connection).

    Fetches the STAC collection for ``dataset_id``, opens the Icechunk repository it names,
    and returns the opened dataset. Requires the ``xarray`` extra. ``base_url`` defaults to
    the ``GEOSERVICE_BASE_URL`` environment variable, falling back to
    ``http://127.0.0.1:9000``. ``token`` signs in, as for :class:`GeoService`.
    """
    url = (base_url or _default_base_url()).rstrip("/")
    headers = _auth_headers(token)

    def get(target: str) -> Any:
        response = httpx.get(target, headers=headers, timeout=_DEFAULT_TIMEOUT)
        _raise_for_status(response)
        return response.json()

    return _open_dataset(get, url, dataset_id, headers)
