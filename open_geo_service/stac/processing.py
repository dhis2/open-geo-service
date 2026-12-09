"""How a collection computed by an openEO job was made, as STAC processing extension fields.

The fields sit on the instance's `processor` provider, as the extension accepts them on a
Collection only there, on an asset, or in summaries.
"""

from __future__ import annotations

from typing import Any

from open_geo_service import config
from open_geo_service.ingestions import services as ingestion_services
from open_geo_service.ingestions.schemas import ArtifactRecord


def processing_fields(artifact: ArtifactRecord) -> dict[str, Any]:
    """`processing:expression` and `processing:lineage` for *artifact*, or none when no job made it.

    The expression is the openEO process the job ran, which is self-contained for a derived dataset
    or a pipeline, since those run their workflow frozen with its arguments bound. The lineage
    says the same in one sentence: the inputs read and the processes run. The expression is left
    out when the instance sets `publish_processes: false` (`config.publishes_processes`), and when
    a process it runs is given a URL, which may carry a token or name a private service, as
    `load_stac` is. A URL in its links or description does not count.
    """
    provenance = artifact.provenance
    if provenance is None:
        return {}
    process = provenance.process
    inputs = [str(recorded["collection_id"]) for recorded in ingestion_services.recorded_inputs(artifact)]
    steps = _processes(process)
    if not inputs and not steps:
        return {}
    lineage = "Computed with openEO"
    if inputs:
        lineage += f" from {_join(inputs)}"
    if steps:
        lineage += f", running {_join(steps)}"
    fields: dict[str, Any] = {"processing:lineage": f"{lineage}."}
    if process is not None and config.publishes_processes() and not _passes_url(process):
        fields["processing:expression"] = {"format": "openeo", "expression": process}
    return fields


def _processes(process: dict[str, Any] | None) -> list[str]:
    """The processes of the graph's top-level nodes, once each, in the order the graph lists them."""
    graph = process.get("process_graph") if process is not None else None
    steps: list[str] = []
    for node in graph.values() if isinstance(graph, dict) else []:
        step = node.get("process_id") if isinstance(node, dict) else None
        if isinstance(step, str) and step not in steps:
            steps.append(step)
    return steps


def _passes_url(process: dict[str, Any]) -> bool:
    """Whether a node of *process* is given a URL as an argument, in a callback's graph too."""
    graph = process.get("process_graph")
    nodes = graph.values() if isinstance(graph, dict) else []
    return any(isinstance(node, dict) and _holds_url(node.get("arguments")) for node in nodes)


def _holds_url(value: Any) -> bool:
    """Whether *value*, an argument or any part of it, holds a string that is a URL."""
    if isinstance(value, str):
        return value.lower().startswith(("http://", "https://"))
    if isinstance(value, dict):
        return any(_holds_url(item) for item in value.values())
    if isinstance(value, list):
        return any(_holds_url(item) for item in value)
    return False


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
