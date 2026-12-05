"""Each feature's latest value of a table dataset, as its page previews it (`GET /tables/{id}/latest`)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from open_geo_service.tables import store

PREVIEW_ROWS = 10
"""Latest values a preview shows; the rows API serves all of them."""


class LatestValue(BaseModel):
    """One feature's value for the latest period it has one for."""

    feature_id: str
    feature: str = Field(description="The feature's name, or its id when the table names none.")
    period: str = Field(description="The period, named as raster datasets name theirs (`2026-01`).")
    series: str = Field(
        description=(
            "What tells the feature's values for one period apart, such as a reducer or a class: "
            "the key columns other than the feature and the period, joined. Empty when there are none."
        )
    )
    value: float | None = Field(description="The table's first value column; null for a missing value.")
    coverage: float | None = Field(
        default=None, description="The share of the feature the value covers, 0 to 1, where the table says."
    )


class TablePreview(BaseModel):
    """A table dataset's size and each feature's latest value, for its page."""

    dataset_id: str
    row_count: int = Field(description="Rows in the whole table.")
    values: list[LatestValue] | None = Field(
        description=(
            "The first features' latest values, by feature name. None for a table whose schema has no "
            "feature, period and value columns, which has no latest value per feature."
        )
    )
    more: int = Field(default=0, description="Latest values beyond those listed.")
    periods: list[str] = Field(
        default_factory=list, description="Every feature's latest period, each once, so a page can name a shared one."
    )
    unit: str | None = Field(default=None, description="The value column's unit, where the schema states one.")


def latest_preview(dataset_id: str) -> TablePreview | None:
    """Each feature's latest value of *dataset_id*, published or not; None for a table never written.

    A table with several value columns previews its first.
    """
    record = store.latest_record(dataset_id)
    if record is None:
        return None
    row_count = store.summarize(record).row_count
    if row_count == 0:
        return TablePreview(dataset_id=dataset_id, row_count=0, values=None)
    declared = store.schema_of(record)
    feature, period = declared.represented_by("feature_id"), declared.represented_by("period_start")
    latest = store.latest_values(record, PREVIEW_ROWS)
    if latest is None or feature is None or period is None or not declared.values or latest.row_count == 0:
        return TablePreview(dataset_id=dataset_id, row_count=row_count, values=None)
    value, name, coverage = (
        declared.values[0],
        declared.represented_by("feature_name"),
        declared.represented_by("coverage"),
    )
    # What tells a feature's values for one period apart: the key columns other than its feature and period.
    located = {
        declared.represented_by(meaning)
        for meaning in ("dataset_id", "collection_id", "collection_version", "feature_id", "period_start")
    }
    series_columns = [column for column in declared.key if column not in located]
    return TablePreview(
        dataset_id=dataset_id,
        row_count=row_count,
        values=[
            LatestValue(
                feature_id=str(row[feature]),
                feature=str((row[name] if name else None) or row[feature]),
                period=store.period_label(row[period], record.period_type),
                series=_series_label(row, series_columns),
                value=row[value],
                coverage=row[coverage] if coverage else None,
            )
            for row in latest.rows.to_pylist()
        ],
        more=max(latest.row_count - PREVIEW_ROWS, 0),
        periods=[store.period_label(start, record.period_type) for start in sorted(latest.periods)],
        unit=store.unit_of(record, value),
    )


def _series_label(row: dict[str, Any], columns: list[str]) -> str:
    """The values of *columns* in *row* that are set: text as it is, anything else after its column's name."""
    parts: list[str] = []
    for column in columns:
        item = row.get(column)
        if item is None:
            continue
        if isinstance(item, str):
            parts.append(item)
        elif isinstance(item, datetime):
            parts.append(f"{column} {item:%Y-%m-%d %H:%M}")
        else:
            parts.append(f"{column} {item}")
    return ", ".join(parts)
