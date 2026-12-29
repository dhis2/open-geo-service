"""The manifest file: its sections, and reading and writing it as YAML."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from open_geo_service.ingestions.access_policy import DatasetAccess
from open_geo_service.openeo.schemas import WorkflowRecord
from open_geo_service.pipelines.schemas import PipelineSpec


class DatasetEntry(BaseModel):
    """A dataset to hold, by the id of the data source it is ingested from.

    ``start`` and ``end`` are the periods to ingest, in the dataset's own form (``1990-01``).
    A derived dataset, computed by its recipe over its inputs' whole range, and a dataset
    without a time axis take neither.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    start: str | None = None
    end: str | None = None

    @field_validator("start", "end", mode="before")
    @classmethod
    def _as_written(cls, value: Any) -> Any:
        """A period as written: YAML reads an unquoted ``2024`` as a number and ``2024-01-31`` as a date."""
        return value if value is None or isinstance(value, str) else str(value)


class ScheduleEntry(BaseModel):
    """A dataset's sync schedule, as `POST /schedules/sync` takes it."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str = Field(min_length=1)
    cron: str = Field(min_length=1)
    publish: bool = True
    max_attempts: int = Field(default=3, ge=1)
    enabled: bool = True


class Manifest(BaseModel):
    """Everything an instance holds and runs that its configuration and plugins do not say."""

    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = Field(default=1, description="The manifest format's version.")
    workflows: list[WorkflowRecord] = Field(
        default_factory=list,
        description="Workflows stored through the API, which recipes and pipelines may name; not plugin workflows.",
    )
    datasets: list[DatasetEntry] = Field(default_factory=list)
    features: list[str] = Field(default_factory=list, description="Feature collections fetched from their template.")
    access: dict[str, DatasetAccess] = Field(
        default_factory=dict,
        description="Restricted datasets by id; a dataset not named follows the instance's policy.",
    )
    schedules: list[ScheduleEntry] = Field(default_factory=list)
    pipelines: list[PipelineSpec] = Field(default_factory=list)


_HEADER = """\
# Open Geo Service instance manifest: the stored workflows, datasets, feature collections, access
# policies, sync schedules and pipelines of an instance. `geoservice apply` makes a running instance match it.
"""


def read(path: Path) -> Manifest:
    """The manifest in the YAML file at *path*; ValueError, a ValidationError among them, when it is not one."""
    try:
        raw: Any = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ValueError(str(exc)) from exc
    return Manifest.model_validate(raw)


def dump(manifest: Manifest) -> str:
    """*manifest* as YAML, with a header saying what it is; empty sections are left out."""
    data = manifest.model_dump(mode="json", exclude_none=True)
    data = {key: value for key, value in data.items() if value}
    body: str = yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    return _HEADER + body
