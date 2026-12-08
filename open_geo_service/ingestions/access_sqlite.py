"""Dataset access policies in the state database, one row per restricted dataset.

The store behind `restricted_datasets` and `set_policy` in `ingestions/access.py`, which keeps the
policies in `artifacts/access.json`. Only restricted datasets have a row. The rules around a
write (authentication must be on, the catalog is rewritten after it) stay in `access.py`. Nothing
calls this module until the switch to the state database.
"""

from __future__ import annotations

import json
import threading

from open_geo_service import config
from open_geo_service.ingestions.access_policy import DatasetAccess
from open_geo_service.state import db

VERSION_KEY = "access_version"

_cache: tuple[tuple[object, str], dict[str, DatasetAccess]] | None = None
_cache_lock = threading.Lock()


def restricted_datasets() -> dict[str, DatasetAccess]:
    """Every restricted dataset's policy, by dataset id; read again only after a write, by any process.

    Checked on every chunk request, so the rows are read once per change, not once per read.
    """
    global _cache
    key = (db.database_path(config.get_data_root()), db.version(VERSION_KEY))
    with _cache_lock:
        if _cache is not None and _cache[0] == key:
            return _cache[1]
    rows = db.connection().execute("SELECT dataset_id, policy FROM dataset_access ORDER BY dataset_id")
    policies = {dataset_id: DatasetAccess.model_validate_json(policy) for dataset_id, policy in rows}
    with _cache_lock:
        _cache = (key, policies)
    return policies


def store_policy(dataset_id: str, access: DatasetAccess) -> None:
    """Store the dataset's policy: a restricted one as its row, an unrestricted one as no row."""
    with db.store_write() as connection:
        if access.mode == "restricted":
            connection.execute(
                "INSERT INTO dataset_access VALUES (?, ?) "
                "ON CONFLICT (dataset_id) DO UPDATE SET policy = excluded.policy",
                (dataset_id, json.dumps(access.model_dump())),
            )
        else:
            connection.execute("DELETE FROM dataset_access WHERE dataset_id = ?", (dataset_id,))
        db.bump_version(connection, VERSION_KEY)
