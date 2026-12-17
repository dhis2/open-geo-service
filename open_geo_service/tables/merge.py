"""Merge a write's rows into a table dataset's stored rows, in Arrow (CLIM-1559).

The merge runs on Arrow columns rather than Python rows, so a daily write to a table of millions
of rows takes seconds: its cost is a join on the key and a few vectorised comparisons.
"""

from __future__ import annotations

import importlib
from collections.abc import Collection, Mapping
from datetime import date, datetime
from typing import Any, NamedTuple

import numpy as np
import pyarrow as pa

from open_geo_service.tables.schemas import COMPUTED_AT, WRITTEN_AT, TableSchema

pc: Any = importlib.import_module("pyarrow.compute")
"""pyarrow's compute functions, which it creates at import, so a type checker knows none of them."""


class Merge(NamedTuple):
    """What `merge_rows` returns."""

    table: pa.Table
    """The stored rows with the written ones merged in, in `row_order`, without schema metadata."""
    changed: list[date] | None
    """The first days of the periods whose values the write adds, revises or removes; none for a
    table without a period column, and None when no value changes."""
    cleared: dict[date, datetime]
    """The first days of the complete periods a computation left without rows, with when it started."""


def row_order(declared: TableSchema) -> list[tuple[str, str]]:
    """How rows are stored and returned: by collection, feature and period, as the schema has them.

    A reader of the file then finds a feature's periods together. A schema with none of those
    columns orders by its key.
    """
    located = [
        column
        for meaning in ("collection_id", "feature_id", "period_start")
        if (column := declared.represented_by(meaning))
    ]
    return [(name, "ascending") for name in located or declared.key]


def merge_rows(
    existing: pa.Table | None,
    new: pa.Table,
    declared: TableSchema,
    collection_id: str | None,
    complete_starts: Collection[date] = (),
    cleared: Mapping[date, datetime] | None = None,
) -> Merge:
    """The dataset's rows, *existing*, with *new* merged in: one row per key, the written one where they meet.

    A stored row a later computation wrote, by `computed_at`, is left alone, so a result
    delivered late never replaces a newer one. A row with no `computed_at`, from a data source or
    written before the column existed, is never later, so it neither blocks nor is protected.
    A written row equal to the stored one in its values keeps the stored row and its `written_at`,
    taking only the written `computed_at`, so sending the same values again changes nothing.

    With a column representing `collection_version`, when every written row names one version of
    the collection, the collection's rows of any other version are dropped, so values for two
    boundary versions never mix. A stored row of a period starting on one of *complete_starts*
    that *new* lacks is dropped, unless a later computation wrote it; and where a later
    computation wrote a complete period, *new* adds no key that computation left out. So a write
    that leaves out a missing value removes the stored one, and a result delivered late does
    neither undo. *cleared*, the periods earlier computations left without rows, keeps a period a
    later computation emptied empty: *new* adds no row to it. The merge returns it updated: a
    complete period *new* leaves without rows is added, with the written `computed_at`, and a
    period that now has rows leaves it.

    Rows keep their stored place, a replaced one too, and new keys follow, before sorting by
    `row_order`, so ties in it keep a stable order and the same write merges to the same table.
    """
    stored = (existing if existing is not None else declared.arrow.empty_table()).replace_schema_metadata(None)
    new = new.replace_schema_metadata(None)
    removed: list[pa.Table] = []

    version_column, collection_column = (
        declared.represented_by("collection_version"),
        declared.represented_by("collection_id"),
    )
    if version_column and collection_column and collection_id is not None:
        versions = pc.unique(new.column(version_column))
        if len(versions) == 1 and versions[0].is_valid:
            other_version = pc.and_(
                pc.equal(stored.column(collection_column), collection_id),
                pc.invert(pc.fill_null(pc.equal(stored.column(version_column), versions[0]), False)),
            )
            # Filtered only when needed: a filter copies the whole table, even when it keeps every row.
            if pc.any(other_version).as_py():
                removed.append(stored.filter(other_version))
                stored = stored.filter(pc.invert(other_version))

    matched = _matches(stored, new, declared)
    current = stored.take(matched)

    differs = pc.is_null(matched)
    for name in declared.names:
        if name not in (WRITTEN_AT, COMPUTED_AT):
            differs = pc.or_(differs, _distinct(current.column(name), new.column(name)))
    later = pc.fill_null(pc.greater(current.column(COMPUTED_AT), new.column(COMPUTED_AT)), False)
    taken = pc.invert(later).combine_chunks()
    written_at = pc.if_else(differs, new.column(WRITTEN_AT), current.column(WRITTEN_AT))
    new = new.set_column(new.schema.get_field_index(WRITTEN_AT), new.schema.field(WRITTEN_AT), written_at)

    indices = pc.fill_null(matched, -1).to_numpy()
    is_matched = np.zeros(stored.num_rows, dtype=bool)
    is_matched[indices[indices >= 0]] = True
    period_column = declared.represented_by("period_start")
    gone = np.zeros(stored.num_rows, dtype=bool)
    if complete_starts and period_column and new.num_rows:
        in_complete = pc.is_in(stored.column(period_column), pa.array(list(complete_starts), pa.date32())).to_numpy(
            zero_copy_only=False
        )
        # Every written row shares one `computed_at`; a stored row a later computation wrote stays.
        newer = pc.fill_null(pc.greater(stored.column(COMPUTED_AT), new.column(COMPUTED_AT)[0]), False)
        newer = newer.to_numpy(zero_copy_only=False)
        gone = in_complete & ~is_matched & ~newer
        removed.append(stored.filter(pa.array(gone)))
        # A key a later computation of the period left out stays out.
        newer_periods = pc.unique(stored.filter(pa.array(in_complete & newer)).column(period_column))
        left_out = pc.and_(pc.is_null(matched), pc.is_in(new.column(period_column), newer_periods))
        taken = pc.and_(taken, pc.invert(left_out)).combine_chunks()

    # Every written row shares one `computed_at`; a period a later computation emptied takes none of them.
    computed: datetime | None = new.column(COMPUTED_AT)[0].as_py() if new.num_rows else None
    emptied_at = dict(cleared or {})
    if period_column and computed is not None:
        emptied = [start for start, when in emptied_at.items() if when > computed]
        if emptied:
            in_emptied = pc.is_in(new.column(period_column), pa.array(emptied, pa.date32()))
            taken = pc.and_(taken, pc.invert(in_emptied)).combine_chunks()

    # Stored rows that go: replaced by a written row, or of a complete period the write lacks.
    replaced = np.zeros(stored.num_rows, dtype=bool)
    replaced[indices[(indices >= 0) & taken.to_numpy(zero_copy_only=False)]] = True
    kept = ~(replaced | gone)

    # The rows that stay, sorted on their order columns alone, then taken: one copy of the table.
    stays = np.flatnonzero(np.concatenate([kept, taken.to_numpy(zero_copy_only=False)]))
    position = np.concatenate(
        [np.arange(stored.num_rows), pc.fill_null(matched, pa.array(stored.num_rows + np.arange(new.num_rows)))]
    )
    order = row_order(declared)
    keys = _stacked(stored, new, [name for name, _ in order], stays)
    keys = keys.append_column("__position", pa.array(position[stays]))
    merged = _stacked(stored, new, declared.names, stays[pc.sort_indices(keys, [*order, ("__position", "ascending")])])

    changed_rows = pa.concat_tables([*removed, new.filter(pc.and_(taken, differs))])
    if changed_rows.num_rows == 0:
        changed = None
    elif period_column is None:
        changed = []
    else:
        changed = sorted(pc.unique(changed_rows.column(period_column)).to_pylist())
    if period_column:
        with_rows = set(pc.unique(merged.column(period_column)).to_pylist())
        emptied_at = {start: when for start, when in emptied_at.items() if start not in with_rows}
        if computed is not None:
            for start in set(complete_starts) - with_rows:
                if start not in emptied_at or emptied_at[start] < computed:
                    emptied_at[start] = computed
    return Merge(merged, changed, emptied_at)


def _matches(stored: pa.Table, new: pa.Table, declared: TableSchema) -> pa.Array:
    """For each row of *new*, the index of the stored row with its key, or null."""
    stored_keys, new_keys = _key_codes(stored, new, declared)
    return (
        stored_keys.append_column("__stored", pa.array(np.arange(stored.num_rows)))
        .join(
            new_keys.append_column("__new", pa.array(np.arange(new.num_rows))),
            keys=stored_keys.column_names,
            join_type="right outer",
        )
        .sort_by("__new")
        .column("__stored")
        .combine_chunks()
    )


def _stacked(stored: pa.Table, new: pa.Table, names: list[str], indices: np.ndarray | pa.Array) -> pa.Table:
    """The rows at *indices* of *stored* followed by *new*, for the columns *names*.

    Taken a column at a time: a take on a table of two chunks first copies it whole into one.
    """
    columns = [
        pa.concat_arrays([stored.column(name).combine_chunks(), new.column(name).combine_chunks()]).take(indices)
        for name in names
    ]
    return pa.Table.from_arrays(columns, schema=pa.schema([stored.schema.field(name) for name in names]))


def _key_codes(stored: pa.Table, new: pa.Table, declared: TableSchema) -> tuple[pa.Table, pa.Table]:
    """Each table's key columns as integer codes, the same in both, with null a code of its own.

    Arrow's joins never match a null key, and key columns such as `weights` or `member` are null
    for most rows: in the codes, a null matches a null.
    """
    stored_codes, new_codes = {}, {}
    for index, name in enumerate(declared.key):
        both = pa.concat_arrays([stored.column(name).combine_chunks(), new.column(name).combine_chunks()])
        encoded = pc.dictionary_encode(both, null_encoding="encode").indices
        stored_codes[f"__key{index}"] = encoded.slice(0, stored.num_rows)
        new_codes[f"__key{index}"] = encoded.slice(stored.num_rows)
    return pa.table(stored_codes), pa.table(new_codes)


def _distinct(left: pa.ChunkedArray | pa.Array, right: pa.ChunkedArray | pa.Array) -> pa.ChunkedArray | pa.Array:
    """Whether each pair of values differs, where null equals null and differs from any value."""
    return pc.or_(
        pc.fill_null(pc.not_equal(left, right), False),
        pc.not_equal(pc.is_null(left), pc.is_null(right)),
    )
