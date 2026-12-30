"""What a recipe reads, and which of it its workflow cannot load yet.

The inputs come from the workflow itself, with the recipe's arguments and the workflow's
defaults filled in, so a dataset the workflow names on its own is found as surely as one the
recipe passes. The list of data sources, the recipe on the page and `POST /ingestions` all ask
`missing_inputs`, so none of them can call a recipe ready that its job would fail to load.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from open_geo_service.data_registry.recipes import OUTPUT_PARAMETER, Recipe
from open_geo_service.openeo.schemas import WorkflowRecord

LoadProcess = Literal["load_collection", "load_table", "load_features"]
_LOAD_PROCESSES: frozenset[str] = frozenset({"load_collection", "load_table", "load_features"})


@dataclass(frozen=True)
class RecipeInput:
    """A dataset the recipe's workflow loads, and the process that loads it."""

    process: LoadProcess
    dataset_id: str


def recipe_inputs(recipe: Recipe, workflow: WorkflowRecord) -> list[RecipeInput]:
    """Every dataset the recipe reads when run by ``workflow``, once each.

    ``workflow`` is the snapshot a run submits (`derivations.service.recipe_workflow`), with the
    workflows it calls already inlined. Its ``refresh_on`` dataset first, then each one the
    workflow loads, in graph order. A feature collection bound with ``from_features`` counts as
    read by `load_features`, which is how the job reads it.
    """
    from open_geo_service.features.bindings import iter_feature_references
    from open_geo_service.openeo.execution import _resolve_workflow_parameters
    from open_geo_service.pipelines.workflow import parameters

    values = {str(p["name"]): p["default"] for p in parameters(workflow) if "default" in p}
    values.update(recipe.arguments)
    values[OUTPUT_PARAMETER] = recipe.output
    graph = _resolve_workflow_parameters(workflow.process_graph, values)
    # The dataset ``refresh_on`` names gives each run its range, so it is read whether or not
    # the workflow loads it.
    found = [RecipeInput("load_collection", recipe.input)] if recipe.input is not None else []
    found.extend(_loads(graph))
    found.extend(RecipeInput("load_features", collection) for collection in iter_feature_references(graph))
    return list(dict.fromkeys(found))


def _loads(value: Any) -> Iterator[RecipeInput]:
    """Each load node in a graph, its callbacks included, whose ``id`` is a dataset id."""
    if isinstance(value, Mapping):
        process = value.get("process_id")
        arguments = value.get("arguments")
        if process in _LOAD_PROCESSES and isinstance(arguments, Mapping):
            dataset_id = arguments.get("id")
            if isinstance(dataset_id, str):
                yield RecipeInput(process, dataset_id)
        for item in value.values():
            yield from _loads(item)
    elif isinstance(value, list):
        for item in value:
            yield from _loads(item)


def _can_load(found: RecipeInput) -> bool:
    """Whether the process reading ``found`` can load it now, from that dataset's own records."""
    from open_geo_service.ingestions.schemas import ArtifactFormat
    from open_geo_service.ingestions.services import (
        dataset_artifacts,
        openeo_collection_artifact,
        published_table_artifact,
    )

    if found.process == "load_collection":
        return openeo_collection_artifact(found.dataset_id) is not None
    if found.process == "load_table":
        return published_table_artifact(found.dataset_id) is not None
    return any(
        record.format == ArtifactFormat.GEOPARQUET and record.features is not None
        for record in dataset_artifacts(found.dataset_id)
    )


@dataclass(frozen=True)
class MissingInputs:
    """The datasets a recipe reads that its workflow cannot load yet."""

    absent: list[str]
    """Not held at all: ingest or create them."""
    drafts: list[str]
    """Held, but only as a draft, which `load_collection` and `load_table` do not read: publish them."""

    def __bool__(self) -> bool:
        return bool(self.absent or self.drafts)


def missing_inputs(recipe: Recipe, workflow: WorkflowRecord) -> MissingInputs:
    """The datasets the recipe reads, run by ``workflow`` (`recipe_inputs`), that cannot be loaded now.

    Each is looked up on its own, so nothing outside the recipe is read. Only whether each can
    be loaded: whether it covers the range the recipe needs is found when the workflow loads it.
    """
    from open_geo_service.ingestions.services import dataset_artifacts

    blocked = list(dict.fromkeys(found.dataset_id for found in recipe_inputs(recipe, workflow) if not _can_load(found)))
    held = {dataset_id for dataset_id in blocked if dataset_artifacts(dataset_id)}
    return MissingInputs(
        absent=[dataset_id for dataset_id in blocked if dataset_id not in held],
        drafts=[dataset_id for dataset_id in blocked if dataset_id in held],
    )
