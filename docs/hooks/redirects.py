"""MkDocs hook: keep the site's earlier page URLs working after the pages moved into sections.

Each old URL gets a page that forwards the reader to the page's new place, keeping the `#anchor`.
A section that moved to another page is forwarded there by its anchor. The build fails (in strict
mode) when a target page or anchor no longer exists, so a later rename cannot break a redirect
silently.
"""

from __future__ import annotations

import json
import logging
import posixpath
from pathlib import Path
from typing import Any

log = logging.getLogger("mkdocs.hooks.redirects")

# Old page (its URL path) -> new page (its URL path).
PAGES = {
    "setup_guide": "operate/quick-start",
    "instance_guide": "operate/instance-guide",
    "credentials": "operate/credentials",
    "app": "operate/web-interface",
    "mcp": "operate/mcp",
    "sqlite_for_operational_storage": "operate/operational-state",
    "authentication": "security/authentication",
    "built_in_datasets": "data/sources",
    "era5_land_datasets": "data/sources/era5",
    "data_folder_layout": "data/data-folder-layout",
    "processes": "analyse/processes",
    "workflows": "analyse/workflows",
    "openeo": "analyse/openeo",
    "climate_indices": "analyse/climate-indices",
    "scheduled_sync": "automate/scheduled-sync",
    "workflow_automation": "automate/dataset-updates",
    "user_guide": "deliver/accessing-data",
    "geolibre_plugin": "deliver/geolibre-plugin",
    "importing_to_dhis2": "deliver/dhis2-and-chap",
    "extensibility": "extend",
    "adding_custom_datasets": "extend/raster-data-sources",
    "export_plugins": "extend/exports",
    "installable_plugins": "extend/installable-plugins",
    "managed_data_api_guide": "reference/api",
    "architecture": "reference/architecture",
    "zarr_and_geozarr": "reference/zarr-and-geozarr",
    "conventions": "reference/raster-conventions",
    "app_development": "reference/web-app",
    "project_description": "about/project-overview",
    "roadmap": "about/roadmap",
    "team": "about/team",
    "implementation-status": "about/roadmap",
}

_DESIGN = "security/authentication-design"

# Sections that moved to another page: old page -> {old anchor: "new page#new anchor"}. An empty
# new anchor lands at the top of the page.
SECTIONS = {
    "authentication": {
        "private-data": "security/restricting-data-access#private-data",
        "the-principle": f"{_DESIGN}#the-principle",
        "where-it-is-enforced": f"{_DESIGN}#where-it-is-enforced",
        "ownership-and-audit": f"{_DESIGN}#ownership-and-audit",
        "open-questions": f"{_DESIGN}#open-questions",
        "who-calls-open-geo-service": _DESIGN,
        "tiers-and-the-route-table": _DESIGN,
        "apps-inside-dhis2": _DESIGN,
        "order-of-delivery": _DESIGN,
    },
    "instance_guide": {
        "restricting-a-dataset": "security/restricting-data-access#private-data",
    },
    "built_in_datasets": {
        "temporal-resampling": "analyse/processes#temporal-resampling",
        "chirps-v3-daily-precipitation": "data/sources/chirps",
        "chirps-v3-monthly-precipitation": "data/sources/chirps",
        "chirps-v3-preliminary-daily-precipitation": "data/sources/chirps",
        "chirps-v3-where-the-data-is-read-from": "data/sources/chirps",
        "copernicus-clms-vegetation-index-ndvi-v3-dekadal": "data/sources/clms-ndvi",
        "copernicus-elevation-static": "data/sources/copernicus-dem",
        "dhis2-organisation-units-feature-collection": "data/sources/dhis2-org-units",
        "era5-heat-thermal-comfort-index-utci-daily": "data/sources/era5",
        "era5-land-temperature-and-precipitation": "data/sources/era5",
        "esa-cci-c3s-land-cover-class-yearly": "data/sources/esa-cci-land-cover",
        "overture-maps-administrative-divisions-feature-collection": "data/sources/overture-maps",
        "worldpop-global2-total-population-yearly": "data/sources/worldpop",
    },
    "app": {
        "the-pipeline-pages-apppipelines": "automate/pipelines",
    },
    "workflows": {
        anchor: f"extend/workflows#{anchor}"
        for anchor in (
            "anatomy-of-a-workflow",
            "creating-a-workflow",
            "via-api",
            "via-file-recommended-for-instance-repos",
            "api-reference",
        )
    },
    "climate_indices": {
        "units-are-converted-for-you": "analyse/processes#units-are-converted-for-you",
    },
    "extensibility": {
        "processes": "extend/processes",
        "workflows": "extend/workflows",
        "choosing-between-a-standard-process-and-a-library": (
            "extend/processes#choosing-between-a-standard-process-and-a-library"
        ),
        "scientific-libraries-available-to-your-process": (
            "extend/processes#scientific-libraries-available-to-your-process"
        ),
        "units-are-part-of-the-contract": "extend/processes#units-are-part-of-the-contract",
    },
    "adding_custom_datasets": {
        "keep-a-derived-dataset-current-with-a-recipe": (
            "data/derived-datasets#keep-a-derived-dataset-current-with-a-recipe"
        ),
    },
    "export_plugins": {
        "the-exports-period-must-be-reachable-from-the-datasets-cadence": (
            "deliver/dhis2-and-chap#the-exports-period-must-be-reachable-from-the-datasets-cadence"
        ),
    },
    "managed_data_api_guide": {
        "table-schemas": "extend/table-data-sources#table-schemas",
        "table-templates": "extend/table-data-sources#table-templates",
    },
    "zarr_and_geozarr": {
        "reaching-a-local-instance-from-a-hosted-page": (
            "operate/instance-guide#reaching-a-local-instance-from-a-hosted-page"
        ),
    },
}

_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Moved</title>
<link rel="canonical" href="{target}">
<meta name="robots" content="noindex">
<script>
var sections = {sections};
var anchor = location.hash.slice(1);
location.replace(sections[anchor] || "{target}" + (anchor ? "#" + anchor : ""));
</script>
<meta http-equiv="refresh" content="1; url={target}">
</head>
<body><p>This page has moved to <a href="{target}">{target}</a>.</p></body>
</html>
"""


def _relative(old: str, new: str) -> str:
    """The URL of *new* relative to the directory URL of *old*, both site paths."""
    path, _, anchor = new.partition("#")
    rel = posixpath.relpath(path or ".", old) + "/"
    return rel + (f"#{anchor}" if anchor else "")


def _has_anchor(site: Path, target: str) -> bool:
    path, _, anchor = target.partition("#")
    page = site / path / "index.html"
    if not page.is_file():
        log.warning("Redirect target page %s does not exist", path)
        return False
    if anchor and f'id="{anchor}"' not in page.read_text(encoding="utf-8"):
        log.warning("Redirect target %s has no section #%s", path, anchor)
        return False
    return True


def on_post_build(config: Any, **kwargs: Any) -> None:
    """Write a forwarding page at each old URL, once the site is built."""
    site = Path(config["site_dir"])
    for old, new in PAGES.items():
        if (site / old / "index.html").exists():
            log.warning("Redirect from %s would replace a page of the site", old)
            continue
        _has_anchor(site, new)
        sections = SECTIONS.get(old, {})
        for target in sections.values():
            _has_anchor(site, target)
        page = _PAGE.format(
            target=_relative(old, new),
            sections=json.dumps({anchor: _relative(old, target) for anchor, target in sections.items()}),
        )
        (site / old).mkdir(parents=True, exist_ok=True)
        (site / old / "index.html").write_text(page, encoding="utf-8")
