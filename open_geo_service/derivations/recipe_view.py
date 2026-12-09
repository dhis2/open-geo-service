"""What `GET /data-sources/{id}` says about a derived data source's recipe, for its page to show."""

from __future__ import annotations

from typing import Any

from open_geo_service.data_registry import recipes


def recipe_view(template: dict[str, Any]) -> dict[str, Any] | None:
    """`recipe` on a derived data source, or None for one that is not derived.

    ``workflow`` is the workflow its template names, and ``registered`` whether this instance
    has it. A template that names only its workflow, or whose workflow is not registered, stops
    there: it cannot be run from its page. Otherwise ``parameters`` lists the workflow's
    parameters in the order it declares them, each with the ``value`` it is run with and where
    that comes from (``source``): ``recipe`` for a value the recipe fixes, ``default`` for the
    workflow's default, and ``input`` for the time range, which is the input's whole published
    coverage on every run. ``reads`` names the data sources the recipe reads, and ``missing``
    those it cannot load yet, as `POST /ingestions` refuses them (`unpublished_inputs`).
    """
    from open_geo_service.data_registry.services import datasets
    from open_geo_service.derivations.service import unpublished_inputs
    from open_geo_service.openeo.workflows import get_workflow
    from open_geo_service.pipelines.workflow import interval_parameters

    workflow_id = recipes.producing_workflow(template)
    if workflow_id is None:
        return None
    recipe = recipes.recipe(template)
    workflow = get_workflow(workflow_id)
    view: dict[str, Any] = {"workflow": workflow_id, "registered": workflow is not None}
    if recipe is None or workflow is None:
        return view
    open_intervals = set(interval_parameters(workflow)) - set(recipe.arguments)
    parameters: list[dict[str, Any]] = []
    for parameter in workflow.parameters:
        name = str(parameter.get("name"))
        described = {"name": name, "description": str(parameter.get("description") or "")}
        if name == recipes.OUTPUT_PARAMETER:
            continue
        if name in recipe.arguments:
            parameters.append({**described, "value": recipe.arguments[name], "source": "recipe"})
        elif name in open_intervals:
            parameters.append({**described, "value": None, "source": "input"})
        elif "default" in parameter:
            parameters.append({**described, "value": parameter["default"], "source": "default"})
    missing = unpublished_inputs(recipe)
    return {
        **view,
        "input": recipe.input,
        "reads": recipe.datasets({str(t["id"]) for t in datasets.list_datasets()}),
        "parameters": parameters,
        "missing": {"absent": missing.absent, "drafts": missing.drafts},
    }
