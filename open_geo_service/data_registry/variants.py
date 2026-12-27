"""Variants of a dataset, and the keywords a template adds to its published collection.

A variant is the same variable from the same source at another period or with another temporal
statistic, such as the daily maximum of a daily mean. Each stays a dataset of its own, and a
template says which dataset it is a variant of (`variant_of`); the dataset it names and its
variants are one group, published as `related` links between their collections. See "Variants"
in the dataset template guide.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from open_geo_service.shared.urls import require_segment_safe_id


def check_variant_of(template: dict[str, Any], *, where: str) -> None:
    """Refuse a malformed `variant_of`; *where* names the template in the message."""
    template_id = template.get("id")
    main = template.get("variant_of")
    if main is not None:
        if not isinstance(main, str) or not main:
            raise ValueError(f"{where}: 'variant_of' must be the id of another dataset template")
        require_segment_safe_id(main, "variant_of", where=where)
        if main == template_id:
            raise ValueError(f"{where}: 'variant_of' names the template itself")


def check_keywords(template: dict[str, Any], *, where: str) -> None:
    """Refuse `keywords` that are not a list of words; *where* names the template in the message."""
    keywords = template.get("keywords")
    if keywords is not None and (
        not isinstance(keywords, list) or not all(isinstance(word, str) and word.strip() for word in keywords)
    ):
        raise ValueError(f"{where}: 'keywords' must be a list of words")


def unresolved(templates: list[dict[str, Any]]) -> dict[str, str]:
    """The templates whose `variant_of` leads nowhere, each with why: an id no template has, or a loop."""
    by_id = {template["id"]: template for template in templates}
    problems: dict[str, str] = {}
    for template in templates:
        main = template.get("variant_of")
        if not isinstance(main, str):
            continue
        if main not in by_id:
            problems[template["id"]] = f"'variant_of' names '{main}', which no dataset template has"
        elif by_id.get(main_of(template["id"], by_id.get), {}).get("variant_of"):
            problems[template["id"]] = "'variant_of' leads round in a loop"
    return problems


def main_of(dataset_id: str, template_of: Callable[[str], dict[str, Any] | None]) -> str:
    """The dataset a group is named by: *dataset_id*, or the one its `variant_of` leads to.

    A variant of a variant leads on to the first; a loop ends where it would repeat.
    """
    seen = {dataset_id}
    current = dataset_id
    while (template := template_of(current)) is not None:
        main = template.get("variant_of")
        if not isinstance(main, str) or main in seen:
            break
        seen.add(main)
        current = main
    return current


def keywords_of(template: dict[str, Any]) -> list[str]:
    """The keywords a template declares, trimmed."""
    keywords = template.get("keywords")
    if not isinstance(keywords, list):
        return []
    return [word.strip() for word in keywords if isinstance(word, str) and word.strip()]
