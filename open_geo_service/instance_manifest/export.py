"""Write the manifest of a running instance from what its API reports."""

from __future__ import annotations

from typing import Any

from open_geo_service.ingestions.access_policy import DatasetAccess
from open_geo_service.instance_manifest.instance import Instance
from open_geo_service.instance_manifest.manifest import DatasetEntry, Manifest, ScheduleEntry
from open_geo_service.pipelines.schemas import PipelineSpec


def export(instance: Instance) -> Manifest:
    """The manifest of *instance*, read as an operator.

    Lists the published datasets that came from a data source this instance has: a fetched
    one with the periods it covers, a derived one alone. A dataset whose data source is gone,
    and a table a pipeline writes, cannot be ingested again, so they are left out.
    """
    datasets: list[DatasetEntry] = []
    access: dict[str, DatasetAccess] = {}
    seen: set[str] = set()
    for item in instance.get("/datasets").get("items", []):
        if (item.get("publication") or {}).get("status") != "published" or item.get("itemType") == "feature":
            continue  # a feature collection is listed under `features`
        source_id = str(item.get("source_dataset_id") or item["dataset_id"])
        source = instance.find(f"/data-sources/{source_id}")
        if source is None or source_id in seen:
            continue
        seen.add(source_id)
        datasets.append(_dataset_entry(source_id, source, item))
        policy = DatasetAccess.model_validate(instance.get(f"/datasets/{item['dataset_id']}/access"))
        if policy.mode == "restricted":
            access[str(item["dataset_id"])] = policy
    features = [
        str(item["id"])
        for item in instance.get("/features").get("items", [])
        if instance.find(f"/data-sources/{item['id']}") is not None
    ]
    schedules = [
        ScheduleEntry.model_validate(_schedule_fields(item)) for item in instance.get("/schedules")["schedules"]
    ]
    pipelines = [PipelineSpec.model_validate(item["spec"]) for item in instance.get("/pipelines").get("items", [])]
    return Manifest(datasets=datasets, features=features, access=access, schedules=schedules, pipelines=pipelines)


def _dataset_entry(source_id: str, source: dict[str, Any], item: dict[str, Any]) -> DatasetEntry:
    if "recipe" in source:
        return DatasetEntry(id=source_id)
    temporal = (item.get("extent") or {}).get("temporal") or {}
    return DatasetEntry(id=source_id, start=temporal.get("start"), end=temporal.get("end"))


def _schedule_fields(item: dict[str, Any]) -> dict[str, Any]:
    return {key: item[key] for key in ScheduleEntry.model_fields if key in item}
