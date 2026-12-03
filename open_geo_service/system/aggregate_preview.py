"""The dataset page's "Values per area" panel: a raster's values per area of a feature collection (CLIM-2124).

The page builds the process graph here and runs it through `POST /result`, which stores nothing:
a preview leaves no pipeline, job or file behind. The browser changes only the collection, the
range and the statistic in it before sending (`AREAS`, `LOAD` and `ZONAL` name the nodes), and
draws the CSV it gets back as a table and a map. See docs/web_interface.md, Values per area.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from open_geo_service.auth.middleware import current_viewer
from open_geo_service.auth.tokens import Tier, authentication_on
from open_geo_service.shared.classes import classification_from_template
from open_geo_service.shared.time import parse_period_string_to_datetime

PREVIEW_PERIODS = 12
"""Periods a preview covers unless the user changes the range, ending at the dataset's latest.

A preview runs while the page waits, and its cost is in the grid, not the periods: 12 periods of
a 5 km grid take under a second, one year of a 100 m grid nearly two (docs/web_interface.md). The
fine grids are the yearly and categorical datasets, so those start with their latest period only
(`_default_periods`)."""

LOAD, AREAS, ZONAL = "load", "areas", "zonal"
"""Nodes of the preview graph the page fills in."""

STATISTICS = ("mean", "min", "max", "sum", "median")
"""What a continuous dataset can be summarised by over an area, mean first as the default."""

CLASS_SHARE = "share"
"""A categorical dataset's statistic: the share of each area in each class. Other class
reducers give a class code, or need a weights raster, which the preview does not offer."""


def preview_panel(record: Any, template: dict[str, Any] | None) -> dict[str, Any] | None:
    """What the panel needs, or None for a dataset it is not offered on: one not a published raster.

    The collections are every published feature collection, which `load_collection` reads.
    """
    if record.item_type != "coverage" or record.publication.status != "published":
        return None
    from open_geo_service.features.services import registered_collections

    published = [
        (collection_id, collection)
        for collection_id, collection in sorted(registered_collections().items())
        if collection.publication.status == "published"
    ]
    collections = [
        {
            "id": collection_id,
            "name": collection.dataset_name or collection_id,
            "id_property": collection.features.id_property if collection.features else "id",
            "bbox": _bbox(collection),
        }
        for collection_id, collection in published
    ]
    categorical = classification_from_template(template or {}) is not None
    statistics = [CLASS_SHARE] if categorical else list(STATISTICS)
    first, last = _dates(record.extent.temporal.start), _dates(record.extent.temporal.end)
    periods = _default_periods(record.period_type, categorical)
    start = _default_start(first, last, record.period_type, periods)
    return {
        "tables": kept_tables(record.dataset_id),
        "collections": collections,
        "statistics": statistics,
        "categorical": categorical,
        "unit": record.units or "",
        "first": first.isoformat() if first else "",
        "last": last.isoformat() if last else "",
        "start": start.isoformat() if start else "",
        "periods": periods,
        "may_run": may_run_previews(),
        "graph": preview_graph(
            record.dataset_id,
            published[0][0] if published else "",
            start.isoformat() if start else None,
            last.isoformat() if last else None,
            statistics[0],
            categorical=categorical,
        ),
    }


def preview_graph(
    dataset_id: str,
    collection_id: str,
    start: str | None,
    end: str | None,
    statistic: str,
    *,
    categorical: bool,
) -> dict[str, Any]:
    """The process graph a preview runs: the dataset per area of the collection, saved as CSV.

    Area-weighted, as `aggregate_by_features`; a categorical dataset goes through
    `aggregate_spatial_classes`, which `aggregate_spatial_weighted` refuses it for.
    """
    load: dict[str, Any] = {"id": dataset_id}
    if start and end:
        load["temporal_extent"] = [start, end]
    return {
        LOAD: {"process_id": "load_collection", "arguments": load},
        AREAS: {"process_id": "load_collection", "arguments": {"id": collection_id}},
        ZONAL: {
            "process_id": "aggregate_spatial_classes" if categorical else "aggregate_spatial_weighted",
            "arguments": {"data": {"from_node": LOAD}, "geometries": {"from_node": AREAS}, "reducer": statistic},
        },
        "save": {
            "process_id": "save_result",
            "arguments": {"data": {"from_node": ZONAL}, "format": "CSV"},
            "result": True,
        },
    }


def kept_tables(dataset_id: str) -> list[dict[str, str]]:
    """The published table datasets computed from *dataset_id*, as their provenance records it.

    Already computed, so the panel links them before offering to compute values again. Only
    those the viewer may read: the published listing leaves out the others.
    """
    from open_geo_service.ingestions.services import published_table_artifacts_by_dataset, recorded_inputs

    return [
        {"id": table_id, "name": table.dataset_name or table_id}
        for table_id, table in sorted(published_table_artifacts_by_dataset().items())
        if any(source["collection_id"] == dataset_id for source in recorded_inputs(table))
    ]


def may_run_previews() -> bool:
    """Whether the viewer may run a preview: `POST /result` takes a signed-in user (`auth/route_table.py`)."""
    return not authentication_on() or current_viewer().tier >= Tier.AUTHENTICATED


def _dates(period: str | None) -> date | None:
    """The first day of a period as a dataset's extent names it, such as `2025-01`, or None."""
    if not period:
        return None
    try:
        return parse_period_string_to_datetime(period).date()
    except ValueError:
        return None


def _default_periods(period_type: str | None, categorical: bool) -> int:
    """How many periods a preview starts with: the latest only for a yearly or categorical dataset."""
    return 1 if categorical or period_type == "yearly" else PREVIEW_PERIODS


def _default_start(first: date | None, last: date | None, period_type: str | None, periods: int) -> date | None:
    """The start of the last *periods* periods, or the dataset's first when it has fewer."""
    from open_geo_service.tables.store import start_of_period

    if first is None or last is None:
        return first
    start = start_of_period(last, period_type)
    for _ in range(periods - 1):
        # The period before starts at the start of the one holding the day before.
        start = start_of_period(start - timedelta(days=1), period_type)
    return max(first, start)


def _bbox(collection: Any) -> list[float] | None:
    """The collection's extent as [west, south, east, north], for the map to fit."""
    coverage = getattr(collection, "coverage", None)
    spatial = getattr(coverage, "spatial", None)
    if spatial is None:
        return None
    return [spatial.xmin, spatial.ymin, spatial.xmax, spatial.ymax]
