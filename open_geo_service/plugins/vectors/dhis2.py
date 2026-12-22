"""DHIS2 organisation-unit feature provider (CLIM-1009).

Fetches an organisation-unit hierarchy from a configured DHIS2 connection (CLIM-840) and
returns it as a GeoJSON FeatureCollection -- the geometry source for a `provider: dhis2`
feature template.

Ships built-in -- a DHIS2 provider inside a DHIS2 geoservice is core -- but is written
against public names only (`open_geo_service.exports.dhis2.get_connection`,
`open_geo_service.features.providers.feature_provider`), so the same file would work
unchanged as an installed-package or `plugins_dir` plugin. That constraint is what keeps the
provider seam honest: if this provider needed a new hook, an external provider would have
needed it too.
"""

from __future__ import annotations

import logging
from contextlib import closing
from typing import Any, Protocol

from open_geo_service.exports.dhis2 import get_connection
from open_geo_service.features.providers import feature_provider

logger = logging.getLogger(__name__)

_GEOJSON_FIELDS = "id,displayName,geometry"
_SAMPLE_SIZE = 5


class _OrgUnitClient(Protocol):
    """The small part of the DHIS2 client used by this provider."""

    def get_org_units_geojson(self, **params: Any) -> dict[str, Any]: ...

    def get_organisation_units(self, **params: Any) -> Any: ...


# What each property of an organisation unit means. `parentGraph` and `groups` are passed on as
# DHIS2 sends them and left undescribed, as their form is not checked here.
_COLUMNS = {
    "id": "UID of the organisation unit in DHIS2.",
    "code": "Code of the organisation unit, when it has one.",
    "name": "Name of the organisation unit.",
    "displayName": "Name of the organisation unit: a copy of `name`, unless DHIS2 sent its own.",
    "level": "Level of the organisation unit in the hierarchy: 1 for the root, higher for each level below.",
    "parent": "UID of the parent organisation unit; the root has none.",
}


def _column_descriptions(params: object) -> dict[str, str]:
    """The same for every selection: `level` and `parent` choose units, not properties."""
    return _COLUMNS


@feature_provider("dhis2", columns=_column_descriptions)
def dhis2_org_units(connection: str, level: int | list[int] | None = None, parent: str | None = None) -> dict[str, Any]:
    """Return an organisation-unit hierarchy as a GeoJSON FeatureCollection.

    `connection` names a `dhis2_connections` entry (CLIM-840). `level` is one level or a list
    of them; without it, every level of the hierarchy is fetched. `parent` keeps the units
    below one organisation unit. Each feature's UID lands at `properties.id`, so a template
    using this provider declares `id_property: id`. DHIS2 itself puts the UID at the feature's
    top-level `id`; see `_normalise_feature` for why it is copied into `properties`.

    Org units with no geometry are DHIS2's own doing -- the `.geojson` endpoint omits them
    before this ever sees them -- so they are counted by a second, geometry-free request rather
    than silently unaccounted for; see `_fetch_org_units` for that accounting.
    """
    with closing(get_connection(connection)) as client:
        return _fetch_org_units(client, level=level, parent=parent)


def _fetch_org_units(client: _OrgUnitClient, *, level: int | list[int] | None, parent: str | None) -> dict[str, Any]:
    """The injectable body of `dhis2_org_units`, for testing without a live connection.

    Not reachable through a template's `params` -- YAML cannot carry a live client object --
    so a test calls this directly with a fake one, while a separate test proves the public
    function resolves and closes a real connection through `exports.dhis2.get_connection`.
    """
    levels = _requested_levels(level)

    # The metadata endpoint lists every selected unit, with or without geometry: the count of
    # units the GeoJSON endpoint leaves out, and the levels to ask it for when none are given,
    # since without `level` it returns level 1 only. Its `level` parameter takes one value and
    # it does not know the GeoJSON endpoint's `parent`, so both are written as filters. One
    # unpaged request, as a page of 50 would take hundreds of requests for a whole hierarchy.
    filters: list[str] = []
    if levels:
        filters.append(f"level:in:[{','.join(str(value) for value in levels)}]")
    if parent is not None:
        filters.append(f"path:like:/{parent}/")
    metadata_selection: dict[str, Any] = {"filter": filters} if filters else {}
    units = list(client.get_organisation_units(fields="id,displayName,level", paging="false", **metadata_selection))
    if not levels:
        levels = sorted({int(unit["level"]) for unit in units if unit.get("level") is not None})
        if not levels:
            raise ValueError(f"no DHIS2 organisation units found for parent={parent!r}")

    selection: dict[str, Any] = {"level": levels}
    if parent is not None:
        selection["parent"] = parent
    collection: dict[str, Any] = client.get_org_units_geojson(fields=_GEOJSON_FIELDS, **selection)
    features = collection.get("features", [])
    for feature in features:
        _normalise_feature(feature)
    _require_unique_ids(features)

    all_units = {str(unit["id"]): unit.get("displayName") for unit in units}
    returned_ids = {feature["properties"]["id"] for feature in features}
    missing = {uid: name for uid, name in all_units.items() if uid not in returned_ids}
    if missing:
        sample = ", ".join(f"{uid} ({name})" for uid, name in list(missing.items())[:_SAMPLE_SIZE])
        more = f", and {len(missing) - _SAMPLE_SIZE} more" if len(missing) > _SAMPLE_SIZE else ""
        logger.warning(
            "DHIS2 organisation units (level=%r, parent=%r): %d of %d have no geometry and were skipped: %s%s",
            levels,
            parent,
            len(missing),
            len(all_units),
            sample,
            more,
        )

    if not features:
        raise ValueError(
            f"no DHIS2 organisation units with geometry found for level={levels!r}, parent={parent!r}; "
            f"{len(all_units)} matched the selection but none had geometry"
        )
    return collection


def _requested_levels(level: object) -> list[int]:
    """The levels a template asks for, sorted; empty for the whole hierarchy."""
    if level is None:
        return []
    values: list[object] = list(level) if isinstance(level, list) else [level]
    if not values:
        raise ValueError("level must not be an empty list; leave it out to fetch every level")
    levels: set[int] = set()
    for value in values:
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"level must be a level number of 1 or more, or a list of them; got {level!r}")
        levels.add(value)
    return sorted(levels)


def _normalise_feature(feature: Any) -> None:
    """Copy the identity DHIS2 sends at the top of a feature into its `properties`, in place.

    `organisationUnits.geojson` puts the UID at the feature's top-level `id` and fills
    `properties` with `code`, `name`, `level`, `parent`, `parentGraph` and `groups`; it ignores
    `fields`, so asking for `id,displayName` changes nothing (CLIM-1301). The store reads a
    collection's identity from `properties` and nowhere else (`validate_feature_ids`), because
    the top-level `id` does not survive the GeoJSON-to-frame conversion, so a template's
    `id_property: id` only holds if the UID is copied here. `displayName` is the name the
    metadata audit and the error messages use, so `name` is copied under that key too.

    A value already present in `properties` is kept: nothing is overwritten.
    """
    if not isinstance(feature, dict):
        return
    properties = feature.get("properties")
    if not isinstance(properties, dict):
        properties = {}
        feature["properties"] = properties
    uid = feature.get("id")
    if "id" not in properties and isinstance(uid, str) and uid.strip():
        properties["id"] = uid
    name = properties.get("name")
    if "displayName" not in properties and isinstance(name, str):
        properties["displayName"] = name


def _require_unique_ids(features: list[Any]) -> None:
    """Refuse a hierarchy with a missing or duplicate UID, naming the offending unit.

    The feature store's own `validate_feature_ids` catches this too -- the final,
    provider-agnostic guard every provider's output goes through -- but it names only a GeoJSON
    array index, which is fine for an arbitrary provider and unhelpful for one that already
    knows which organisation unit misbehaved. This runs first so the operator sees a DHIS2 UID
    and display name, not "feature 37".
    """
    seen: dict[str, Any] = {}
    for feature in features:
        properties = feature.get("properties") if isinstance(feature, dict) else None
        uid = properties.get("id") if isinstance(properties, dict) else None
        name = properties.get("displayName") if isinstance(properties, dict) else None
        if not isinstance(uid, str) or not uid.strip():
            raise ValueError(f"DHIS2 organisation unit {name!r} has no usable id; got {uid!r}")
        if uid in seen:
            raise ValueError(
                f"DHIS2 returned organisation unit '{uid}' ({name!r}) more than once; already seen as {seen[uid]!r}"
            )
        seen[uid] = name
