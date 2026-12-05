"""A table dataset's size and whether the map draws it, as its page shows them (`GET /tables/{id}/summary`)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from open_geo_service.tables import store


class TableSummary(BaseModel):
    """A table dataset's size, and whether its values can be drawn over the features they report on."""

    dataset_id: str
    row_count: int = Field(description="Rows in the whole table.")
    reports_on_features: bool = Field(
        description=(
            "Whether a row is a value of one feature of a collection in one period, which the map viewer "
            "draws over the features once the table is published."
        )
    )


def table_summary(dataset_id: str) -> TableSummary | None:
    """The table's summary, published or not; None when no rows have been written for it."""
    record = store.latest_record(dataset_id)
    if record is None:
        return None
    return TableSummary(
        dataset_id=dataset_id,
        row_count=store.summarize(record).row_count,
        reports_on_features=store.schema_of(record).reports_on_features,
    )
