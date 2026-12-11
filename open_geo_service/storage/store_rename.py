"""Rename each raster's Icechunk repository from ``<id>.icechunk`` to ``data.icechunk`` (CLIM-2196).

Its folder already names the dataset. The writer renames the repositories when it starts
(:func:`rename_on_start`), before it sets up the state database, whose schema step 2 then rewrites
the paths recorded in it with :func:`renamed_paths`; an import from the files before the database
gets the same rewrite. A repository is renamed in place, and Icechunk's own paths inside it are
relative, so nothing in it changes. A catalog in a bucket is moved by hand (instance guide).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from open_geo_service.storage import layout

logger = logging.getLogger(__name__)

# A recorded path to a repository under its old name, relative or absolute: the same id twice.
_RECORDED = re.compile(r"(rasters/([^/\"\\]+))/\2\.icechunk(?![\w.-])")


def renamed_paths(text: str) -> str:
    """*text*, a stored record as JSON, with every path to a repository's old name moved to its new one."""
    return _RECORDED.sub(rf"\1/{layout.RASTER_STORE}", text)


def pending_renames() -> list[tuple[Path, Path]]:
    """The repositories in the data folder still under their old name, each with its new path."""
    rasters = layout.kind_root(layout.Kind.RASTER)
    if not rasters.is_dir():
        return []
    old = ((folder / f"{folder.name}.icechunk", folder) for folder in sorted(rasters.iterdir()))
    # A dataset whose id is `data` has the new name already.
    return [
        (store, folder / layout.RASTER_STORE)
        for store, folder in old
        if store.is_dir() and store.name != layout.RASTER_STORE
    ]


def rename_on_start() -> None:
    """Rename the repositories still under their old name; run by the writer before it takes its lease.

    Raises :class:`RuntimeError` when a dataset has both, rather than choose one.
    """
    renames = pending_renames()
    if not renames:
        return
    from open_geo_service.storage import writer_lease

    with writer_lease.hold("server, renaming raster repositories to data.icechunk", state=False):
        for old, new in renames:
            if new.exists():
                raise RuntimeError(f"both {old} and {new} exist; keep one of them, then start again")
            old.rename(new)
    logger.info("Renamed %d raster repositories to %s", len(renames), layout.RASTER_STORE)
