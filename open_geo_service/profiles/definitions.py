"""Profile definitions: which table datasets a profile bundles into one table (CLIM-1764).

A profile is a YAML file in a `profiles/` folder, one profile per file, read from installed
plugin packages, then the instance `plugins_dir`; a later profile with the same id replaces an
earlier one. Core ships none: the tables a profile reads are each instance's own. A definition
says only what the profile's table holds: its indicators, each reading one table, and the feature
collection they report on. How a client shows the indicators is the client's.
"""

from __future__ import annotations

import functools
import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from open_geo_service import config as api_config
from open_geo_service.shared.urls import is_segment_safe_id

_LINE = "__line__"
_PROFILE_KEYS = frozenset({"id", "title", "description", "collection", "indicators"})
_INDICATOR_KEYS = frozenset({"id", "table"})


@dataclass(frozen=True)
class Indicator:
    """One table dataset's values in a profile, under the indicator's id."""

    id: str
    table: str


@dataclass(frozen=True)
class Profile:
    """A profile definition, as loaded from its file."""

    id: str
    title: str
    indicators: tuple[Indicator, ...]
    collection: str | None = None
    """The feature collection it is built for; when None, the one its indicators' tables report on."""
    description: str | None = None

    def tables(self) -> set[str]:
        """Every table dataset the profile reads."""
        return {indicator.table for indicator in self.indicators}

    def data_digest(self) -> str:
        """A hex digest of what decides the profile's rows, which its table's record keeps, so a change rebuilds it."""
        keys = json.dumps(
            {
                "indicators": [[indicator.id, indicator.table] for indicator in self.indicators],
                "collection": self.collection,
            },
            sort_keys=True,
        )
        return hashlib.sha256(keys.encode()).hexdigest()


def list_profiles() -> list[Profile]:
    """Every profile, by id; ValueError naming the file and line of the first definition that is wrong."""
    return list(_profiles_cached(*_cache_key()).values())


def get_profile(profile_id: str) -> Profile | None:
    """The profile with *profile_id*, or None when no definition declares it."""
    return _profiles_cached(*_cache_key()).get(profile_id)


def reset_profile_caches() -> None:
    """Forget the parsed profiles, for a test that changes `plugins_dir` or installs a plugin."""
    _profiles_cached.cache_clear()


def _cache_key() -> tuple[str | None, str | None]:
    config = api_config.get_config() or {}
    path = api_config.get_config_path()
    plugins_dir = config.get("plugins_dir")
    return (str(path) if path else None, str(plugins_dir) if plugins_dir is not None else None)


@functools.lru_cache(maxsize=8)
def _profiles_cached(config_path: str | None, plugins_dir: str | None) -> dict[str, Profile]:
    from open_geo_service.plugin_discovery import iter_plugin_subdirs

    merged: dict[str, Profile] = {}
    for plugin_name, _package, folder in iter_plugin_subdirs("profiles"):
        for profile in _parse_files(folder.iterdir(), source=f"plugin '{plugin_name}'"):
            merged[profile.id] = profile
    if plugins_dir:
        folder = ((Path(config_path).parent if config_path else Path()) / plugins_dir).resolve() / "profiles"
        if folder.is_dir():
            for profile in _parse_files(sorted(folder.iterdir()), source=str(folder)):
                merged[profile.id] = profile
    return merged


class _LineLoader(yaml.SafeLoader):
    """A safe loader that notes the line each mapping starts on, so an error can name it."""


def _mapping_with_line(loader: _LineLoader, node: yaml.MappingNode) -> dict[Any, Any]:
    mapping: dict[Any, Any] = dict(loader.construct_mapping(node, deep=True))
    mapping[_LINE] = node.start_mark.line + 1
    return mapping


_LineLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping_with_line)


def _parse_files(files: Iterable[Any], *, source: str) -> list[Profile]:
    profiles: list[Profile] = []
    for file in files:
        if not file.name.endswith((".yaml", ".yml")):
            continue
        try:
            declared = yaml.load(file.read_text(encoding="utf-8"), Loader=_LineLoader)  # noqa: S506 - a safe loader
        except yaml.YAMLError as exc:
            raise ValueError(f"{source}/{file.name} is not valid YAML: {exc}") from None
        profiles.append(_profile(declared, where=f"{source}/{file.name}"))
    return profiles


def _profile(declared: object, *, where: str) -> Profile:
    if not isinstance(declared, dict):
        raise ValueError(f"{where} must hold one profile, a mapping")
    _known_keys(declared, _PROFILE_KEYS, where)
    at = f"{where}, line {declared[_LINE]}"
    profile_id = declared.get("id")
    if not isinstance(profile_id, str) or not is_segment_safe_id(profile_id):
        raise ValueError(f"{at}: the profile has a missing or invalid id {profile_id!r}")
    title = declared.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError(f"{at}: profile '{profile_id}' must have a non-empty 'title'")
    collection = declared.get("collection")
    if collection is not None and (not isinstance(collection, str) or not is_segment_safe_id(collection)):
        raise ValueError(f"{at}: profile '{profile_id}' names its feature collection in 'collection', an id")
    indicators = declared.get("indicators")
    if not isinstance(indicators, list) or not indicators:
        raise ValueError(f"{at}: profile '{profile_id}' must have 'indicators', a list")
    parsed = tuple(_indicator(indicator, where=where) for indicator in indicators)
    ids = [indicator.id for indicator in parsed]
    repeated = sorted({indicator_id for indicator_id in ids if ids.count(indicator_id) > 1})
    if repeated:
        raise ValueError(
            f"{at}: profile '{profile_id}' has more than one indicator '{repeated[0]}'; "
            "give each indicator its own 'id'"
        )
    description = declared.get("description")
    return Profile(
        id=profile_id,
        title=title,
        indicators=parsed,
        collection=collection,
        description=description if isinstance(description, str) else None,
    )


def _indicator(declared: object, *, where: str) -> Indicator:
    if not isinstance(declared, dict):
        raise ValueError(f"{where}: an indicator must be a mapping naming its 'table'")
    _known_keys(declared, _INDICATOR_KEYS, where)
    at = f"{where}, line {declared[_LINE]}"
    table = declared.get("table")
    if not isinstance(table, str) or not is_segment_safe_id(table):
        raise ValueError(f"{at}: an indicator must name its table dataset in 'table'")
    indicator_id = declared.get("id", table)
    if not isinstance(indicator_id, str) or not is_segment_safe_id(indicator_id):
        raise ValueError(f"{at}: invalid indicator id {indicator_id!r}")
    return Indicator(id=indicator_id, table=table)


def _known_keys(declared: dict[str, Any], known: frozenset[str], where: str) -> None:
    unknown = sorted(key for key in declared if key != _LINE and key not in known)
    if unknown:
        raise ValueError(
            f"{where}, line {declared[_LINE]}: unknown key '{unknown[0]}'; expected one of {sorted(known)}"
        )
