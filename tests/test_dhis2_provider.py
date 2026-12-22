"""The DHIS2 organisation-unit feature provider (CLIM-1009).

`_fetch_org_units` is the injectable body `dhis2_org_units` wraps -- tested here against a fake
client so none of this needs the optional `dhis2-client` package or a live server. A separate,
small set of tests covers the public function's own plumbing: that it resolves a named
connection through `exports.dhis2.get_connection` and closes what it opens.
"""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import MagicMock

import pytest

from open_geo_service.features.providers import get_feature_provider
from open_geo_service.plugins.vectors import dhis2 as provider
from open_geo_service.plugins.vectors.dhis2 import (
    _fetch_org_units,
    _normalise_feature,
    _require_unique_ids,
    dhis2_org_units,
)


def _org_unit(uid: str, name: str, level: int = 2) -> dict[str, Any]:
    return {"id": uid, "displayName": name, "level": level}


def _feature(uid: str, name: str) -> dict[str, Any]:
    """A feature as `organisationUnits.geojson` really returns it (CLIM-1301).

    The UID sits at the top-level `id`; `properties` carries `code`, `name`, `level`, `parent`,
    `parentGraph` and `groups`, and never `id` or `displayName`, whatever `fields` asked for.
    """
    return {
        "type": "Feature",
        "id": uid,
        "geometry": {"type": "Point", "coordinates": [0, 0]},
        "properties": {
            "code": f"OU_{uid}",
            "name": name,
            "level": "2",
            "parent": "root",
            "parentGraph": "root",
            "groups": [],
        },
    }


def _normalised(uid: str, name: str) -> dict[str, Any]:
    """The same feature after the provider has copied the identity into `properties`."""
    feature = _feature(uid, name)
    _normalise_feature(feature)
    return feature


class _FakeClient:
    """Duck-types the two `DHIS2Client` methods `_fetch_org_units` calls."""

    def __init__(self, org_units: list[dict[str, Any]], features: list[dict[str, Any]]) -> None:
        self._org_units = org_units
        self._features = features
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.closed = False

    def get_organisation_units(self, **params: Any) -> Any:
        self.calls.append(("list", params))
        return iter(self._org_units)  # the real client returns a lazy, auto-paginating generator

    def get_org_units_geojson(self, **params: Any) -> dict[str, Any]:
        self.calls.append(("geojson", params))
        return {"type": "FeatureCollection", "features": self._features}

    def close(self) -> None:
        self.closed = True


# --- discovery -------------------------------------------------------------------------------


def test_dhis2_provider_is_discovered_built_in() -> None:
    assert get_feature_provider("dhis2") is dhis2_org_units


# --- _fetch_org_units: the happy path and parameter forwarding --------------------------------


def test_fetch_org_units_returns_the_geojson_collection() -> None:
    client = _FakeClient([_org_unit("ou1", "A")], [_feature("ou1", "A")])

    result = _fetch_org_units(client, level=2, parent=None)

    assert result["type"] == "FeatureCollection"
    assert [feature["id"] for feature in result["features"]] == ["ou1"]
    assert result["features"][0]["geometry"] == _feature("ou1", "A")["geometry"]


def test_fetch_org_units_copies_the_top_level_id_and_name_into_properties() -> None:
    """DHIS2 sends the UID at the top level and ignores `fields`; the store reads `properties`.

    Before CLIM-1301 the provider read `properties.id`, which DHIS2 never sends, so every real
    fetch failed with "has no usable id" while the tests passed against a fake that had it.
    """
    client = _FakeClient([_org_unit("ou1", "A")], [_feature("ou1", "A")])

    result = _fetch_org_units(client, level=2, parent=None)

    properties = result["features"][0]["properties"]
    assert properties["id"] == "ou1"
    assert properties["displayName"] == "A"
    assert properties["name"] == "A", "the original DHIS2 properties are kept"
    assert result["features"][0]["id"] == "ou1", "the top-level id is kept too"


def test_fetch_org_units_keeps_an_id_already_in_properties() -> None:
    feature = _feature("ou1", "A")
    feature["properties"]["id"] = "ou1"
    feature["properties"]["displayName"] = "Display A"
    client = _FakeClient([_org_unit("ou1", "A")], [feature])

    result = _fetch_org_units(client, level=2, parent=None)

    assert result["features"][0]["properties"]["id"] == "ou1"
    assert result["features"][0]["properties"]["displayName"] == "Display A"


def test_fetch_org_units_rejects_a_feature_with_no_id_anywhere() -> None:
    feature = _feature("ou1", "A")
    del feature["id"]
    client = _FakeClient([_org_unit("ou1", "A")], [feature])

    with pytest.raises(ValueError, match="'A' has no usable id"):
        _fetch_org_units(client, level=2, parent=None)


def test_fetch_org_units_tolerates_a_feature_without_properties() -> None:
    feature = _feature("ou1", "A")
    del feature["properties"]
    client = _FakeClient([_org_unit("ou1", "A")], [feature])

    result = _fetch_org_units(client, level=2, parent=None)

    assert result["features"][0]["properties"] == {"id": "ou1"}


def test_fetch_org_units_sends_levels_and_parent_to_both_endpoints() -> None:
    """The GeoJSON endpoint takes `level` repeated; the metadata endpoint takes one `level`, and
    does not know `parent`, so both are written as its filters."""
    client = _FakeClient([_org_unit("ou1", "A")], [_feature("ou1", "A")])

    _fetch_org_units(client, level=[3, 2, 3], parent="root")

    assert client.calls == [
        (
            "list",
            {"fields": "id,displayName,level", "paging": "false", "filter": ["level:in:[2,3]", "path:like:/root/"]},
        ),
        ("geojson", {"fields": "id,displayName,geometry", "level": [2, 3], "parent": "root"}),
    ]


def test_fetch_org_units_without_a_level_fetches_every_level_of_the_hierarchy() -> None:
    """Without `level` the GeoJSON endpoint returns level 1 only, so the levels the metadata
    request found are asked for; with `parent`, those below it."""
    units = [_org_unit("root", "Country", 1), _org_unit("d1", "District", 2), _org_unit("f1", "Facility", 4)]
    client = _FakeClient(units, [_feature("root", "Country"), _feature("d1", "District"), _feature("f1", "Facility")])

    result = _fetch_org_units(client, level=None, parent=None)

    assert len(result["features"]) == 3
    assert client.calls[0] == ("list", {"fields": "id,displayName,level", "paging": "false"})
    assert client.calls[1] == ("geojson", {"fields": "id,displayName,geometry", "level": [1, 2, 4]})

    client = _FakeClient(units[1:], [_feature("d1", "District"), _feature("f1", "Facility")])
    _fetch_org_units(client, level=None, parent="root")

    assert client.calls == [
        ("list", {"fields": "id,displayName,level", "paging": "false", "filter": ["path:like:/root/"]}),
        ("geojson", {"fields": "id,displayName,geometry", "level": [2, 4], "parent": "root"}),
    ]


def test_fetch_org_units_fails_when_no_unit_matches_the_parent() -> None:
    client = _FakeClient([], [])

    with pytest.raises(ValueError, match="no DHIS2 organisation units found for parent='nope'"):
        _fetch_org_units(client, level=None, parent="nope")

    assert [call for call, _ in client.calls] == ["list"]


@pytest.mark.parametrize("level", [0, "2", True, [2, "3"], []])
def test_fetch_org_units_refuses_a_level_that_is_not_a_level_number(level: Any) -> None:
    client = _FakeClient([_org_unit("ou1", "A")], [_feature("ou1", "A")])

    with pytest.raises(ValueError, match="level must"):
        _fetch_org_units(client, level=level, parent=None)

    assert client.calls == []


# --- missing geometry: counted and logged, not silently dropped -------------------------------


def test_fetch_org_units_logs_a_warning_for_units_missing_geometry(caplog: pytest.LogCaptureFixture) -> None:
    client = _FakeClient(
        [_org_unit("ou1", "Has geometry"), _org_unit("ou2", "No geometry")],
        [_feature("ou1", "Has geometry")],
    )

    with caplog.at_level(logging.WARNING, logger=provider.__name__):
        result = _fetch_org_units(client, level=2, parent=None)

    assert result["features"] == [_normalised("ou1", "Has geometry")]
    assert "1 of 2 have no geometry" in caplog.text
    assert "ou2" in caplog.text
    assert "No geometry" in caplog.text


def test_fetch_org_units_fails_when_none_have_geometry() -> None:
    client = _FakeClient([_org_unit("ou1", "A"), _org_unit("ou2", "B")], [])

    with pytest.raises(ValueError, match="no DHIS2 organisation units with geometry.*2 matched"):
        _fetch_org_units(client, level=4, parent=None)


def test_fetch_org_units_does_not_warn_when_nothing_is_missing(caplog: pytest.LogCaptureFixture) -> None:
    client = _FakeClient([_org_unit("ou1", "A")], [_feature("ou1", "A")])

    with caplog.at_level(logging.WARNING, logger=provider.__name__):
        _fetch_org_units(client, level=None, parent=None)

    assert caplog.text == ""


# --- identity: a DHIS2-specific error naming the offending unit -------------------------------


def test_require_unique_ids_accepts_distinct_units() -> None:
    _require_unique_ids([_normalised("ou1", "A"), _normalised("ou2", "B")])  # must not raise


def test_require_unique_ids_rejects_a_missing_id() -> None:
    bad = {
        "type": "Feature",
        "properties": {"displayName": "Nameless"},
        "geometry": {"type": "Point", "coordinates": [0, 0]},
    }
    with pytest.raises(ValueError, match="'Nameless' has no usable id"):
        _require_unique_ids([bad])


def test_require_unique_ids_rejects_a_duplicate_id() -> None:
    with pytest.raises(ValueError, match="'ou1'.*more than once"):
        _require_unique_ids([_normalised("ou1", "A"), _normalised("ou1", "A again")])


def test_fetch_org_units_surfaces_a_duplicate_before_the_missing_geometry_audit() -> None:
    """The DHIS2-specific identity check runs first, so a bad payload fails with the UID."""
    client = _FakeClient([_org_unit("ou2", "B")], [_feature("ou1", "A"), _feature("ou1", "A again")])

    with pytest.raises(ValueError, match="more than once"):
        _fetch_org_units(client, level=2, parent=None)


# --- the public function: resolves and closes a named connection ------------------------------


def test_dhis2_org_units_resolves_and_closes_the_named_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeClient([_org_unit("ou1", "A")], [_feature("ou1", "A")])
    get_connection = MagicMock(return_value=client)
    monkeypatch.setattr(provider, "get_connection", get_connection)

    result = dhis2_org_units("national-hmis", level=2)

    get_connection.assert_called_once_with("national-hmis")
    assert result["features"] == [_normalised("ou1", "A")]
    assert client.closed is True


def test_dhis2_org_units_closes_the_connection_even_when_fetching_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeClient([_org_unit("ou1", "A")], [])  # no geometry at all -> _fetch_org_units raises
    monkeypatch.setattr(provider, "get_connection", MagicMock(return_value=client))

    with pytest.raises(ValueError, match="no DHIS2 organisation units with geometry"):
        dhis2_org_units("national-hmis")

    assert client.closed is True


def test_dhis2_org_units_params_are_not_reachable_through_a_fake_client_kwarg() -> None:
    """`client` is not part of the provider's public signature -- a template's `params` (plain
    YAML values) cannot supply one, only `connection`/`level`/`parent` can."""
    import inspect

    assert set(inspect.signature(dhis2_org_units).parameters) == {"connection", "level", "parent"}


def test_the_provider_module_imports_nothing_private() -> None:
    """Written against public names only, so the same file would work unchanged as an
    installed-package or `plugins_dir` plugin -- an external provider has no way to import a
    leading-underscore name from another module either."""
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(provider))
    imported_names = [
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    ]
    private = [name for name in imported_names if name.startswith("_") and name != "_"]
    assert private == []
