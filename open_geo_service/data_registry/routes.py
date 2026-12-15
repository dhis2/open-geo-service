"""FastAPI router exposing the data source endpoints (`/data-sources`)."""

from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException

from open_geo_service.shared.classes import class_colors, classification_from_template
from open_geo_service.shared.licences import licence_summary

from .services import datasets

router = APIRouter()


def _with_ingestability(dataset: dict[str, Any]) -> dict[str, Any]:
    """A template plus the derived `ingestable` flag.

    Derived rather than declared, so a template author cannot get it wrong: it is read from
    the same `ingestion.plugin` that `create_artifact` requires. Without it the listing gives
    an operator no way to tell an ingestable template from one that cannot be, and the answer
    arrives as a failed ingest (CLIM-912).
    """
    return {
        **dataset,
        "itemType": "coverage",
        **_ingestability(dataset),
        **_license(dataset),
        **_classes(dataset),
    }


def _ingestability(template: dict[str, Any]) -> dict[str, Any]:
    """`ingestable`, and `ingestion_error` when the plugin a template declares cannot be loaded (CLIM-2043)."""
    ingestable, reason = datasets.ingestability(template)
    return {"ingestable": ingestable, **({"ingestion_error": reason} if reason else {})}


def _classes(template: dict[str, Any]) -> dict[str, Any]:
    """A categorical template's `classes`, each with the colour it is drawn in, declared or not."""
    classification = classification_from_template(template)
    if classification is None:
        return {}
    return {
        "classes": [
            {"value": item.value, "label": item.label, "color": color}
            for item, color in zip(classification.classes, class_colors(classification), strict=True)
        ]
    }


def _license(template: dict[str, Any]) -> dict[str, Any]:
    """`license` as the template declares it, read for its label, link and obligations."""
    return {"license": licence_summary(template.get("license"))}


def _feature_template_view(template: dict[str, Any], providers: dict[str, Any] | None = None) -> dict[str, Any]:
    """A feature collection template, marked as one, with whether its provider can fetch it.

    `itemType` tells the two kinds apart as it does on `GET /datasets`. For a feature template
    `ingestable` means its provider is available here, and it is fetched with
    `POST /features/{id}/refresh` rather than `POST /ingestions`.
    """
    from open_geo_service.features.services import is_refreshable

    return {
        **template,
        "itemType": "feature",
        "ingestable": is_refreshable(template, providers),
        **_license(template),
    }


@router.get("", response_model=list[dict[str, Any]])
def list_data_sources() -> list[dict[str, Any]]:
    """Return the available data sources from the registry, each flagged `ingestable`.

    Raster data sources come first, then feature collection data sources, each marked with
    `itemType` (`coverage` or `feature`), as datasets are on `GET /datasets`. A derived one,
    which declares `produced_by`, has `status`: whether its page can create it now, and if not
    why (`derivation_statuses`).
    """
    from open_geo_service.derivations.recipe_view import derivation_statuses
    from open_geo_service.features import providers as feature_providers
    from open_geo_service.features.services import usable_feature_templates

    templates = datasets.list_datasets()
    statuses = derivation_statuses(templates)
    rasters = [
        {**_with_ingestability(dataset), **({"status": statuses[dataset["id"]]} if dataset["id"] in statuses else {})}
        for dataset in templates
    ]
    providers = feature_providers.load_feature_providers()
    features = [_feature_template_view(template, providers) for template in usable_feature_templates()]
    from open_geo_service.tables.templates import list_table_templates

    return rasters + features + [_table_template_view(template) for template in list_table_templates()]


def _table_template_view(template: dict[str, Any]) -> dict[str, Any]:
    """A table template, marked as one; every table template declares a plugin."""
    return {
        **template,
        "itemType": "table",
        **_ingestability(template),
        **_license(template),
    }


def _ingest_form(template: dict[str, Any]) -> dict[str, Any]:
    """`ingest`: what an ingest form offers for a raster or table template, as its page does."""
    from open_geo_service.ingestions.ingest_range import PERIOD_FORMAT_HINTS, ingest_defaults

    hint = PERIOD_FORMAT_HINTS.get(str(template.get("period_type") or ""), "")
    return {"ingest": {**ingest_defaults(template, date.today()), "format_hint": hint}}


def _get_dataset_or_404(dataset_id: str) -> dict[str, Any]:
    """Look up a dataset template by ID or raise 404."""
    dataset = datasets.get_dataset(dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail=f"Data source '{dataset_id}' not found")
    return dataset


@router.get("/{dataset_id}", response_model=dict)
def get_data_source(dataset_id: str) -> dict[str, Any]:
    """Get a single data source by ID with derived coverage metadata.

    `license` is the template's licence as a label, link and obligations; a categorical
    template's `classes` each have the colour they are drawn in; and for a raster or
    table template `ingest`: the start and end an ingest form offers, whether the start is
    required, and the period format. A derived raster template, which declares no ingestion
    plugin, has `recipe` in place of `ingest`: what its page shows and whether it can run
    (`recipe_view`). One that names its workflow also has `status`, as on the list.
    """
    # Note: have to import inside function to avoid circular import
    from ..data_accessor.services.accessor import get_data_coverage

    if datasets.get_dataset(dataset_id) is None:
        # Not a raster template; a feature collection template is served from the same place.
        from open_geo_service.features import templates as feature_templates

        feature = feature_templates.get_feature_template(dataset_id)
        if feature is None:
            return _table_data_source(dataset_id)
        from open_geo_service.features.services import registered_collection

        # The counterpart of a raster template's coverage: whether the collection has been fetched.
        return {**_feature_template_view(feature), "has_data": registered_collection(dataset_id) is not None}
    dataset = _get_dataset_or_404(dataset_id)
    coverage = get_data_coverage(dataset)
    dataset.update(coverage)
    from open_geo_service.derivations.recipe_view import derivation_statuses, recipe_view

    recipe = recipe_view(dataset)
    if recipe is not None:
        # Computed over its input's whole range, so there is no ingest form to offer.
        status = derivation_statuses([dataset]).get(dataset_id)
        return {**_with_ingestability(dataset), "recipe": recipe, **({"status": status} if status else {})}
    return {**_with_ingestability(dataset), **_ingest_form(dataset)}


def _table_data_source(dataset_id: str) -> dict[str, Any]:
    """A table data source, with whether it has been ingested."""
    from open_geo_service.tables import store
    from open_geo_service.tables.templates import get_table_template

    template = get_table_template(dataset_id)
    if template is None:
        raise HTTPException(status_code=404, detail=f"Data source '{dataset_id}' not found")
    return {
        **_table_template_view(template),
        **_ingest_form(template),
        "has_data": store.latest_record(dataset_id) is not None,
    }
