"""Copy the dataset restrictions out of the state database, and put a copy back before the writer starts.

    python -m open_geo_service.restrictions export <file>
    python -m open_geo_service.restrictions restore <file>

The file maps each restricted dataset id to its policy, as `PUT /datasets/{id}/access` takes it,
and as `artifacts/access.json` held them before the state database. `export` runs beside the
writer. `restore` replaces every stored restriction with the file's; it runs with the writer
stopped, as when restoring the writer's volume from a snapshot (docs/operate/instance-guide.md, "Restoring").
"""

from __future__ import annotations

import argparse
import os
import sys
import uuid
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from open_geo_service.ingestions import access
from open_geo_service.ingestions.access_policy import DatasetAccess
from open_geo_service.state import db, migrate
from open_geo_service.storage import writer_lease

_POLICIES = TypeAdapter(dict[str, DatasetAccess])


def _replace(path: Path, data: bytes) -> None:
    """Write *data* to *path* whole or not at all, so a failed export keeps the previous copy.

    The file is readable by its owner only: it names the restricted datasets and who may read them.
    """
    staged = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")  # beside it, for an atomic rename
    try:
        with os.fdopen(os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
            file.write(data)
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    """Export the configured instance's restrictions to a file, or restore them from one."""
    parser = argparse.ArgumentParser(description="Export or restore the dataset restrictions.")
    parser.add_argument("action", choices=["export", "restore"])
    parser.add_argument("file", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "export":
            stored = access.stored_policies()
            _replace(args.file, _POLICIES.dump_json(stored, indent=2) + b"\n")
            print(f"Exported {len(stored)} restriction(s) to {args.file}.")
            return 0
        policies = _POLICIES.validate_json(args.file.read_bytes())
        # Only the data folder's lock: the bucket's lease is the lost writer's until the writer starts.
        with writer_lease.hold("restrictions restore", bucket=False):
            access.replace_policies(policies)
    except (
        OSError,
        ValidationError,
        writer_lease.WriterLeaseHeld,
        db.StateDatabaseUnavailable,
        db.StateDatabaseTooNew,
        migrate.StateDatabaseMissing,
        migrate.LayoutMigrationPending,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    restricted = sum(policy.mode == "restricted" for policy in policies.values())
    print(f"Restored {restricted} restriction(s) from {args.file}. Start the writer.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
