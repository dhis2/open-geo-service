"""Profile definitions (CLIM-1764): what a client lays a profile's values out with.

A profile's values are a table dataset with the profile's id, read, downloaded and restricted
as any table: `/tables/{profile_id}/rows` gives one feature's rows, each with its card's unit
and period type. These routes give the definition: its sections and cards with their display
keys, which change without a rebuild, so they are not in the table.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from open_geo_service.profiles import build
from open_geo_service.profiles.definitions import Card, Profile, list_profiles
from open_geo_service.shared.urls import absolute_url

router = APIRouter()


@router.get("")
def list_profile_definitions() -> list[dict[str, Any]]:
    """Every profile: its feature collections, sections and cards, with their display keys."""
    return [_definition(profile) for profile in _profiles()]


@router.get("/{profile_id}")
def get_profile_definition(profile_id: str, request: Request) -> dict[str, Any]:
    """A profile's definition, with links to its table dataset and its values."""
    profile = _profile_or_404(profile_id)
    return {
        **_definition(profile),
        "links": [
            {"rel": "dataset", "href": absolute_url(request, f"/datasets/{profile.id}")},
            {"rel": "data", "href": absolute_url(request, f"/tables/{profile.id}/data.parquet")},
        ],
    }


def _definition(profile: Profile) -> dict[str, Any]:
    """The definition, each card's label defaulting to its table's name."""
    return {
        "id": profile.id,
        "title": profile.title,
        "description": profile.description,
        "features": build.collections(profile),
        "sections": [
            {
                "title": section.title,
                "cards": [
                    {
                        "id": card.id,
                        "table": card.table,
                        "compare_to": card.compare_to,
                        "label": _label(card),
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


def _label(card: Card) -> str:
    """The card's label, else its table's name; the table's id when it is restricted or not published."""
    from open_geo_service.ingestions import access
    from open_geo_service.ingestions import services as ingestion_services

    if card.label is not None:
        return card.label
    if card.table in access.restricted_datasets():
        return card.table
    record = ingestion_services.published_table_artifact(card.table)
    return record.dataset_name if record is not None and record.dataset_name else card.table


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
