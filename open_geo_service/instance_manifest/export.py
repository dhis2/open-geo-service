"""Write the manifest of a running instance from what its API reports."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from open_geo_service.ingestions.access_policy import DatasetAccess
from open_geo_service.instance_manifest.instance import Instance
from open_geo_service.instance_manifest.manifest import DatasetEntry, Manifest, ScheduleEntry
from open_geo_service.openeo.schemas import WorkflowRecord
from open_geo_service.pipelines.schemas import PipelineSpec

# A derived data source whose recipe another instance can run, now or once its inputs are there.
_COMPUTABLE = {"ready", "waiting_for_input"}


def export(instance: Instance, *, report: Callable[[str], None] = lambda _: None) -> Manifest:
    """The manifest of *instance*, read as an operator; *report* names each dataset left out, and why.

    It also warns when the instance needs sign-in for every read, which the manifest does not carry.

    Lists the workflows stored through the API, as plugin workflows come with the plugins, and
    the published datasets that came from a data source this instance has: a fetched
    one with the periods it covers, a derived one alone when its recipe can compute it. A
    dataset with a sync schedule is given no end, so the manifest ingests it up to the latest
    period wherever and whenever it is applied. The
    access policy of every dataset and feature collection listed is read, whatever else is
    left out, so a restriction is never lost.
    """
    if instance.reads_need_sign_in():
        report(
            "Warning: this instance needs sign-in for every read (authentication.require_for_read), which the "
            "manifest does not carry. Set it on the other instance too before applying, or anyone can read the "
            "datasets the manifest does not restrict"
        )
    workflows = [
        WorkflowRecord.model_validate(item)
        for item in instance.get("/process_graphs").get("processes", [])
        if item.get("stored")
    ]
    schedules = [
        ScheduleEntry.model_validate(_schedule_fields(item)) for item in instance.get("/schedules")["schedules"]
    ]
    synced = {entry.dataset_id for entry in schedules}
    listing = instance.get("/datasets").get("items", [])
    collections = instance.get("/features").get("items", [])
    access: dict[str, DatasetAccess] = {}
    for dataset_id in dict.fromkeys(
        [*(str(item["dataset_id"]) for item in listing), *(str(item["id"]) for item in collections)]
    ):
        policy = DatasetAccess.model_validate(instance.get(f"/datasets/{dataset_id}/access"))
        if policy.mode == "restricted":
            access[dataset_id] = policy

    datasets: dict[str, DatasetEntry] = {}
    for item in listing:
        if item.get("itemType") == "feature":
            continue  # listed under `features`
        dataset_id = str(item["dataset_id"])
        if (item.get("publication") or {}).get("status") != "published":
            report(f"Left out {dataset_id}: not published")
            continue
        source_id = str(item.get("source_dataset_id") or dataset_id)
        if source_id in datasets:
            continue
        source = instance.find(f"/data-sources/{source_id}")
        if source is None:
            report(f"Left out {dataset_id}: this instance has no data source '{source_id}' to ingest it from")
        elif "recipe" in source and source.get("status") not in _COMPUTABLE:
            status = source.get("status") or "its template names no workflow"
            report(f"Left out {dataset_id}: derived, and no recipe here can compute it ({status})")
        else:
            datasets[source_id] = _dataset_entry(source_id, source, item, synced=source_id in synced)

    features: list[str] = []
    for item in collections:
        if instance.find(f"/data-sources/{item['id']}") is None:
            report(f"Left out feature collection {item['id']}: it has no template to fetch it from")
        else:
            features.append(str(item["id"]))
    pipelines = [PipelineSpec.model_validate(item["spec"]) for item in instance.get("/pipelines").get("items", [])]
    return Manifest(
        workflows=workflows,
        datasets=list(datasets.values()),
        features=features,
        access=access,
        schedules=schedules,
        pipelines=pipelines,
    )


# Data sources whose range is chosen in calendar periods. A forecast is left without one, so it
# is ingested "from now" on the other instance rather than over a window that has passed; a
# climatology, a dataset without a time axis and a table take no range at all.
_RANGED = {"past", "spanning"}


def _dataset_entry(source_id: str, source: dict[str, Any], item: dict[str, Any], *, synced: bool) -> DatasetEntry:
    if "recipe" in source or (source.get("ingest") or {}).get("direction", "past") not in _RANGED:
        return DatasetEntry(id=source_id)
    temporal = (item.get("extent") or {}).get("temporal") or {}
    return DatasetEntry(id=source_id, start=temporal.get("start"), end=None if synced else temporal.get("end"))


def _schedule_fields(item: dict[str, Any]) -> dict[str, Any]:
    return {key: item[key] for key in ScheduleEntry.model_fields if key in item}
