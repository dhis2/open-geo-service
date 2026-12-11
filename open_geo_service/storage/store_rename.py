"""Rename each raster's Icechunk repository from ``<id>.icechunk`` to ``data.icechunk`` (CLIM-2196).

Its folder already names the dataset. Whoever sets the state database up renames the repositories
first (:func:`rename_stores`), and the database's schema step 2 then rewrites the paths recorded in
it with :func:`renamed_paths`; an import from the files before the database gets the same rewrite.
A repository is renamed in place, and Icechunk's own paths inside it are relative, so nothing in
it changes. A catalog in a bucket is moved by hand (instance guide).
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


def rename_stores(data_root: Path) -> None:
    """Rename the repositories of the instance at *data_root* still under their old name.

    Run by whoever sets the state database up, holding the writer lease (`state/migrate.py`), so a
    script's first write renames them as the server's start does. Raises :class:`RuntimeError`
    when a dataset has both, rather than choose one.
    """
    rasters = data_root / layout.CATALOG / layout.Kind.RASTER.value
    if not rasters.is_dir():
        return
    old = ((folder / f"{folder.name}.icechunk", folder / layout.RASTER_STORE) for folder in sorted(rasters.iterdir()))
    # A dataset whose id is `data` has the new name already.
    renames = [(store, new) for store, new in old if store.is_dir() and store != new]
    for store, new in renames:
        if new.exists():
            raise RuntimeError(f"both {store} and {new} exist; keep one of them, then start again")
        store.rename(new)
    if renames:
        logger.info("Renamed %d raster repositories to %s", len(renames), layout.RASTER_STORE)
