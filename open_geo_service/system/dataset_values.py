"""What a dataset page shows of stored values: the datasets derived from it, and a table's values by period (CLIM-2124).

Both read what is stored and compute nothing. The datasets derived from a dataset are found
through their provenance. A table dataset's values are read from `/tables/{id}/rows` one period
at a time, by the page's script, from what the table's schema says its columns represent rather
than their names, so a table of any schema is shown: a pipeline's aggregates, a table template's
rows, per-class values. See docs/web_interface.md, The dataset page.
"""

from __future__ import annotations

from typing import Any

from open_geo_service.ingestions.schemas import ArtifactFormat

_KINDS = {ArtifactFormat.GEOPARQUET: "Feature collection", ArtifactFormat.PARQUET: "Table"}
"""What a derived dataset is, by its stored format; any other is a raster."""


def derived_datasets(dataset_id: str) -> list[dict[str, str]]:
    """The published datasets whose provenance names *dataset_id* as an input, of any kind.

    Only those the viewer may read: the published listing leaves out the others.
    """
    from open_geo_service.ingestions.services import recorded_inputs, stac_eligible_artifacts_by_dataset

    return [
        {"id": derived_id, "name": record.dataset_name or derived_id, "kind": _KINDS.get(record.format, "Raster")}
        for derived_id, record in sorted(stac_eligible_artifacts_by_dataset().items())
        if derived_id != dataset_id and any(source["collection_id"] == dataset_id for source in recorded_inputs(record))
    ]


def table_values(dataset_id: str) -> dict[str, Any] | None:
    """What the values panel on a table dataset's page needs, or None for a table it cannot show by period.

    None for a table without a period or a value column, or without rows. `columns` names the
    columns representing the feature, its name, its collection and the period, each "" where the
    schema has none; without a feature and collection column the panel shows a table, no map.
    `series` are the other key columns, such as class or reducer: the page offers a choice
    among the values a period's rows hold in each.
    """
    from open_geo_service.tables import store

    record = store.latest_record(dataset_id)
    if record is None:
        return None
    declared = store.schema_of(record)
    period = declared.represented_by("period_start")
    if period is None or not declared.values:
        return None
    days = store.periods(record)
    if not days:
        return None
    located = {
        declared.represented_by(meaning)
        for meaning in ("dataset_id", "collection_id", "collection_version", "feature_id", "period_start")
    }
    return {
        "periods": [{"start": day.isoformat(), "label": store.period_label(day, record.period_type)} for day in days],
        "columns": {
            "feature": declared.represented_by("feature_id") or "",
            "name": declared.represented_by("feature_name") or "",
            "collection": declared.represented_by("collection_id") or "",
            "period": period,
            "values": declared.values,
            "series": [column for column in declared.key if column not in located],
        },
        "units": {column: store.unit_of(record, column) or "" for column in declared.values},
    }
