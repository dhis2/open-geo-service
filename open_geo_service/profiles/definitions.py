"""Profile definitions: which table datasets a profile per feature shows, and how (CLIM-1764).

A profile is a YAML file in a `profiles/` folder, one profile per file, read from installed
plugin packages, then the instance `plugins_dir`; a later profile with the same id replaces an
earlier one. Core ships none: the tables a profile reads are each instance's own.

A card's keys are of two kinds. Data keys (`id`, `table`, `value`, `by`, `compare_to`, `where`, `history`)
decide what the profile's file holds, so changing one rebuilds it (`data_digest`). Display keys
(section titles, `label`, `unit`, `chart`, `part_labels`) only change how clients show it and are served from
the definition, so changing one needs no rebuild.
"""

from __future__ import annotations

import functools
import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from open_geo_service import config as api_config
from open_geo_service.shared.urls import is_segment_safe_id

_LINE = "__line__"
_PROFILE_KEYS = frozenset({"id", "title", "description", "features", "sections"})
_SECTION_KEYS = frozenset({"title", "cards"})
_CARD_KEYS = frozenset(
    {"id", "table", "value", "by", "compare_to", "where", "history", "label", "unit", "chart", "part_labels"}
)
CHARTS = ("series", "none")
_HISTORY = re.compile(r"^([1-9][0-9]*)y$")


@dataclass(frozen=True)
class Card:
    """One table dataset shown for a place, optionally against a comparison."""

    id: str
    table: str
    value: str | None = None
    """The value column, needed only when the table has more than one."""
    by: str | None = None
    """A column whose values split the card into parts, such as classes, shown together."""
    compare_to: str | None = None
    where: dict[str, str] = field(default_factory=dict[str, str])
    history_years: int | None = None
    label: str | None = None
    unit: str | None = None
    chart: str = "series"
    part_labels: dict[str, str] = field(default_factory=dict[str, str])

    def data_keys(self) -> dict[str, Any]:
        """What decides the card's rows in the profile's file."""
        return {
            "id": self.id,
            "table": self.table,
            "value": self.value,
            "by": self.by,
            "compare_to": self.compare_to,
            "where": self.where,
            "history_years": self.history_years,
        }


@dataclass(frozen=True)
class Section:
    """A titled group of cards."""

    title: str
    cards: tuple[Card, ...]


@dataclass(frozen=True)
class Profile:
    """A profile definition, as loaded from its file."""

    id: str
    title: str
    features: tuple[str, ...]
    """The feature collections it is built for; when empty, those its cards' tables report on."""
    sections: tuple[Section, ...]
    description: str | None = None

    @property
    def cards(self) -> list[Card]:
        return [card for section in self.sections for card in section.cards]

    def tables(self) -> set[str]:
        """Every table dataset the profile reads, its cards' and their comparisons'."""
        return {table for card in self.cards for table in (card.table, card.compare_to) if table is not None}

    def datasets(self) -> set[str]:
        """Every dataset the profile reads: its tables and feature collections."""
        return self.tables() | set(self.features)

    def data_digest(self) -> str:
        """A hex digest of the data keys of every card, which its table's record keeps, so a changed one is rebuilt."""
        keys = json.dumps([card.data_keys() for card in self.cards], sort_keys=True)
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
    features = declared.get("features", [])
    if not isinstance(features, list) or not all(
        isinstance(collection, str) and is_segment_safe_id(collection) for collection in features
    ):
        raise ValueError(f"{at}: profile '{profile_id}' names its feature collections in 'features', a list of ids")
    sections = declared.get("sections")
    if not isinstance(sections, list) or not sections:
        raise ValueError(f"{at}: profile '{profile_id}' must have 'sections', a list")
    parsed = tuple(_section(section, where=where) for section in sections)
    ids = [card.id for section in parsed for card in section.cards]
    repeated = sorted({card_id for card_id in ids if ids.count(card_id) > 1})
    if repeated:
        raise ValueError(
            f"{at}: profile '{profile_id}' has more than one card '{repeated[0]}'; give each card its own 'id'"
        )
    description = declared.get("description")
    return Profile(
        id=profile_id,
        title=title,
        features=tuple(features),
        sections=parsed,
        description=description if isinstance(description, str) else None,
    )


def _section(declared: object, *, where: str) -> Section:
    if not isinstance(declared, dict):
        raise ValueError(f"{where}: a section must be a mapping with 'title' and 'cards'")
    _known_keys(declared, _SECTION_KEYS, where)
    at = f"{where}, line {declared[_LINE]}"
    title = declared.get("title")
    cards = declared.get("cards")
    if not isinstance(title, str) or not title.strip():
        raise ValueError(f"{at}: a section must have a non-empty 'title'")
    if not isinstance(cards, list) or not cards:
        raise ValueError(f"{at}: section '{title}' must have 'cards', a list")
    return Section(title=title, cards=tuple(_card(card, where=where) for card in cards))


def _card(declared: object, *, where: str) -> Card:
    if not isinstance(declared, dict):
        raise ValueError(f"{where}: a card must be a mapping naming its 'table'")
    _known_keys(declared, _CARD_KEYS, where)
    at = f"{where}, line {declared[_LINE]}"
    table = declared.get("table")
    if not isinstance(table, str) or not is_segment_safe_id(table):
        raise ValueError(f"{at}: a card must name its table dataset in 'table'")
    compare_to = declared.get("compare_to")
    if compare_to is not None and (not isinstance(compare_to, str) or not is_segment_safe_id(compare_to)):
        raise ValueError(f"{at}: 'compare_to' must name a table dataset")
    value, by = declared.get("value"), declared.get("by")
    for name, column in (("value", value), ("by", by)):
        if column is not None and not isinstance(column, str):
            raise ValueError(f"{at}: '{name}' must name a column of the table")
    part_labels = declared.get("part_labels", {})
    if not isinstance(part_labels, dict) or not all(
        isinstance(label, str) for name, label in part_labels.items() if name != _LINE
    ):
        raise ValueError(f"{at}: 'part_labels' must map each part to its label, such as '50': Tree cover")
    if part_labels and by is None:
        raise ValueError(f"{at}: 'part_labels' names parts, so the card must split by a column with 'by'")
    card_id = declared.get("id", table)
    if not isinstance(card_id, str) or not is_segment_safe_id(card_id):
        raise ValueError(f"{at}: invalid card id {card_id!r}")
    where_columns = declared.get("where", {})
    if not isinstance(where_columns, dict) or not all(
        isinstance(name, str) and isinstance(value, (str, int, float)) and not isinstance(value, bool)
        for name, value in where_columns.items()
        if name != _LINE
    ):
        raise ValueError(f"{at}: 'where' must map column names to values, such as reducer: mean")
    history = declared.get("history")
    match = _HISTORY.match(history) if isinstance(history, str) else None
    if history is not None and match is None:
        raise ValueError(f"{at}: 'history' must be a number of years, such as 10y")
    chart = declared.get("chart", "series")
    if chart not in CHARTS:
        raise ValueError(f"{at}: 'chart' must be one of {list(CHARTS)}")
    label, unit = declared.get("label"), declared.get("unit")
    for name, text in (("label", label), ("unit", unit)):
        if text is not None and not isinstance(text, str):
            raise ValueError(f"{at}: '{name}' must be text")
    return Card(
        id=card_id,
        table=table,
        value=value,
        by=by,
        compare_to=compare_to,
        where={name: str(value) for name, value in where_columns.items() if name != _LINE},
        history_years=int(match.group(1)) if match else None,
        label=label,
        unit=unit,
        chart=chart,
        part_labels={str(part): label for part, label in part_labels.items() if part != _LINE},
    )


def _known_keys(declared: dict[str, Any], known: frozenset[str], where: str) -> None:
    unknown = sorted(key for key in declared if key != _LINE and key not in known)
    if unknown:
        raise ValueError(
            f"{where}, line {declared[_LINE]}: unknown key '{unknown[0]}'; expected one of {sorted(known)}"
        )
