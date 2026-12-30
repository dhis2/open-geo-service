"""What tells one variant of a dataset from the others in its group, read from its collection."""

from __future__ import annotations

import re
from typing import Any

# `time: maximum`, or `t: mean` from a store that names its axis `t`, among other methods.
_TIME_METHOD = re.compile(r"(?:^|\s)(?:time|t):\s*([a-z_]+)")


def describe_variant(collection: dict[str, Any]) -> dict[str, Any]:
    """A variant's ``title``, ``period``, ``statistic`` and ``collection``.

    ``period`` is the time step, an ISO 8601 duration such as ``P1D``, None without a regular
    one; ``statistic`` the CF cell method over time, such as ``maximum``, None when none is
    declared.
    """
    dimensions = (collection.get("cube:dimensions") or {}).values()
    step = next((dim.get("step") for dim in dimensions if dim.get("type") == "temporal"), None)
    variables = [
        variable
        for variable in (collection.get("cube:variables") or {}).values()
        if (variable.get("type") or "data") == "data"
    ]
    methods = [method for variable in variables for method in variable.get("cf:cell_methods") or []]
    statistic = next((match.group(1) for method in methods if (match := _TIME_METHOD.search(method))), None)
    return {
        "title": collection.get("title") or collection.get("id") or "",
        "period": step if isinstance(step, str) else None,
        "statistic": statistic,
        "collection": collection,
    }
