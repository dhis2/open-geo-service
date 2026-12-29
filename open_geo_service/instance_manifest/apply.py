"""Make a running writer match a manifest, through its API.

Only what is missing or different is changed, so applying the same manifest twice changes
nothing the second time. Nothing the manifest leaves out is removed. A step that fails is
reported and the rest still runs (a dataset or pipeline whose workflow could not be stored
fails with its own reason), except that a dataset whose restriction could not be set is
not ingested, so it is never readable by more people than the manifest says.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from open_geo_service.ingestions.access_policy import DatasetAccess
from open_geo_service.instance_manifest.instance import Instance, InstanceError
from open_geo_service.instance_manifest.manifest import DatasetEntry, Manifest, ScheduleEntry
from open_geo_service.openeo.schemas import WorkflowRecord
from open_geo_service.pipelines.schemas import PipelineSpec
from open_geo_service.shared.time import normalize_period_string

Report = Callable[[str], None]
_ASYNC = {"Prefer": "respond-async"}
# What a step can meet besides a refusal: an answer that is not what this version expects, such
# as a stored pipeline whose spec no longer validates. Reported like a refusal, not a traceback.
_FAILURES = (InstanceError, ValueError, KeyError, TypeError)


def apply(
    manifest: Manifest, instance: Instance, *, dry_run: bool = False, report: Report = print, poll: float = 5.0
) -> list[str]:
    """Bring *instance* in line with *manifest* and return what failed; with *dry_run*, only say what would change.

    In order: stored workflows first, as recipes and pipelines name them; access policies
    next, so a dataset is restricted before its first version exists; then feature
    collections and datasets, a derived dataset once the datasets it is computed from are
    there; then sync schedules and pipelines, which name them. Each ingestion waits for its
    job, so one runs at a time.
    """
    step = _Steps(instance, dry_run=dry_run, report=report, poll=poll, restricted=_restricted(manifest))
    steps: list[tuple[str, Callable[[], None]]] = [
        ("Save workflows", lambda: step.workflows(manifest.workflows)),
        ("Set access", lambda: step.access(manifest.access)),
        ("Fetch feature collections", lambda: step.features(manifest.features)),
        ("Ingest datasets", lambda: step.datasets(manifest.datasets)),
        ("Save sync schedules", lambda: step.schedules(manifest.schedules)),
        ("Save pipelines", lambda: step.pipelines(manifest.pipelines)),
    ]
    for what, run in steps:
        try:
            run()
        except _FAILURES as exc:  # a listing the step reads first
            step.fail(what, exc)
    if not step.changed and not step.failed:
        report(
            "Nothing to change, but the instance lacks the periods named above."
            if step.lacks_periods
            else "Nothing to change: the instance matches the manifest."
        )
    return step.failed


class _Steps:
    def __init__(self, instance: Instance, *, dry_run: bool, report: Report, poll: float, restricted: set[str]) -> None:
        self.instance, self.dry_run, self.report, self.poll = instance, dry_run, report, poll
        self.failed: list[str] = []
        self.changed = False
        self.lacks_periods = False
        # Datasets whose access the manifest sets and the access step has not yet confirmed:
        # until it has, they are neither ingested nor scheduled, however that step ends.
        self.unprotected = restricted

    def fail(self, what: str, reason: object) -> None:
        self.failed.append(f"{what}: {reason}")
        self.report(f"{what} failed: {reason}")

    def _do(self, what: str, action: Callable[[], object]) -> bool:
        """Report *what*, then run *action* now unless this is a dry run; False when it failed."""
        self.changed = True
        self.report(f"{'Would ' + what[0].lower() + what[1:] if self.dry_run else what}")
        if self.dry_run:
            return True
        try:
            action()
        except _FAILURES as exc:
            self.failed.append(f"{what}: {exc}")
            self.report(f"  failed: {exc}")
            return False
        return True

    def _protected(self, dataset_id: str, what: str) -> bool:
        """False, and reported, when *dataset_id*'s access could not be set, so nothing may write it."""
        if dataset_id in self.unprotected:
            self.fail(what, "not done, as its access could not be restricted first")
            return False
        return True

    def _run_job(self, method: str, path: str, **kwargs: Any) -> None:
        response = self.instance.request(method, path, headers=_ASYNC, **kwargs)
        if response.status_code == 202:
            self.instance.wait(self.instance.location(response), poll=self.poll, report=lambda s: self.report(f"  {s}"))

    def workflows(self, records: list[WorkflowRecord]) -> None:
        """Store each workflow that is missing or differs, replacing a plugin workflow of the same id too."""
        if not records:
            return
        listed = {item["id"]: item for item in self.instance.get("/process_graphs").get("processes", [])}
        for record in records:
            current = listed.get(record.id)
            if current is not None and WorkflowRecord.model_validate(current) == record:
                continue
            what = f"{'Change' if current is not None and current.get('stored') else 'Store'} workflow {record.id}"
            if current is not None and not current.get("stored"):
                what += ", in place of the plugin workflow of that id"
            self._do(
                what,
                lambda: self.instance.request(
                    "PUT", f"/process_graphs/{record.id}", json=record.model_dump(mode="json", exclude_none=True)
                ),
            )

    def access(self, policies: dict[str, DatasetAccess]) -> None:
        for dataset_id, policy in policies.items():
            what = (
                f"Restrict {dataset_id} to {', '.join(policy.readers) or 'operators'}"
                if policy.mode == "restricted"
                else f"Lift the restriction on {dataset_id}"
            )
            try:
                current = DatasetAccess.model_validate(self.instance.get(f"/datasets/{dataset_id}/access"))
            except _FAILURES as exc:
                self.fail(what, exc)
                continue
            if current == policy or self._do(what, lambda: self._set_access(dataset_id, policy)):
                self.unprotected.discard(dataset_id)

    def _set_access(self, dataset_id: str, policy: DatasetAccess) -> None:
        self.instance.request("PUT", f"/datasets/{dataset_id}/access", json=policy.model_dump())

    def features(self, collections: list[str]) -> None:
        if not collections:
            return
        present = {item["dataset_id"] for item in self.instance.get("/datasets").get("items", [])}
        for collection_id in collections:
            what = f"Fetch feature collection {collection_id}"
            if collection_id not in present and self._protected(collection_id, what):
                self._do(what, lambda: self._run_job("POST", f"/features/{collection_id}/refresh"))

    def datasets(self, entries: list[DatasetEntry]) -> None:
        if not entries:
            return
        listing = self.instance.get("/datasets")
        self._report_missing_periods(entries, listing.get("items", []))
        present = {item["dataset_id"] for item in listing.get("items", [])}
        present |= {item.get("source_dataset_id") for item in listing.get("items", [])}
        present |= {item["id"] for item in listing.get("restricted", [])}
        pending = [
            entry for entry in entries if entry.id not in present and self._protected(entry.id, _ingest_label(entry))
        ]
        while pending:
            ready: list[DatasetEntry] = []
            for entry in list(pending):
                try:
                    if self._ready(entry):
                        ready.append(entry)
                except _FAILURES as exc:
                    pending.remove(entry)
                    self.fail(_ingest_label(entry), exc)
            if not ready:
                for entry in pending:
                    self.fail(f"Compute {entry.id}", "the datasets it is computed from are not all there")
                return
            for entry in ready:
                pending.remove(entry)
                self._do(_ingest_label(entry), lambda: self._ingest(entry))

    def _report_missing_periods(self, entries: list[DatasetEntry], items: list[dict[str, Any]]) -> None:
        """Name each dataset already held, and so left as it is, that starts later or ends earlier than its entry."""
        held = {item.get("source_dataset_id") or item["dataset_id"]: item for item in items}
        for entry in entries:
            item = held.get(entry.id, {})
            temporal = (item.get("extent") or {}).get("temporal") or {}
            start, end, period_type = temporal.get("start"), temporal.get("end"), item.get("period_type")
            if not (start and end and period_type):
                continue
            try:
                late = entry.start is not None and normalize_period_string(entry.start, period_type) < start
                early = entry.end is not None and normalize_period_string(entry.end, period_type) > end
            except ValueError as exc:
                self.fail(f"Compare the periods of {entry.id}", exc)
                continue
            if late or early:
                self.lacks_periods = True
                self.report(
                    f"Left {entry.id} as it is: it holds {start} to {end}, and the manifest asks for "
                    f"{entry.start or 'its first period'} to {entry.end or 'its latest period'}"
                )

    def _ready(self, entry: DatasetEntry) -> bool:
        """Whether *entry* can be ingested now: a derived dataset waits for its inputs, unless this is a dry run.

        Raises InstanceError for a derived dataset no recipe here can compute, in a dry run too.
        """
        source = self.instance.find(f"/data-sources/{entry.id}")
        status = None if source is None else source.get("status")
        if status == "missing_recipe":
            raise InstanceError(
                f"{entry.id} is derived, but its template names only its workflow, so it cannot be computed here: "
                "give the template a recipe, or run the workflow by hand"
            )
        if status in ("missing_workflow", "invalid_workflow"):
            raise InstanceError(f"{entry.id} is derived, and its recipe cannot run here ({status})")
        return self.dry_run or status != "waiting_for_input"

    def _ingest(self, entry: DatasetEntry) -> None:
        body = {"dataset_id": entry.id, "start": entry.start, "end": entry.end}
        self._run_job("POST", "/ingestions", json={key: value for key, value in body.items() if value is not None})

    def schedules(self, entries: list[ScheduleEntry]) -> None:
        if not entries:
            return
        current = {item["dataset_id"]: item for item in self.instance.get("/schedules").get("schedules", [])}
        for entry in entries:
            stored = current.get(entry.dataset_id)
            settings = entry.model_dump(exclude={"dataset_id"})
            if stored is None or any(stored.get(key) != value for key, value in settings.items()):
                # A sync writes the dataset, so it waits for the dataset's restriction too.
                if not self._protected(entry.dataset_id, f"Schedule a sync of {entry.dataset_id}"):
                    continue
            if stored is None:
                self._do(
                    f"Schedule a sync of {entry.dataset_id} at '{entry.cron}'",
                    lambda: self.instance.request("POST", "/schedules/sync", json=entry.model_dump()),
                )
            elif any(stored.get(key) != value for key, value in settings.items()):
                self._do(
                    f"Change the sync schedule of {entry.dataset_id}",
                    lambda: self.instance.request("PUT", f"/schedules/sync/{entry.dataset_id}", json=settings),
                )

    def pipelines(self, specs: list[PipelineSpec]) -> None:
        for spec in specs:
            try:
                stored = self.instance.find(f"/pipelines/{spec.id}")
                changed = stored is not None and PipelineSpec.model_validate(stored["spec"]) != spec
            except _FAILURES as exc:
                self.fail(f"Save pipeline {spec.id}", exc)
                continue
            if stored is None:
                self._do(f"Create pipeline {spec.id}", lambda: self._save_pipeline("POST", "/pipelines", spec))
            elif changed:
                body = {**spec.model_dump(mode="json"), "revision": stored.get("revision")}
                self._do(
                    f"Change pipeline {spec.id}",
                    lambda: self._save_pipeline("PUT", f"/pipelines/{spec.id}", spec, body=body),
                )

    def _save_pipeline(self, method: str, path: str, spec: PipelineSpec, *, body: dict[str, Any] | None = None) -> None:
        saved = self.instance.request(method, path, json=body or spec.model_dump(mode="json")).json()
        if spec.delivery.mode == "live" and not saved.get("approved"):
            self.report(f"  {spec.id} is live but delivers nothing until a dry run passes on this instance")


def _restricted(manifest: Manifest) -> set[str]:
    return {dataset_id for dataset_id, policy in manifest.access.items() if policy.mode == "restricted"}


def _ingest_label(entry: DatasetEntry) -> str:
    if entry.start is None and entry.end is None:
        return f"Ingest {entry.id}"
    return f"Ingest {entry.id} from {entry.start or 'its first period'} to {entry.end or 'its latest period'}"
