"""The process routes the web app's workflow, process and API pages read (CLIM-940).

A process shares its URL with the web app's page: `GET /processes/{id}` answers JSON unless the
client ranks HTML higher. A workflow's JSON is `GET /process_graphs/{id}`.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient


def _process_named(name: str) -> Any:
    """A fresh @process callable with the id *name*: the indicator and its override are distinct functions."""
    from open_geo_service.process import process

    def func() -> None:
        """A process."""

    func.__name__ = name
    return process(func)


def test_the_api_reports_each_process_s_origin(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """`origin` is decided by the loader that registered the winning callable, so an instance
    plugin overriding an xclim indicator by id counts as OGS."""
    from open_geo_service.openeo import earthkit_processes, plugin_processes, processes, xclim_processes

    indicator, override, wind = _process_named("tg_mean"), _process_named("tg_mean"), _process_named("wind_speed")
    monkeypatch.setattr(processes, "_load_standard_processes", lambda: [{"id": "abs"}])
    monkeypatch.setattr(xclim_processes, "scan", lambda: [indicator])
    monkeypatch.setattr(earthkit_processes, "scan", lambda: [wind])
    monkeypatch.setattr(
        plugin_processes, "load_plugin_processes", lambda: [("tg_mean", override), ("wind_speed", wind)]
    )

    listed = client.get("/processes").json()["processes"]
    assert {p["id"]: p["origin"] for p in listed} == {
        "load_collection": "core",
        "save_result": "core",
        "abs": "core",
        "tg_mean": "geoservice",
        "wind_speed": "earthkit",
    }
    assert client.get("/processes/wind_speed").json()["origin"] == "earthkit"
    # A field of the back-end's own, which openEO allows, with no prefix of ours (CLIM-2356).
    assert "ogs:" not in client.get("/processes").text + client.get("/processes/wind_speed").text
