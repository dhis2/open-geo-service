"""What `GET /data-sources/{id}` says about a derived data source's recipe, for its page to show."""

from __future__ import annotations

from typing import Any, Literal

from open_geo_service.data_registry import recipes


def recipe_view(template: dict[str, Any]) -> dict[str, Any] | None:
    """`recipe` on a derived data source, or None for a fetched one, which declares an ingestion plugin.

    ``workflow`` is the workflow its template names, and ``registered`` whether this instance
    has it. ``workflow`` is None for a template an openEO job wrote when it published a dataset
    with ``save_result``, which names no workflow. Such a template, one that names only its
    workflow, or one whose workflow is not registered, stops there: it cannot be run from its
    page. Otherwise ``parameters`` lists the workflow's parameters in the order it declares
    them, each with the ``value`` it is run with and where that comes from (``source``):
    ``recipe`` for a value the recipe fixes, ``default`` for the workflow's default, and
    ``input`` for the time range, which is the input's whole published
    coverage on every run. ``reads`` names the datasets its workflow loads, and ``missing``
    those it cannot load yet, as `POST /ingestions` refuses them (`missing_inputs`). When the
    workflow as it stands now cannot run the recipe, ``problem`` says why, as `POST /ingestions`
    does, and ``reads`` and ``missing`` are empty.
    """
    from open_geo_service.data_registry.services.datasets import is_fetched
    from open_geo_service.derivations.inputs import missing_inputs, recipe_inputs
    from open_geo_service.derivations.service import RecipeWorkflowError, recipe_workflow
    from open_geo_service.openeo.workflows import get_workflow
    from open_geo_service.pipelines.workflow import interval_parameters

    if is_fetched(template):
        return None
    workflow_id = recipes.producing_workflow(template)
    if workflow_id is None:
        return {"workflow": None, "registered": False}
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
    view.update(input=recipe.input, parameters=parameters)
    try:
        snapshot = recipe_workflow(recipe)
    except RecipeWorkflowError as exc:
        return {**view, "reads": [], "missing": {"absent": [], "drafts": []}, "problem": str(exc)}
    missing = missing_inputs(recipe, snapshot)
    return {
        **view,
        "reads": list(dict.fromkeys(found.dataset_id for found in recipe_inputs(recipe, snapshot))),
        "missing": {"absent": missing.absent, "drafts": missing.drafts},
    }


DerivationStatus = Literal["ready", "waiting_for_input", "missing_recipe", "missing_workflow", "invalid_workflow"]


def derivation_statuses(templates: list[dict[str, Any]]) -> dict[str, DerivationStatus]:
    """Whether each derived template in *templates* can be created now, and if not why, by id.

    In the order its page checks them: ``missing_workflow`` when this instance does not have
    its workflow, ``missing_recipe`` when its template names only the workflow,
    ``invalid_workflow`` when the workflow as it stands now cannot run the recipe (a workflow it
    calls is gone, say, or it no longer publishes), ``waiting_for_input`` while its workflow
    cannot load a dataset it reads (`missing_inputs`), otherwise ``ready``, when its page enables
    **Create dataset**. Only the inputs of recipes that can run are looked up, so a list without
    one reads no dataset at all.
    """
    from open_geo_service.derivations.inputs import missing_inputs
    from open_geo_service.derivations.service import RecipeWorkflowError, recipe_workflow
    from open_geo_service.openeo.workflows import get_workflow

    statuses: dict[str, DerivationStatus] = {}
    for template in templates:
        workflow_id = recipes.producing_workflow(template)
        if workflow_id is None:
            continue
        recipe = recipes.recipe(template)
        status: DerivationStatus
        if get_workflow(workflow_id) is None:
            status = "missing_workflow"
        elif recipe is None:
            status = "missing_recipe"
        else:
            try:
                snapshot = recipe_workflow(recipe)
            except RecipeWorkflowError:
                status = "invalid_workflow"
            else:
                status = "waiting_for_input" if missing_inputs(recipe, snapshot) else "ready"
        statuses[str(template["id"])] = status
    return statuses
