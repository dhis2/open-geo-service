"""Who may read a dataset: everyone the instance lets read, or only its named readers (CLIM-1482).

A dataset is unrestricted unless an operator restricts it. A restricted dataset is read only by
operators and by the principals its policy lists (`token:<id>`, `oidc:<issuer>#<subject>`, as
`GET /me` names them). Anyone else sees its id and title, in the catalog and the listings, and is
refused everything else: 401 before signing in, 403 after (`refusal`). The policy belongs to the
dataset id, so every version, sync and republish of the dataset keeps it. It is stored in the state
database, and only restricted datasets have a row.

Reads are checked against the reader of the work being done (`current_reader`): the caller of the
request being handled, the owner of a batch job (`reading_as`), or no one, which stands for the
instance's own work, such as the scheduler, the pipeline runner and the catalog writer, and reads
everything. `docs/security/restricting-data-access.md` ("Private data") explains the whole rule.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Generator, Iterable
from contextlib import contextmanager
from contextvars import ContextVar
from typing import cast

from fastapi import HTTPException, Request

from open_geo_service import config
from open_geo_service.auth.tokens import ANONYMOUS, Principal, Tier, access_settings
from open_geo_service.ingestions.access_policy import UNRESTRICTED, DatasetAccess
from open_geo_service.ingestions.schemas import ArtifactRecord
from open_geo_service.publications.services import managed_dataset_id_for
from open_geo_service.state import db

VERSION_KEY = "access_version"
logger = logging.getLogger(__name__)


class RestrictedWithoutAuthentication(RuntimeError):
    """Datasets are restricted, but no reader can sign in on this server (`readers_can_sign_in`)."""


class AccessRefused(ValueError):
    """A restriction that cannot be set, or work that would carry a restricted dataset's data elsewhere."""


# --- the stored policies ----------------------------------------------------------------------

_cache: tuple[tuple[object, str], dict[str, DatasetAccess]] | None = None
_cache_lock = threading.Lock()


def restricted_datasets() -> dict[str, DatasetAccess]:
    """Every restricted dataset's policy, by dataset id; read again only after a write, by any process.

    Checked on every chunk request, so the rows are read once per change, not once per read.
    Raises :class:`RestrictedWithoutAuthentication` while datasets are restricted and no reader can
    sign in (`readers_can_sign_in`).
    """
    policies = stored_policies()
    if policies and not readers_can_sign_in():
        raise RestrictedWithoutAuthentication(
            f"Datasets {', '.join(policies)} are restricted, but no token or OIDC provider is configured: "
            "with authentication off anyone would read them, and with it on no one could. Configure a token "
            "or an OIDC provider (docs/setup/instance-guide.md, Authentication)."
        )
    return policies


def stored_policies() -> dict[str, DatasetAccess]:
    """The stored policies, by dataset id, whatever the configuration; `restricted_datasets` checks it."""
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


def replace_policies(policies: dict[str, DatasetAccess]) -> None:
    """Make *policies* the stored ones, as `python -m open_geo_service.restrictions restore` does."""
    with db.store_write() as connection:
        connection.execute("DELETE FROM dataset_access")
        connection.executemany(
            "INSERT INTO dataset_access VALUES (?, ?)",
            [
                (dataset_id, json.dumps(access.model_dump()))
                for dataset_id, access in policies.items()
                if access.mode == "restricted"
            ],
        )
        db.bump_version(connection, VERSION_KEY)


def policy(dataset_id: str) -> DatasetAccess:
    """The dataset's policy: its stored restriction, or unrestricted."""
    return restricted_datasets().get(dataset_id, UNRESTRICTED)


def set_policy(dataset_id: str, access: DatasetAccess) -> DatasetAccess:
    """Store the dataset's policy and rewrite the catalog, which marks a restricted dataset as needing sign-in.

    Raises AccessRefused when restricting a dataset while no one can sign in (`readers_can_sign_in`). Raises
    `bucket_policy.PublicReadsNotClosed`, with the policy stored, when the bucket may still let
    anyone read the dataset.
    """
    if access.mode == "restricted" and not readers_can_sign_in():
        raise AccessRefused(
            "A dataset can be restricted only while its readers can sign in; configure a token or an "
            "OIDC provider first (docs/setup/instance-guide.md, Authentication)."
        )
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
    from open_geo_service.ingestions import services
    from open_geo_service.profiles import build as profile_build
    from open_geo_service.stac import catalog_files
    from open_geo_service.tables.display import redraw_table_thumbnails

    # Before the catalog is written, so it describes the thumbnails a table's readers may see.
    redraw_table_thumbnails(dataset_id)
    # A profile publishes no values of a restricted table: those reading it are rebuilt.
    profile_build.datasets_changed({dataset_id})
    services.rewrite_catalog()
    catalog_files.require_public_reads_closed()
    return policy(dataset_id)


def readers_can_sign_in() -> bool:
    """Whether a restriction can hold: a token or OIDC provider is configured.

    Without one, authentication is either off, where every caller runs with the operator tier and
    reads every dataset, or on through `enabled` alone, where no reader could sign in and the STAC
    catalog has no scheme to declare for the dataset.
    """
    return access_settings().can_sign_in


def refuse_restrictions_without_authentication() -> None:
    """Refuse to start an instance that has restricted datasets but no way for their readers to sign in.

    A reader started before the writer has set the state database up starts, and
    `restricted_datasets` refuses its reads instead.
    """
    try:
        restricted_datasets()
    except db.StateDatabaseUnavailable as exc:
        logger.warning("Reads answer 503 until the state database is available: %s", exc)


# --- who is reading -------------------------------------------------------------------------

_UNSET = object()
_reader: ContextVar[object] = ContextVar("dataset_reader", default=_UNSET)


@contextmanager
def reading_as(principal: Principal | None) -> Generator[None]:
    """Check every dataset read in the block against *principal*; None reads as the instance itself."""
    token = _reader.set(principal)
    try:
        yield
    finally:
        _reader.reset(token)


def current_reader() -> Principal | None:
    """Who the reads of the work being done are for; None for the instance's own work, which reads everything.

    Set by `reading_as`; otherwise the caller of the request being handled; otherwise None, as for
    the scheduler, the pipeline runner and the catalog writer, which run outside any request.
    """
    reader = _reader.get()
    if reader is not _UNSET:
        return cast("Principal | None", reader)  # set only by reading_as
    from open_geo_service.auth.middleware import request_principal

    return request_principal()


def may_read(dataset_id: str, principal: Principal | None) -> bool:
    """Whether *principal* may read the dataset; None, the instance's own work, reads everything.

    A profile is also held to the readers of the tables and collections its rows hold values of
    (`profiles.build.held_to`), as a result is.
    """
    restricted = restricted_datasets()
    if not restricted or principal is None or principal.tier is Tier.OPERATOR:
        return True
    from open_geo_service.profiles.build import held_to

    return all(
        held not in restricted or principal.id in restricted[held].readers
        for held in {dataset_id, *held_to(dataset_id)}
    )


def readers_may_read(dataset_id: str, other_id: str) -> bool:
    """Whether every reader of *dataset_id* may also read *other_id*, so what it shows of the other is safe for them.

    True when the other is unrestricted, or both are restricted and the first's readers are among
    the other's; operators read both either way.
    """
    other = restricted_datasets().get(other_id)
    if other is None:
        return True
    own = restricted_datasets().get(dataset_id)
    return own is not None and set(own.readers) <= set(other.readers)


def readable(dataset_id: str) -> bool:
    """Whether the current reader may read the dataset."""
    return may_read(dataset_id, current_reader())


def readable_records(records: Iterable[ArtifactRecord]) -> list[ArtifactRecord]:
    """The records of datasets the current reader may read; the read check refuses the others first."""
    return [record for record in records if readable(managed_dataset_id_for(record))]


def refusal(dataset_id: str, principal: Principal | None) -> int | None:
    """The read check, as a status: None to read, 401 to sign in first, 403 for a caller who is not a reader.

    The one decision every way into a dataset's data asks, so a check endpoint for a proxy or a
    bucket credential issuer (CLIM-2054) can ask it too.
    """
    if may_read(dataset_id, principal):
        return None
    return 401 if principal is not None and principal.id == ANONYMOUS.id else 403


def require_readable(dataset_id: str, principal: Principal | None | object = _UNSET) -> None:
    """Raise 401 or 403 unless *principal*, by default the current reader, may read the dataset."""
    reader = current_reader() if principal is _UNSET else cast("Principal | None", principal)
    status = refusal(dataset_id, reader)
    if status == 401:
        raise HTTPException(401, f"Dataset '{dataset_id}' is restricted; sign in", {"WWW-Authenticate": "Bearer"})
    if status == 403:
        raise HTTPException(403, f"Dataset '{dataset_id}' is restricted to its readers")


def readable_path_dataset(request: Request) -> None:
    """A router dependency: refuse a path naming a dataset the caller may not read (`dataset_id`, `collection_id`)."""
    dataset_id = request.path_params.get("dataset_id") or request.path_params.get("collection_id")
    if dataset_id:
        require_readable(dataset_id)


# --- data carried into results ---------------------------------------------------------------

_reads: ContextVar[set[str] | None] = ContextVar("dataset_reads", default=None)


@contextmanager
def noting_reads() -> Generator[set[str]]:
    """Collect the datasets the work in the block loads, so what it makes can be held to their policies."""
    noted: set[str] = set()
    token = _reads.set(noted)
    try:
        yield noted
    finally:
        _reads.reset(token)


def load(dataset_id: str) -> None:
    """Refuse a load the current reader may not make, and record the load.

    Called where a process loads a dataset (`load_collection`, `load_features`), before it looks
    the dataset up, and not where records are listed, so a result is held only to what went into it.
    Every load is recorded, restricted or not, since a dataset can be restricted after the result
    is made.
    """
    require_readable(dataset_id)
    noted = _reads.get()
    if noted is not None:
        noted.add(dataset_id)


def _known(inputs: Iterable[str] | None) -> set[str]:
    """*inputs*, or every restricted dataset where they were never recorded.

    Work done before inputs were noted has data of unknown lineage, which may come from any of them.
    """
    return set(restricted_datasets()) if inputs is None else set(inputs)


def require_readable_inputs(inputs: Iterable[str] | None, principal: Principal | None | object = _UNSET) -> None:
    """Raise 401 or 403 unless *principal*, by default the current reader, may read everything *inputs* names.

    None stands for inputs never recorded, and is held to every restricted dataset.
    """
    for dataset_id in sorted(_known(inputs)):
        require_readable(dataset_id, principal)


def readable_inputs(inputs: Iterable[str] | None) -> bool:
    """Whether the current reader may read everything *inputs* names; None as in `require_readable_inputs`."""
    return all(readable(dataset_id) for dataset_id in _known(inputs))


def refuse_carrying(inputs: Iterable[str] | None) -> None:
    """Refuse to carry data made from *inputs* to others while any of them is restricted.

    For whatever leaves the reader's hands: a publication to a dataset, an export, a pipeline's
    delivery or dry run. None, inputs never recorded, is held to every restricted dataset. Raises
    AccessRefused naming the restricted inputs.
    """
    restricted = sorted(_known(inputs) & restricted_datasets().keys())
    if restricted:
        raise AccessRefused(
            f"The data is made from restricted datasets ({', '.join(restricted)}), so it can be "
            "downloaded by their readers but not published to a dataset or delivered elsewhere"
        )


def any_restricted() -> bool:
    """Whether any dataset is restricted, so answers to signed-in callers must stay out of shared caches."""
    return bool(restricted_datasets())
