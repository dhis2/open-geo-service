"""The Automation section: how schedules, derived dataset recipes and pipelines connect.

``GET /automation`` opens the section's first tab, the Pipelines page, ``GET /automation/graph``
returns the graph a pipeline's diagram is drawn from, as JSON, and ``GET /automation/recipes`` the
derived dataset recipes with their arguments; ``GET /automation/pipelines/{id}/diagram`` draws one
pipeline's diagram. The Pipelines and Schedules pages stay at their own
paths and show the section tabs.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel, Field

from open_geo_service.automation.graph import AutomationGraph, build_graph, draw_pipeline, pipeline_focus
from open_geo_service.pipelines import store as pipeline_store
from open_geo_service.shared.api_errors import error_responses
from open_geo_service.shared.urls import mount_prefix

router = APIRouter()


@router.get("", include_in_schema=False)
def automation_section(request: Request) -> RedirectResponse:
    """The section has no page of its own; it opens on Pipelines."""
    return RedirectResponse(f"{mount_prefix(request)}/pipelines")


@router.get("/graph", response_model=AutomationGraph)
def automation_graph() -> AutomationGraph:
    """Every configured path from a data source through schedules, recipes and pipelines, with latest status."""
    return build_graph()


class RecipeView(BaseModel):
    """A derived dataset's recipe, as a dataset template's ``produced_by`` declares it."""

    output: str = Field(description="The derived dataset the recipe produces.")
    workflow: str = Field(description="The workflow it runs.")
    arguments: dict[str, Any] = Field(description="The fixed arguments that define the product.")
    refresh_on: str | None = Field(default=None, description="The argument naming the dataset that drives it.")
    input: str | None = Field(
        default=None,
        description="The dataset whose updates compute it again; null when only an operator runs it.",
    )


@router.get("/recipes", response_model=list[RecipeView])
def automation_recipes() -> list[RecipeView]:
    """Every derived dataset recipe the dataset templates declare, whether or not its output exists yet."""
    from open_geo_service.derivations.service import list_recipes

    return [
        RecipeView(
            output=recipe.output,
            workflow=recipe.workflow,
            arguments=recipe.arguments,
            refresh_on=recipe.refresh_on,
            input=recipe.input,
        )
        for recipe in list_recipes()
    ]


@router.get(
    "/pipelines/{pipeline_id}/diagram",
    response_class=Response,
    responses={
        200: {
            "content": {"image/svg+xml": {"schema": {"type": "string"}}},
            "description": "The diagram, to place inline: its boxes link to their pages and its classes "
            "(`ag-*`) are styled by the page.",
        },
        204: {"description": "The pipeline has nothing to draw."},
        **error_responses(404),
    },
)
def pipeline_diagram(request: Request, pipeline_id: str) -> Response:
    """One pipeline's chain from the automation graph, from its data sources to its destination, as SVG."""
    record = pipeline_store.get_record(pipeline_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Unknown pipeline '{pipeline_id}'")
    chain = pipeline_focus(build_graph(), pipeline_id)
    svg = draw_pipeline(chain, pipeline_id, record.spec.workflow.id, mount_prefix(request), key=pipeline_id)
    if not svg:
        return Response(status_code=204)
    return Response(content=str(svg), media_type="image/svg+xml")
