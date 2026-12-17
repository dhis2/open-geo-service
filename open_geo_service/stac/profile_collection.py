"""The STAC collection of a profile: its current files, one Parquet file per feature collection.

A profile is described as datasets are, in a sub-catalog of its own (`profiles/catalog.json`),
with its collection in its folder beside the files. Only the files of its current definition,
in the folder named by its digest, are its assets, so an earlier definition's files are never
described. A profile with no file built yet is left out, so no collection is without data.
Its licence and providers are those of the tables and feature collections it reads, as for a
computed table (`tables.sources`), and it links each of them as `derived_from`.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pystac
from pystac.extensions.table import TableExtension

from open_geo_service import storage
from open_geo_service.ingestions import access
from open_geo_service.ingestions import services as ingestion_services
from open_geo_service.shared.geoparquet import PARQUET_MEDIA_TYPE
from open_geo_service.stac import document_parts, file_fields, provenance
from open_geo_service.stac import links as stac_links
from open_geo_service.stac.table_collection import _start_of_day
from open_geo_service.storage import layout

if TYPE_CHECKING:
    from open_geo_service.profiles.definitions import Profile
    from open_geo_service.tables.sources import TableSources

SUBCATALOG = f"{layout.PROFILES}/{stac_links.CATALOG}"
TITLE = "Profiles"
DESCRIPTION = "Values of several table datasets side by side for each feature, a Parquet file per feature collection."


JOIN = (
    "Each row's `feature_id` is the identifier property of a feature in the feature collection its file is "
    "for, so a row joins to its feature on it."
)


def collection(profile_id: str) -> str:
    """The key of a profile's STAC document: `collection.json` in its folder."""
    return f"{layout.PROFILES}/{profile_id}/collection.json"


def described() -> list[tuple[Profile, list[str]]]:
    """Every profile with a file built from its current definition, and the collections it has one for."""
    from open_geo_service.profiles.definitions import list_profiles

    found: list[tuple[Profile, list[str]]] = []
    for profile in list_profiles():
        built = [collection_id for collection_id in profile.features if storage.exists(_file(profile, collection_id))]
        if built:
            found.append((profile, built))
    return found


def restricted(profile: Profile) -> bool:
    """Whether a dataset the profile reads is restricted, so its collection needs its readers' sign-in."""
    return any(dataset_id in access.restricted_datasets() for dataset_id in profile.datasets())


def build_subcatalog(profiles: list[tuple[Profile, list[str]]], where: stac_links.Links) -> dict[str, Any]:
    """The sub-catalog of the profiles, as a kind of dataset has one."""
    from open_geo_service.stac.services import _declare_authentication

    catalog_href = where.document(stac_links.CATALOG)
    links: list[dict[str, Any]] = [
        {"rel": "root", "href": catalog_href, "type": "application/json"},
        {"rel": "parent", "href": catalog_href, "type": "application/json"},
        *document_parts._document_links(),
    ]
    restricted_children: set[str] = set()
    for profile, _built in profiles:
        href = where.document(collection(profile.id))
        if restricted(profile):
            restricted_children.add(href)
        links.append({"rel": "child", "href": href, "title": profile.title, "type": "application/json"})
    catalog: dict[str, Any] = {
        "stac_version": document_parts.STAC_VERSION,
        "stac_extensions": [document_parts.PORTOLAN_SCHEMA],
        "type": "Catalog",
        "id": layout.PROFILES,
        "title": TITLE,
        "description": DESCRIPTION,
        "links": links,
    }
    return _declare_authentication(catalog, where, restricted_children=restricted_children)


def build_collection(profile: Profile, built: list[str], where: stac_links.Links) -> dict[str, Any]:
    """The STAC collection of a profile, with the file of each collection in *built* as an asset."""
    from open_geo_service.features.services import registered_collections
    from open_geo_service.stac.services import _declare_authentication

    registered = registered_collections()
    boxes = [
        record.coverage.spatial_wgs84 or record.coverage.spatial
        for collection_id in built
        if (record := registered.get(collection_id)) is not None
    ]
    bbox = (
        [min(b.xmin for b in boxes), min(b.ymin for b in boxes), max(b.xmax for b in boxes), max(b.ymax for b in boxes)]
        if boxes
        else [-180.0, -90.0, 180.0, 90.0]
    )
    sources = _sources(profile)
    # The first and last period of any card: open when no card has periods.
    first, last = _period_range([_file(profile, collection_id) for collection_id in built])
    document = pystac.Collection(
        id=collection(profile.id).removesuffix("/collection.json"),
        description=profile.description or f"{profile.title}: {DESCRIPTION[0].lower()}{DESCRIPTION[1:]}",
        extent=pystac.Extent(
            spatial=pystac.SpatialExtent([bbox]),
            temporal=pystac.TemporalExtent([[_start_of_day(first), _start_of_day(last)]]),
        ),
        title=profile.title,
        license=sources.stac_license,
    )
    document.extra_fields["keywords"] = [profile.id, "profile", "parquet", "stac"]
    document.stac_extensions += [document_parts.PORTOLAN_SCHEMA, document_parts.FILE_EXTENSION]
    TableExtension.ext(document, add_if_missing=True)
    document.extra_fields["table:columns"] = _columns()
    document.clear_links()
    document.set_self_href(where.self_link(collection(profile.id)))
    document.add_link(pystac.Link(rel="root", target=where.document(stac_links.CATALOG), media_type="application/json"))
    document.add_link(pystac.Link(rel="parent", target=where.document(SUBCATALOG), media_type="application/json"))
    for href, title in sources.license_links():
        document.add_link(pystac.Link(rel="license", target=href, media_type="text/html", title=title))
    for href, dataset_id in _derived_from(profile, where):
        document.add_link(pystac.Link(rel="derived_from", target=href, media_type="application/json", title=dataset_id))
    for link in document_parts._document_links():
        document.add_link(
            pystac.Link(rel=link["rel"], target=link["href"], media_type=link["type"], title=link["title"])
        )
    for collection_id in built:
        path = _file(profile, collection_id)
        document.add_asset(
            collection_id,
            pystac.Asset(
                href=where.file(_key(path)),
                media_type=PARQUET_MEDIA_TYPE,
                title=f"{profile.title} for {collection_id} (Parquet)",
                description="Every card's rows for every feature of the collection, sorted by feature.",
                roles=["data"],
                extra_fields=file_fields.file_fields(path),
            ),
        )
    payload = document.to_dict(include_self_link=True, transform_hrefs=False)
    payload["stac_version"] = document_parts.STAC_VERSION
    payload["providers"] = provenance._published_providers(sources.template(), where)
    return _declare_authentication(payload, where, restricted=restricted(profile))


def readme(profile: Profile, built: list[str], where: stac_links.Links) -> str:
    """What the profile shows, its licences and sources, and where its files are."""
    from open_geo_service.stac import documents

    sources = _sources(profile)
    lines = [f"# {profile.title}", "", profile.description or DESCRIPTION, "", "## Cards", ""]
    for section in profile.sections:
        lines += [f"- {section.title}: " + ", ".join(card.label or card.table for card in section.cards)]
    lines += ["", "## Licence", "", *documents.licence_lines(sources)]
    # The providers the STAC document publishes, and the datasets it links as `derived_from`.
    providers = provenance._published_providers(sources.template(), where)
    lines += ["", "## Provenance", "", *documents.provider_lines(providers)]
    lines += [f"- Computed from: [{dataset_id}]({href})" for href, dataset_id in _derived_from(profile, where)]
    lines += ["", "## Data", ""]
    lines += [f"- {collection_id}: {where.file(_key(_file(profile, collection_id)))}" for collection_id in built]
    lines += ["", JOIN, "", "| Column | Type | Description |", "| --- | --- | --- |"]
    lines += [f"| `{column['name']}` | {column['type']} | {column['description']} |" for column in _columns()]
    lines += ["", f"The extent and cards' sources are in the STAC collection: {where.document(collection(profile.id))}"]
    return "\n".join(lines) + "\n"


def agents(profile: Profile, built: list[str], where: stac_links.Links) -> str:
    """How an agent reads the profile's files."""
    path = _file(profile, built[0])
    data = where.file(_key(path))
    feature_id = _first_feature(path)
    return "\n".join(
        [
            f"# Reading {profile.title}",
            "",
            "Each asset of the STAC collection is one Parquet file per feature collection, in long format: "
            "`card`, `feature_id`, `period_start`, `part`, `value`, `comparison` and `unit`, sorted by feature "
            "in row groups of a few features each, so a reader of one feature reads a small part of it.",
            "",
            "With DuckDB, one feature's rows:",
            "",
            "```sql",
            f"SELECT * FROM '{data.replace(chr(39), chr(39) * 2)}' "
            f"WHERE feature_id = '{feature_id.replace(chr(39), chr(39) * 2)}';",
            "```",
            "",
            JOIN,
            "",
            f"The cards, licence and sources are in the STAC collection: {where.document(collection(profile.id))}",
            "",
        ]
    )


def subcatalog_readme(profiles: list[tuple[Profile, list[str]]], where: stac_links.Links) -> str:
    """What the profiles' sub-catalog holds: its collections."""
    lines = [f"# {TITLE}", "", DESCRIPTION, "", "## Collections", ""]
    lines += [
        f"- [{profile.title}]({where.document(collection(profile.id))})"
        + (" (restricted: sign in as a reader of every dataset it reads)" if restricted(profile) else "")
        for profile, _built in profiles
    ]
    return "\n".join(lines) + "\n"


def subcatalog_agents(where: stac_links.Links) -> str:
    """How an agent reads the profiles' sub-catalog."""
    here = where.document(SUBCATALOG)
    return f"# Reading {TITLE.lower()}\n\nStart at {here}. Each `child` link is one collection.\n\n{reading()}\n"


def reading() -> str:
    """How an agent reads a profile collection, for the catalog's AGENTS.md."""
    return (
        "A **profile** collection has one Parquet asset per feature collection: every card's rows for every "
        "feature, in long format. Its `AGENTS.md` link says how to read it."
    )


def _columns() -> list[dict[str, str]]:
    """`table:columns` of every profile file: one schema, in long format."""
    from open_geo_service.profiles.build import COLUMN_DESCRIPTIONS, SCHEMA

    return [
        {"name": field.name, "type": str(field.type), "description": COLUMN_DESCRIPTIONS[field.name]}
        for field in SCHEMA
    ]


def _derived_from(profile: Profile, where: stac_links.Links) -> list[tuple[str, str]]:
    """The collection of each published dataset the profile reads, and its id."""
    found: list[tuple[str, str]] = []
    for dataset_id in sorted(profile.datasets()):
        source = ingestion_services.stac_eligible_artifact(dataset_id)
        if source is not None:
            found.append((where.document(stac_links.collection(layout.kind_of(source.format), dataset_id)), dataset_id))
    return found


def _period_range(paths: list[Path]) -> tuple[date | None, date | None]:
    """The first and last `period_start` in *paths*, from their row groups' statistics, not their rows."""
    starts: list[date] = []
    for path in paths:
        metadata = _metadata(path)
        index = metadata.schema.to_arrow_schema().get_field_index("period_start")
        for group in range(metadata.num_row_groups):
            stats = metadata.row_group(group).column(index).statistics
            if stats is not None and stats.has_min_max:
                starts += [stats.min, stats.max]
    return (min(starts), max(starts)) if starts else (None, None)


def _first_feature(path: Path) -> str:
    """The first feature in *path*, for an example that runs as written: the file is sorted by feature."""
    metadata = _metadata(path)
    if metadata.num_row_groups == 0:
        return ""
    stats = metadata.row_group(0).column(metadata.schema.to_arrow_schema().get_field_index("feature_id")).statistics
    return str(stats.min) if stats is not None and stats.has_min_max else ""


def _metadata(path: Path) -> Any:
    import pyarrow.parquet as pq

    return pq.ParquetFile(storage.key(path), filesystem=storage.parquet_filesystem()).metadata


def _sources(profile: Profile) -> TableSources:
    """The templates of what the profile reads: each table's sources, and its feature collections'."""
    from open_geo_service.features import templates as feature_templates
    from open_geo_service.tables.sources import TableSources, table_sources

    templates: list[dict[str, Any]] = []
    for table in sorted(profile.tables()):
        record = ingestion_services.published_table_artifact(table)
        templates += table_sources(record).templates if record is not None else []
    templates += [feature_templates.get_feature_template(collection_id) or {} for collection_id in profile.features]
    unique: list[dict[str, Any]] = []
    for template in templates:
        if template and template not in unique:
            unique.append(template)
    return TableSources(templates=tuple(unique))


def _file(profile: Profile, collection_id: str) -> Path:
    from open_geo_service.profiles.build import file_path

    return file_path(profile, collection_id)


def _key(path: Path) -> str:
    """The key in `catalog/` of a file of the data folder's catalog."""
    return storage.key(path).removeprefix(f"{layout.CATALOG}/")
