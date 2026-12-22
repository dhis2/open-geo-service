"""The STAC file extension's fields (`file:size`, `file:checksum`) of the files an asset serves."""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path

from open_geo_service import storage
from open_geo_service.shared.checksums import multihash


def recorded_file_fields(path: Path, checksum: str | None) -> dict[str, object]:
    """`file:size` of a data file, and the `file:checksum` recorded when it was written.

    For a feature collection's GeoParquet file and tile archive and a table's Parquet file, which
    may be large: hashing them here would read every one on each start. A file written before its
    checksum was recorded has its size alone.
    """
    return {"file:size": storage.size(path), **({"file:checksum": checksum} if checksum else {})}


def file_fields(path: Path) -> dict[str, object]:
    """`file:size` and `file:checksum` of a single file an asset serves, as the file extension defines them.

    Only for a file: a Zarr or Icechunk store is a directory of chunks, with neither one size nor
    one checksum. The checksum is a sha256 multihash (`1220` and the hex digest), computed once
    for each version of the file, as its key, size and time of writing identify it. Size and
    checksum come from one read, and a checksum is cached only when the file did not change during
    the read, so a file replaced in between (a thumbnail refresh) can't pair one version's size
    with the other's checksum. It reads the whole file, once per version and process, so it is
    for a thumbnail; data files have their checksums recorded instead (`recorded_file_fields`).
    """
    found = storage.stat(path)
    if found is None:
        raise FileNotFoundError(path)
    version = (found.key, found.size, found.modified)
    with _CHECKSUMS_LOCK:
        cached = _CHECKSUMS.get(version)
    if cached is not None:
        return {"file:size": found.size, "file:checksum": cached}
    # Read and hashed outside the lock, so one large file does not hold up every other request.
    data = storage.read(path)
    checksum = multihash(data)
    after = storage.stat(path)
    if after is not None and (after.key, after.size, after.modified) == version:
        with _CHECKSUMS_LOCK:
            _CHECKSUMS[version] = checksum
            while len(_CHECKSUMS) > 256:
                _CHECKSUMS.pop(next(iter(_CHECKSUMS)))
    return {"file:size": len(data), "file:checksum": checksum}


def content_fields(content: bytes) -> dict[str, object]:
    """`file:size` and `file:checksum` of a file written from *content*, such as a style the catalog writes."""
    return {"file:size": len(content), "file:checksum": multihash(content)}


_CHECKSUMS: dict[tuple[str, int, datetime], str] = {}
"""Checksums by file version, oldest first; `file_fields` keeps the latest 256."""


# Routes run in a thread pool, so two requests evicting at once could pop the same entry.
_CHECKSUMS_LOCK = threading.Lock()
