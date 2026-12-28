"""Datasets being added for the first time, or whose first attempt failed, for `GET /datasets` to name."""

from __future__ import annotations

from typing import Any

from open_geo_service.auth.tokens import Principal, Tier
from open_geo_service.ingestions import access, services
from open_geo_service.ingestions.latest_job import datasets_whose_latest_job_failed, datasets_with_active_jobs
from open_geo_service.ingestions.schemas import DatasetItemType, DatasetListResponse, PendingDataset


def list_datasets_with_pending(caller: Principal) -> DatasetListResponse:
    """The managed datasets, with those a job is adding and, for operators, those one failed to add."""
    # Read before the datasets: a job that ends in between has made its dataset by then.
    adding = datasets_with_active_jobs()
    listing = services.list_datasets()
    held = {item.dataset_id for item in listing.items} | {item.id for item in listing.restricted}
    failed: set[str] = set()
    if caller.tier is Tier.OPERATOR:
        failed = datasets_whose_latest_job_failed(caller, besides=adding | held)
    pending: list[PendingDataset] = []
    for dataset_id in sorted((adding | failed) - held):
        # A job also names what has no template: a table saved from an export, or one since removed.
        found = _template(dataset_id) if access.readable(dataset_id) else None
        if found is not None:
            item_type, template = found
            pending.append(
                PendingDataset(
                    id=dataset_id,
                    name=str(template.get("name") or dataset_id),
                    item_type=item_type,
                    status="adding" if dataset_id in adding else "failed",
                )
            )
    return listing.model_copy(update={"pending": pending})


def _template(dataset_id: str) -> tuple[DatasetItemType, dict[str, Any]] | None:
    """The data source with that id and its kind, looked up in the order `GET /data-sources/{id}` does."""
    from open_geo_service.data_registry.services import datasets
    from open_geo_service.features.templates import get_feature_template
    from open_geo_service.tables.templates import get_table_template

    if (raster := datasets.get_dataset(dataset_id)) is not None:
        return DatasetItemType.COVERAGE, raster
    if (feature := get_feature_template(dataset_id)) is not None:
        return DatasetItemType.FEATURE, feature
    if (table := get_table_template(dataset_id)) is not None:
        return DatasetItemType.TABLE, table
    return None
