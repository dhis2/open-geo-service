"""Profiles per feature: their definitions, and what each build of a profile's table found (CLIM-1764).

A profile's values are a table dataset with the profile's id, read, downloaded and restricted
as any table: `/tables/{profile_id}/rows` gives one feature's rows. These routes give what a
client lays them out with: the definition's sections and cards with their display keys, and per
feature collection each card's period type and unit, or why it was left out.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from open_geo_service.profiles import build
from open_geo_service.profiles.definitions import Profile, list_profiles
from open_geo_service.shared.urls import absolute_url

router = APIRouter()


@router.get("")
def list_profile_definitions() -> list[dict[str, Any]]:
    """Every profile: its feature collections, sections and cards, with their display keys."""
    return [_definition(profile) for profile in _profiles()]


@router.get("/{profile_id}")
def get_profile_definition(profile_id: str, request: Request) -> dict[str, Any]:
    """A profile's definition, its table dataset, and for each feature collection what its build found.

    `cards` is null until the current definition is built for the collection. Each card has the
    name of the table it reads, its period type and unit, why it was `left_out` when it was, and
    `notes` on its comparison.
    """
    profile = _profile_or_404(profile_id)
    return {
        **_definition(profile),
        "collections": [
            {"id": collection_id, "cards": (build.built_cards(profile, collection_id) or {}).get("cards")}
            for collection_id in profile.features
        ],
        "links": [
            {"rel": "dataset", "href": absolute_url(request, f"/datasets/{profile.id}")},
            {"rel": "data", "href": absolute_url(request, f"/tables/{profile.id}/data.parquet")},
        ],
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
