"""The ``GeoService`` client: an instance's or a catalog's address, and the headers to send it."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import httpx

from open_geo_service.client.assets import kind_of, parquet_asset
from open_geo_service.client.catalog import read_catalog, with_absolute_hrefs
from open_geo_service.client.rasters import open_icechunk, raster_source
from open_geo_service.client.tables import read_features, read_rows
from open_geo_service.client.variants import describe_variant

if TYPE_CHECKING:
    import geopandas as gpd
    import pandas as pd
    import xarray as xr

_FALLBACK_ADDRESS = "http://127.0.0.1:9000"
_DEFAULT_TIMEOUT = 30.0
# Synchronous process graphs (POST /result) can run for minutes — allow more headroom.
_RESULT_TIMEOUT = 300.0
# A linked collection the server refuses: one the reader may not open, or that is gone.
_REFUSED = {401, 403, 404}


def _default_address() -> str:
    return os.environ.get("GEOSERVICE_BASE_URL") or _FALLBACK_ADDRESS


def _origin(url: str) -> tuple[str, str]:
    parsed = urlparse(url)
    return parsed.scheme, parsed.netloc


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
    """What an Open Geo Service instance publishes, and its openEO API.

    Made from an address: the instance's (``https://example.org/geoservice``) or a catalog's,
    such as a copy of it in a bucket or another Portolan catalog. It reads only the published
    catalog and the files the catalog names. ``headers``, such as the ``Authorization: Bearer
    <token>`` of a signed-in reader, go with every request to the address's own origin and never
    to another host the catalog names. The openEO calls need an instance's address.

    Keeps one HTTP connection for repeated calls; use it as a context manager to close it::

        with GeoService("http://localhost:9000") as service:
            datasets = service.datasets()

    Args:
        address: The instance's or catalog's address; ``GEOSERVICE_BASE_URL`` by default,
            else ``http://127.0.0.1:9000``.
        headers: Sent with every request to the address's origin.
        timeout: Default HTTP request timeout in seconds (default: 30).
    """

    def __init__(
        self,
        address: str | None = None,
        *,
        headers: Mapping[str, str] | None = None,
        timeout: float = _DEFAULT_TIMEOUT,
    ) -> None:
        self.address = (address or _default_address()).rstrip("/")
        self._headers = dict(headers or {})
        # A catalog's address may redirect, such as from http to https; httpx drops the
        # Authorization header on a redirect to another host, so the token rule holds.
        self._http = httpx.Client(timeout=timeout, follow_redirects=True)

    def close(self) -> None:
        """Close the underlying HTTP connection."""
        self._http.close()

    def __enter__(self) -> GeoService:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def set_headers(self, headers: Mapping[str, str] | None) -> None:
        """Replace the headers sent to the address's origin, such as when a reader's token is renewed."""
        self._headers = dict(headers or {})

    def headers_for(self, url: str) -> dict[str, str]:
        """The headers to send with a request to *url*: those given when it is on the address's origin, else none."""
        return dict(self._headers) if _origin(url) == _origin(self.address) else {}

    def _get(self, url: str) -> httpx.Response:
        response = self._http.get(url, headers=self.headers_for(url))
        _raise_for_status(response)
        return response

    def _get_json(self, url: str) -> Any:
        return self._get(url).json()

    def datasets(self) -> list[dict[str, Any]]:
        """Every dataset in the catalog and the catalogs under it.

        Each is a dict with its ``id``, ``title``, collection address ``href`` and ``kind``:
        ``raster``, ``vector`` or ``table``. A collection's kind is the one its catalog names, as
        an instance's catalogs do, else told from its files.
        """
        return read_catalog(self._get_json, self.address)

    def dataset(self, dataset_id: str) -> dict[str, Any]:
        """One dataset's STAC collection, found by its id; LookupError when the catalog does not list it."""
        entry = next((item for item in self.datasets() if item["id"] == dataset_id), None)
        if entry is None:
            raise LookupError(f'The catalog lists no published dataset "{dataset_id}".')
        return self.collection(entry["href"])

    def collection(self, href: str) -> dict[str, Any]:
        """The STAC collection at *href*, such as a dataset's ``href``, with its files' addresses made absolute."""
        return with_absolute_hrefs(self._get_json(href), href)

    def tables(self, dataset: str | dict[str, Any]) -> list[dict[str, Any]]:
        """The tables computed from a dataset, by its id or collection, such as a raster's values per org unit.

        The collections its ``source_for`` links lead to that are tables. One the server
        refuses, such as a restricted table the reader may not open, is left out; any other
        failure raises.
        """
        return self._linked(self._collection_of(dataset), "source_for", "table")

    def variants(self, dataset: str | dict[str, Any]) -> list[dict[str, Any]]:
        """A dataset and its variants, by its id or collection, in order of title.

        The variants are the same variable at another period or with another temporal statistic:
        the collections of the same kind its ``related`` links lead to, one the server refuses
        left out. Each is a dict of its ``title``, ``period``, ``statistic`` and ``collection``;
        a dataset without variants is the only one.
        """
        collection = self._collection_of(dataset)
        kind = kind_of(collection)
        others = self._linked(collection, "related", kind) if kind else []
        return sorted((describe_variant(c) for c in [collection, *others]), key=lambda v: v["title"])

    def _linked(self, collection: dict[str, Any], rel: str, kind: str) -> list[dict[str, Any]]:
        """The collections of *kind* the *rel* links of *collection* lead to, those the server refuses left out."""
        found: list[dict[str, Any]] = []
        for link in collection.get("links") or []:
            if link.get("rel") != rel or not link.get("href"):
                continue
            try:
                linked = self.collection(link["href"])
            except httpx.HTTPStatusError as error:
                if error.response.status_code in _REFUSED:
                    continue
                raise
            if kind_of(linked) == kind:
                found.append(linked)
        return found

    def _collection_of(self, dataset: str | dict[str, Any]) -> dict[str, Any]:
        """A dataset's collection, from its id, its entry in ``datasets()``, or the collection itself."""
        if isinstance(dataset, str):
            return self.dataset(dataset)
        if "assets" not in dataset and isinstance(dataset.get("href"), str):
            return self.collection(dataset["href"])
        return dataset

    def open_dataset(self, dataset: str | dict[str, Any]) -> xr.Dataset:
        """A raster, by its id or collection, opened lazily as an xarray Dataset from its Icechunk repository.

        Reads the version the instance serves. Requires the ``xarray`` extra.
        """
        href, open_kwargs = raster_source(self._collection_of(dataset))
        return open_icechunk(href, open_kwargs, self.headers_for(href))

    def rows(self, dataset: str | dict[str, Any]) -> pd.DataFrame:
        """A table's or feature collection's rows, by its id or collection, read whole from its Parquet file.

        Each period's name is in ``period`` (``2026-01``, ``2026-W01``), as Open Geo Service
        names it. Requires the ``tables`` extra.
        """
        collection = self._collection_of(dataset)
        return read_rows(self._parquet(collection), collection)

    def features(self, dataset: str | dict[str, Any]) -> gpd.GeoDataFrame:
        """A feature collection's features, by its id or collection, as a GeoDataFrame.

        Requires the ``tables`` extra.
        """
        return read_features(self._parquet(self._collection_of(dataset)))

    def _parquet(self, collection: dict[str, Any]) -> bytes:
        asset = parquet_asset(collection)
        if not asset:
            raise ValueError(f"No Parquet file found in the collection of {collection.get('id')!r}.")
        return self._get(asset["href"]).content

    def processes(self) -> list[dict[str, Any]]:
        """Return all openEO processes available on the instance (``GET /processes``)."""
        processes: list[dict[str, Any]] = self._get_json(f"{self.address}/processes").get("processes", [])
        return processes

    def workflows(self) -> list[dict[str, Any]]:
        """Return the reusable workflows (stored process graphs / UDPs) (``GET /process_graphs``)."""
        workflows: list[dict[str, Any]] = self._get_json(f"{self.address}/process_graphs").get("processes", [])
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
        url = f"{self.address}/result"
        response = self._http.post(
            url, json=_process_graph_body(process_graph), headers=self.headers_for(url), timeout=timeout
        )
        _raise_for_status(response)
        if "application/json" in response.headers.get("content-type", ""):
            return response.json()
        if path is not None:
            Path(path).write_bytes(response.content)
            return Path(path)
        return response.content
