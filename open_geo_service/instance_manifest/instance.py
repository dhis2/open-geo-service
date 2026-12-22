"""A running instance as the manifest commands reach it: its API, an operator's token and its jobs."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urljoin

import httpx

# Long enough for a synchronous write the server answers once it is saved.
_TIMEOUT = 120.0
# Native jobs (ingestion, sync, feature refresh) and openEO jobs (a derived dataset) end in these.
_SUCCEEDED = {"successful", "finished"}
_FAILED = {"failed", "cancelled", "error", "canceled"}


class InstanceError(RuntimeError):
    """A request the instance refused or could not answer, with its reason."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def default_address() -> str:
    """``GEOSERVICE_URL``, else the server this machine runs on its default port."""
    return os.environ.get("GEOSERVICE_URL") or f"http://127.0.0.1:{os.environ.get('PORT', '9000')}"


class Instance:
    """One instance's API at *address*, called with ``Authorization: Bearer <token>`` when a token is given."""

    def __init__(self, address: str, *, token: str | None = None, http: httpx.Client | None = None) -> None:
        self.address = address.rstrip("/")
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._http = http or httpx.Client(timeout=_TIMEOUT)
        self._headers = headers

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Instance:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        """The response to *method* on *path* under the instance, or on an absolute URL; InstanceError unless 2xx."""
        url = path if path.startswith(("http://", "https://")) else f"{self.address}{path}"
        headers = {**self._headers, **kwargs.pop("headers", {})}
        response = self._http.request(method, url, headers=headers, **kwargs)
        if response.is_success:
            return response
        raise InstanceError(
            f"{method} {path} answered {response.status_code}: {_reason(response)}", status_code=response.status_code
        )

    def location(self, response: httpx.Response) -> str:
        """The absolute URL of the job a 202 response points at; its ``Location`` carries any mount prefix."""
        location: str | None = response.headers.get("location")
        if not location:
            raise InstanceError(f"{response.request.method} {response.request.url} gave no Location to follow")
        return urljoin(self.address + "/", location)

    def get(self, path: str) -> Any:
        return self.request("GET", path).json()

    def find(self, path: str) -> Any | None:
        """The JSON at *path*, or None when the instance has nothing there (404)."""
        try:
            return self.get(path)
        except InstanceError as exc:
            if exc.status_code == 404:
                return None
            raise

    def wait(self, location: str, *, poll: float = 5.0, report: Callable[[str], None] = lambda _: None) -> None:
        """Wait for the job at *location* to end; InstanceError when it does not succeed.

        Reports each change of status or progress message, so a long ingest is seen to move.
        """
        last = ""
        while True:
            job = self.get(location)
            status = str(job.get("status", ""))
            progress = (job.get("progress") or {}).get("message") or ""
            if (seen := f"{status} {progress}".strip()) != last:
                report(seen)
                last = seen
            if status in _SUCCEEDED:
                return
            if status in _FAILED:
                raise InstanceError(f"the job at {location} ended {status}: {_job_error(job)}")
            time.sleep(poll)


def _reason(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text.strip()[:500]
    if isinstance(body, dict):
        for key in ("detail", "message"):
            if value := body.get(key):
                return str(value)
    return str(body)[:500]


def _job_error(job: dict[str, Any]) -> str:
    error = job.get("error")
    if isinstance(error, dict) and error.get("message"):
        return str(error["message"])
    return str(job.get("message") or "no reason given")
