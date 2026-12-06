"""The Automation section: how schedules, derived dataset recipes and pipelines connect.

``GET /automation`` opens the section's first tab, the Pipelines page, and ``GET /automation/graph``
returns the graph a pipeline's diagram is drawn from, as JSON.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from open_geo_service.automation.graph import AutomationGraph, build_graph
from open_geo_service.shared.urls import mount_prefix
from open_geo_service.system.app import APP_PATH

router = APIRouter()


@router.get("", include_in_schema=False)
def automation_section(request: Request) -> RedirectResponse:
    """The section has no page of its own; it opens on Pipelines."""
    return RedirectResponse(f"{mount_prefix(request)}{APP_PATH}/pipelines")


@router.get("/graph", response_model=AutomationGraph)
def automation_graph() -> AutomationGraph:
    """Every configured path from a data source through schedules, recipes and pipelines, with latest status."""
    return build_graph()
