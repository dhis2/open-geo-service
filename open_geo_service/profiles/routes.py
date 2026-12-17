"""Profiles per feature: their definitions, one feature's values as JSON, and a collection's file (CLIM-1764).

The JSON holds data, not presentation: each card's latest value, its comparison and the
difference, and the series behind its chart, with the display keys of the definition (label,
unit, chart) for a client to lay out. Only readers of every table a profile reads, and of its
feature collection, may read it: the tables are checked here, the collection by the router's
`readable_path_dataset` dependency on the `collection_id` path parameter.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

from open_geo_service import storage
from open_geo_service.ingestions import access
from open_geo_service.profiles import build
from open_geo_service.profiles.definitions import Card, Profile, list_profiles
from open_geo_service.shared.geoparquet import PARQUET_MEDIA_TYPE
from open_geo_service.shared.urls import absolute_url
from open_geo_service.tables.store import period_label

router = APIRouter()


@router.get("")
def list_profile_definitions() -> list[dict[str, Any]]:
    """Every profile: its feature collections, sections and cards, with their display keys."""
    return [_definition(profile) for profile in _profiles()]


@router.get("/{profile_id}")
def get_profile_definition(profile_id: str, request: Request) -> dict[str, Any]:
    """A profile's definition, and for each of its feature collections whether its file is built."""
    profile = _profile_or_404(profile_id)
    return {
        **_definition(profile),
        "collections": [
            {
                "id": collection_id,
                "built": build.built_metadata(profile, collection_id) is not None,
                "data": absolute_url(request, f"/profiles/{profile.id}/{collection_id}/data.parquet"),
            }
            for collection_id in profile.features
        ],
    }


@router.get("/{profile_id}/{collection_id}/data.parquet", response_class=FileResponse)
# HEAD as well, for a client that sizes the file before reading ranges of it.
@router.head("/{profile_id}/{collection_id}/data.parquet", response_class=FileResponse, include_in_schema=False)
def download_profile(profile_id: str, collection_id: str) -> Response:
    """Serve the Parquet file holding the profile's values for every feature of the collection.

    Sorted by feature in row groups of a few features each, so a client reading ranges reads
    one feature's rows without the rest.
    """
    profile = _readable_profile(profile_id, collection_id)
    _built(profile, collection_id)
    path = build.file_path(profile, collection_id)
    return storage.file_response(path, media_type=PARQUET_MEDIA_TYPE, filename=f"{profile_id}-{collection_id}.parquet")


# `path`: a feature id may hold a slash, as an OpenStreetMap id (`node/123`) does.
@router.get("/{profile_id}/{collection_id}/features/{feature_id:path}")
def get_feature_profile(profile_id: str, collection_id: str, feature_id: str, request: Request) -> dict[str, Any]:
    """One feature's profile: per card the latest value, its comparison and their difference, and its series.

    A card split `by` a column gives, for each period, its `parts`: one value, comparison and
    difference per value of that column, with its label.

    A card whose table is not published, cannot be read as values per feature, or has no value
    for this feature is listed under `left_out` with the reason, not in its section.
    """
    profile = _readable_profile(profile_id, collection_id)
    metadata = _built(profile, collection_id)
    rows = build.read_feature(profile, collection_id, feature_id).to_pylist()
    if not rows:
        detail = f"Feature '{feature_id}' has no values in profile '{profile_id}' for '{collection_id}'"
        raise HTTPException(status_code=404, detail=detail)
    by_card: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_card.setdefault(row["card"], []).append(row)
    built: dict[str, dict[str, Any]] = metadata["cards"]
    left_out: list[dict[str, str]] = []
    sections: list[dict[str, Any]] = []
    for section in profile.sections:
        cards: list[dict[str, Any]] = []
        for card in section.cards:
            facts = built.get(card.id)
            card_rows = by_card.get(card.id, [])
            if facts is None:
                left_out.append({"card": card.id, "table": card.table, "reason": "the profile is being rebuilt"})
            elif facts["left_out"]:
                left_out.append({"card": card.id, "table": card.table, "reason": facts["left_out"]})
            elif all(row["value"] is None for row in card_rows):
                # No rows, or rows without a value: a place outside what the table covers.
                left_out.append({"card": card.id, "table": card.table, "reason": "no values for this feature"})
            else:
                cards.append(_card(card, facts, card_rows, request))
        sections.append({"title": section.title, "cards": cards})
    return {
        "profile": profile.id,
        "title": profile.title,
        "collection": collection_id,
        "feature_id": feature_id,
        "sections": sections,
        "left_out": left_out,
        "links": [
            {"rel": "data", "href": absolute_url(request, f"/profiles/{profile.id}/{collection_id}/data.parquet")}
        ],
    }


def _card(card: Card, facts: dict[str, Any], rows: list[dict[str, Any]], request: Request) -> dict[str, Any]:
    """A card's JSON: one value per period, or for a card split `by` a column, one per part and period."""
    period_type = facts["period_type"]

    def period(start: date | None) -> dict[str, Any]:
        return {"period": period_label(start, period_type) if start is not None else None, "period_start": start}

    def values(row: dict[str, Any]) -> dict[str, Any]:
        value, comparison = row["value"], row["comparison"]
        difference = value - comparison if value is not None and comparison is not None else None
        return {"value": value, "comparison": comparison, "difference": difference}

    def part(row: dict[str, Any]) -> dict[str, Any]:
        return {"part": row["part"], "label": card.part_labels.get(row["part"], row["part"]), **values(row)}

    if card.by is None:
        series = [{**period(row["period_start"]), **values(row)} for row in rows]
        latest = next((point for point in reversed(series) if point["value"] is not None), None)
    else:
        # Parts in the order `part_labels` lists them, then any other in the file's order.
        listed = {name: index for index, name in enumerate(card.part_labels)}
        by_period: dict[date | None, list[dict[str, Any]]] = {}
        for row in sorted(
            rows,
            key=lambda row: (
                row["period_start"] is not None,
                row["period_start"],
                listed.get(row["part"], len(listed)),
            ),
        ):
            by_period.setdefault(row["period_start"], []).append(row)
        series = [{**period(start), "parts": [part(row) for row in group]} for start, group in by_period.items()]
        latest = next(
            (point for point in reversed(series) if any(item["value"] is not None for item in point["parts"])), None
        )
    units = [row["unit"] for row in rows if row["unit"]]
    return {
        "id": card.id,
        "table": card.table,
        "compare_to": card.compare_to,
        "label": card.label or facts["table_name"] or card.table,
        "unit": card.unit or (units[-1] if units else facts["unit"]),
        "chart": card.chart,
        "by": card.by,
        "period_type": period_type,
        "latest": latest,
        "series": series,
        "notes": facts["notes"],
        "links": [{"rel": "source", "href": absolute_url(request, f"/datasets/{card.table}")}]
        + (
            [{"rel": "comparison", "href": absolute_url(request, f"/datasets/{card.compare_to}")}]
            if card.compare_to
            else []
        ),
    }


def _definition(profile: Profile) -> dict[str, Any]:
    return {
        "id": profile.id,
        "title": profile.title,
        "description": profile.description,
        "features": list(profile.features),
        "sections": [
            {
                "title": section.title,
                "cards": [
                    {
                        "id": card.id,
                        "table": card.table,
                        "compare_to": card.compare_to,
                        "label": card.label,
                        "unit": card.unit,
                        "chart": card.chart,
                        "by": card.by,
                        "part_labels": card.part_labels,
                    }
                    for card in section.cards
                ],
            }
            for section in profile.sections
        ],
    }


def _profiles() -> list[Profile]:
    try:
        return list_profiles()
    except ValueError as exc:
        raise HTTPException(status_code=500, detail=f"A profile definition is wrong: {exc}") from None


def _profile_or_404(profile_id: str) -> Profile:
    profile = next((profile for profile in _profiles() if profile.id == profile_id), None)
    if profile is None:
        raise HTTPException(status_code=404, detail=f"Profile '{profile_id}' not found")
    return profile


def _built(profile: Profile, collection_id: str) -> dict[str, Any]:
    """What the collection's file was built from; 404 until the current definition built one."""
    metadata = build.built_metadata(profile, collection_id)
    if metadata is None:
        raise HTTPException(status_code=404, detail=f"Profile '{profile.id}' is not built yet for '{collection_id}'")
    return metadata


def _readable_profile(profile_id: str, collection_id: str) -> Profile:
    """The profile, once the caller may read every table it reads; 404 for a collection it is not built for.

    The collection's own access is checked before, by the router's `readable_path_dataset` dependency.
    """
    profile = _profile_or_404(profile_id)
    if collection_id not in profile.features:
        raise HTTPException(status_code=404, detail=f"Profile '{profile_id}' is not built for '{collection_id}'")
    access.require_readable_inputs(profile.tables())
    return profile
