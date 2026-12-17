"""The STAC collection of a profile: its current files, one Parquet file per feature collection.

A profile is described as datasets are, in a sub-catalog of its own (`profiles/catalog.json`),
with its collection in its folder beside the files. Only the files of its current definition,
in the folder named by its digest, are its assets, so an earlier definition's files are never
described. A profile with no file built yet is left out, so no collection is without data.
Its licence and providers are those of the tables and feature collections it reads, as for a
computed table (`tables.sources`), and it links each of them as `derived_from`.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pystac

from open_geo_service import storage
from open_geo_service.ingestions import access
from open_geo_service.ingestions import services as ingestion_services
from open_geo_service.shared.geoparquet import PARQUET_MEDIA_TYPE
from open_geo_service.stac import document_parts, file_fields, provenance
from open_geo_service.stac import links as stac_links
from open_geo_service.storage import layout

if TYPE_CHECKING:
    from open_geo_service.profiles.definitions import Profile
    from open_geo_service.tables.sources import TableSources

SUBCATALOG = f"{layout.PROFILES}/{stac_links.CATALOG}"
TITLE = "Profiles"
DESCRIPTION = "Values of several table datasets side by side for each feature, a Parquet file per feature collection."


_OPEN_INTERVAL: list[datetime | None] = [None, None]
"""A profile's time range: each card has its own, and the cards are not one series."""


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
    document = pystac.Collection(
        id=collection(profile.id).removesuffix("/collection.json"),
        description=profile.description or f"{profile.title}: {DESCRIPTION[0].lower()}{DESCRIPTION[1:]}",
        extent=pystac.Extent(spatial=pystac.SpatialExtent([bbox]), temporal=pystac.TemporalExtent([_OPEN_INTERVAL])),
        title=profile.title,
        license=sources.stac_license,
    )
    document.extra_fields["keywords"] = [profile.id, "profile", "parquet", "stac"]
    document.stac_extensions += [document_parts.PORTOLAN_SCHEMA, document_parts.FILE_EXTENSION]
    document.clear_links()
    document.set_self_href(where.self_link(collection(profile.id)))
    document.add_link(pystac.Link(rel="root", target=where.document(stac_links.CATALOG), media_type="application/json"))
    document.add_link(pystac.Link(rel="parent", target=where.document(SUBCATALOG), media_type="application/json"))
    for href, title in sources.license_links():
        document.add_link(pystac.Link(rel="license", target=href, media_type="text/html", title=title))
    for dataset_id in sorted(profile.datasets()):
        source = ingestion_services.stac_eligible_artifact(dataset_id)
        if source is not None:
            href = where.document(stac_links.collection(layout.kind_of(source.format), dataset_id))
            document.add_link(
                pystac.Link(rel="derived_from", target=href, media_type="application/json", title=dataset_id)
            )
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
    """What the profile shows, and where its files are."""
    lines = [f"# {profile.title}", "", profile.description or DESCRIPTION, "", "## Cards", ""]
    for section in profile.sections:
        lines += [f"- {section.title}: " + ", ".join(card.label or card.table for card in section.cards)]
    lines += ["", "## Data", ""]
    lines += [f"- {collection_id}: {where.file(_key(_file(profile, collection_id)))}" for collection_id in built]
    lines += [
        "",
        f"The licence, providers and sources are in the STAC collection: {where.document(collection(profile.id))}",
    ]
    return "\n".join(lines) + "\n"


def agents(profile: Profile, built: list[str], where: stac_links.Links) -> str:
    """How an agent reads the profile's files."""
    data = where.file(_key(_file(profile, built[0])))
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
            f"SELECT * FROM '{data.replace(chr(39), chr(39) * 2)}' WHERE feature_id = '<feature_id>';",
            "```",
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
