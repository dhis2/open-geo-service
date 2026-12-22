"""The sha256 multihash a STAC `file:checksum` holds: `1220` and the hex digest."""

from __future__ import annotations

import hashlib
from pathlib import Path

_CHUNK = 1 << 20


def multihash(content: bytes) -> str:
    """The multihash of *content*."""
    return "1220" + hashlib.sha256(content).hexdigest()


def multihash_of_file(path: Path) -> str:
    """The multihash of a local file, read in chunks so a large file is never held in memory."""
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(_CHUNK):
            digest.update(chunk)
    return "1220" + digest.hexdigest()
