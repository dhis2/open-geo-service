"""MkDocs hook: replace `<!-- openapi:endpoints -->` with the API's endpoints, from app/openapi.json.

One table per OpenAPI tag, with each operation's method, path and the first sentence of its
description, so the API reference lists every route the API has. `make app-api-types` keeps
app/openapi.json in step with the code.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

MARKER = "<!-- openapi:endpoints -->"
# The order the reference describes them in; a tag not named here follows, in order of appearance.
TAG_ORDER = [
    "Data sources",
    "Extent",
    "Ingestions",
    "Sync",
    "Datasets",
    "Icechunk",
    "Features",
    "Tables",
    "STAC",
    "Schedules",
    "Pipelines",
    "Exports",
    "Automation",
    "openEO",
    "System",
]
METHODS = ("get", "post", "put", "patch", "delete")


def _first_sentence(operation: dict[str, Any]) -> str:
    text = " ".join((operation.get("description") or "").strip().split("\n\n")[0].split())
    sentence = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0] if text else operation.get("summary", "")
    return sentence.replace("``", "`").replace("|", "\\|")


def endpoint_tables(spec: dict[str, Any]) -> str:
    """The Markdown tables for *spec*, an OpenAPI document: a bold label and a table per tag.

    Labels rather than headings, so the page's own section headings keep their anchors.
    """
    rows: dict[str, list[str]] = {}
    for path, operations in spec["paths"].items():
        for method in METHODS:
            if (operation := operations.get(method)) is not None:
                tag = (operation.get("tags") or ["Other"])[0]
                rows.setdefault(tag, []).append(f"| {method.upper()} | `{path}` | {_first_sentence(operation)} |")
    tags = [tag for tag in TAG_ORDER if tag in rows] + [tag for tag in rows if tag not in TAG_ORDER]
    sections = [
        f"**{tag}**\n\n| Method | Path | Description |\n| --- | --- | --- |\n" + "\n".join(rows[tag]) for tag in tags
    ]
    return "\n\n".join(sections)


def on_page_markdown(markdown: str, page: Any, config: Any, files: Any) -> str:
    """Fill the marker on a page that has one; MkDocs calls this for every page."""
    if MARKER not in markdown:
        return markdown
    spec_path = Path(config["config_file_path"]).parent / "app" / "openapi.json"
    return markdown.replace(MARKER, endpoint_tables(json.loads(spec_path.read_text(encoding="utf-8"))))
