"""What a recipe reads, and which of it its workflow cannot load yet.

The inputs come from the workflow itself, with the recipe's arguments and the workflow's
defaults filled in, so a dataset the workflow names on its own is found as surely as one the
recipe passes. The Data sources list, the recipe on the page and `POST /ingestions` all ask
`missing_inputs`, so none of them can call a recipe ready that its job would fail to load.
"""

from __future__ import annotations

from collections.abc import Container, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from open_geo_service.data_registry.recipes import OUTPUT_PARAMETER, Recipe

LoadProcess = Literal["load_collection", "load_table", "load_features"]
_LOAD_PROCESSES: frozenset[str] = frozenset({"load_collection", "load_table", "load_features"})


@dataclass(frozen=True)
class RecipeInput:
    """A dataset the recipe's workflow loads, and the process that loads it."""

    process: LoadProcess
    dataset_id: str


def recipe_inputs(recipe: Recipe) -> list[RecipeInput]:
    """Every dataset the recipe's workflow loads, in graph order and once each; none without its workflow.

    Workflows it calls are inlined first, and a feature collection bound with ``from_features``
    counts as read by `load_features`, which is how the job reads it.
    """
    from open_geo_service.features.bindings import iter_feature_references
    from open_geo_service.openeo.execution import _resolve_workflow_parameters
    from open_geo_service.openeo.workflows import freeze_process_graph, get_workflow
    from open_geo_service.pipelines.workflow import parameters

    record = get_workflow(recipe.workflow)
    if record is None:
        return []
    values = {str(p["name"]): p["default"] for p in parameters(record) if "default" in p}
    values.update(recipe.arguments)
    values[OUTPUT_PARAMETER] = recipe.output
    graph = _resolve_workflow_parameters(freeze_process_graph(record.process_graph), values)
    found = list(_loads(graph))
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


@dataclass(frozen=True)
class Loadable:
    """What each load process can read on this instance now, and every dataset it holds."""

    collections: Mapping[str, Any]
    """Published rasters and feature collections, as `load_collection` loads them, by id."""
    tables: Container[str]
    """Published table datasets, as `load_table` loads them."""
    features: Container[str]
    """Ingested feature collections, published or not, as `load_features` loads them."""
    held: Container[str]
    """Every dataset with a record, so an input that is not loadable is told apart as absent or a draft."""

    def can_load(self, found: RecipeInput) -> bool:
        readable = {"load_collection": self.collections, "load_table": self.tables, "load_features": self.features}
        return found.dataset_id in readable[found.process]


def loadable_now() -> Loadable:
    """`Loadable` as this instance holds it now."""
    from open_geo_service.features.services import registered_collections
    from open_geo_service.ingestions.services import (
        group_datasets,
        openeo_collection_artifacts_by_dataset,
        published_table_artifacts_by_dataset,
    )

    return Loadable(
        collections=openeo_collection_artifacts_by_dataset(),
        tables=published_table_artifacts_by_dataset(),
        features=registered_collections(),
        held=group_datasets(),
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


def missing_inputs(recipe: Recipe, loadable: Loadable | None = None) -> MissingInputs:
    """The datasets the recipe reads that ``loadable`` says cannot be loaded; read now when not given.

    Only whether each can be loaded: whether it covers the range the recipe needs is found when
    the workflow loads it.
    """
    can = loadable_now() if loadable is None else loadable
    blocked = list(dict.fromkeys(found.dataset_id for found in recipe_inputs(recipe) if not can.can_load(found)))
    return MissingInputs(
        absent=[dataset_id for dataset_id in blocked if dataset_id not in can.held],
        drafts=[dataset_id for dataset_id in blocked if dataset_id in can.held],
    )
