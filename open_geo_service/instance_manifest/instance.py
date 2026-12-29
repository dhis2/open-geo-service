"""A running instance as the manifest commands reach it: its API, an operator's token and its jobs."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urljoin

import httpx

from open_geo_service.shared import urls

# Long enough for a synchronous write the server answers once it is saved.
_TIMEOUT = 120.0
# How long a job's status may go unanswered before it is given up on: a restart or a redeploy fits.
_PATIENCE = 300.0
# Native jobs (ingestion, sync, feature refresh) and openEO jobs (a derived dataset) end in these.
_SUCCEEDED = {"successful", "finished"}
_FAILED = {"failed", "cancelled", "error", "canceled"}


class InstanceError(RuntimeError):
    """A request the instance refused or could not answer, with its reason."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code

    @property
    def passing(self) -> bool:
        """Whether asking again may succeed: no usable answer, or one from an overloaded or restarting server."""
        return self.status_code is None or self.status_code == 429 or self.status_code >= 500


def default_address() -> str:
    """The public root ``GEOSERVICE_BASE_URL`` and ``ROOT_PATH`` give, else the server on this machine at ``PORT``."""
    if urls.configured_base():
        return urls.configured_public_root()
    return f"http://127.0.0.1:{os.environ.get('PORT', '9000')}"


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
        try:
            response = self._http.request(method, url, headers=headers, **kwargs)
        except httpx.HTTPError as exc:  # not reached, timed out, or the connection dropped
            raise InstanceError(f"{method} {path} could not be completed: {exc}") from exc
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
        """The JSON at *path*; InstanceError for a refusal or an answer that is not JSON, such as a proxy's page."""
        response = self.request("GET", path)
        try:
            return response.json()
        except ValueError as exc:
            raise InstanceError(f"GET {path} answered with something other than JSON") from exc

    def find(self, path: str) -> Any | None:
        """The JSON at *path*, or None when the instance has nothing there (404)."""
        try:
            return self.get(path)
        except InstanceError as exc:
            if exc.status_code == 404:
                return None
            raise

    def reads_need_sign_in(self) -> bool:
        """Whether a caller without a token is refused what an open instance answers to anyone."""
        try:
            response = self._http.get(f"{self.address}/info")
        except httpx.HTTPError as exc:
            raise InstanceError(f"GET /info could not be completed: {exc}") from exc
        return response.status_code == 401

    def wait(
        self,
        location: str,
        *,
        poll: float = 5.0,
        patience: float = _PATIENCE,
        report: Callable[[str], None] = lambda _: None,
    ) -> None:
        """Wait for the job at *location* to end; InstanceError when it does not succeed.

        Reports each change of status or progress message, so a long ingest is seen to move. The
        job runs on whether or not its status can be read, so a failed check is repeated until
        *patience* seconds have passed without an answer.
        """
        last = ""
        silent_since: float | None = None
        while True:
            try:
                job = self.get(location)
            except InstanceError as exc:
                if not exc.passing:
                    raise
                if silent_since is None:
                    silent_since = time.monotonic()
                    report(f"status check failed, trying again: {exc}")
                if time.monotonic() - silent_since >= patience:
                    raise InstanceError(
                        f"lost contact with the job at {location}, which may still be running; "
                        f"check that it has ended before applying again ({exc})"
                    ) from exc
                time.sleep(poll)
                continue
            silent_since = None
            status = str(job.get("status", ""))
            progress = (job.get("progress") or {}).get("message") or ""
            if (seen := f"{status} {progress}".strip()) != last:
                report(seen)
                last = seen
            if status in _SUCCEEDED:
                return
            if status in _FAILED:
                raise InstanceError(f"the job at {location} ended {status}: {self._job_error(location, job)}")
            time.sleep(poll)

    def _job_error(self, location: str, job: dict[str, Any]) -> str:
        """Why the job failed: a native job says so in its record, an openEO job in its error logs."""
        error = job.get("error")
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])
        try:
            logs = self.get(f"{location}/logs?level=error").get("logs") or []
        except InstanceError:
            logs = []
        messages = [str(entry["message"]) for entry in logs if isinstance(entry, dict) and entry.get("message")]
        return messages[-1] if messages else "no reason given"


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
