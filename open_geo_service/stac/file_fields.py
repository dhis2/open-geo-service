"""The STAC file extension's fields (`file:size`, `file:checksum`) of the files an asset serves."""

from __future__ import annotations

import hashlib
import threading
from datetime import datetime
from pathlib import Path

from open_geo_service import storage


def file_fields(path: Path) -> dict[str, object]:
    """`file:size` and `file:checksum` of a single file an asset serves, as the file extension defines them.

    Only for a file: a Zarr or Icechunk store is a directory of chunks, with neither one size nor
    one checksum. The checksum is a sha256 multihash (`1220` and the hex digest), computed once
    for each version of the file, as its key, size and time of writing identify it. Size and
    checksum come from one read, and a checksum is cached only when the file did not change during
    the read, so a file replaced in between (a thumbnail refresh) can't pair one version's size
    with the other's checksum. A process reads each version once, so a large GeoParquet file or
    tile archive is read once after a start, not on every catalog rewrite.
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
    checksum = _multihash(data)
    after = storage.stat(path)
    if after is not None and (after.key, after.size, after.modified) == version:
        with _CHECKSUMS_LOCK:
            _CHECKSUMS[version] = checksum
            while len(_CHECKSUMS) > 1024:
                _CHECKSUMS.pop(next(iter(_CHECKSUMS)))
    return {"file:size": len(data), "file:checksum": checksum}


def content_fields(content: bytes) -> dict[str, object]:
    """`file:size` and `file:checksum` of a file written from *content*, such as a style the catalog writes."""
    return {"file:size": len(content), "file:checksum": _multihash(content)}


def _multihash(content: bytes) -> str:
    """A sha256 multihash: `1220` and the hex digest."""
    return "1220" + hashlib.sha256(content).hexdigest()


_CHECKSUMS: dict[tuple[str, int, datetime], str] = {}
"""Checksums by file version, oldest first; `file_fields` keeps the latest 1024, three for each vector collection."""


# Routes run in a thread pool, so two requests evicting at once could pop the same entry.
_CHECKSUMS_LOCK = threading.Lock()
