"""The rows a table write takes: typed to the dataset's schema and checked against what its columns represent.

Rows come as Python mappings, such as a CSV's or an API body's, or as an Arrow table, such as a
profile build's or a pipeline delivery's. Mappings are typed one row at a time, which names the
row a wrong value is in; an Arrow table is cast a column at a time. The rules that follow from
the schema (docs/plugins/tables.md, Table schemas) are then checked once, over whole columns, for
both, so a write of millions of rows checks them in seconds.
"""

from __future__ import annotations

import importlib
import math
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, date, datetime
from typing import Any

import numpy as np
import pyarrow as pa

from open_geo_service.tables.schemas import COMPUTED_AT, TYPES, WRITTEN_AT, TableSchema

pc: Any = importlib.import_module("pyarrow.compute")
"""pyarrow's compute functions, which it creates at import, so a type checker knows none of them."""

_INT_RANGES = {"int32": (-(2**31), 2**31 - 1), "int64": (-(2**63), 2**63 - 1)}


def checked_table(
    rows: Iterable[Mapping[str, Any]] | pa.Table,
    *,
    dataset_id: str,
    declared: TableSchema,
    fixed: Mapping[str, str],
    feature_ids: set[str] | None,
    collection_id: str | None,
    period_start: Callable[[date], date] | None,
    unit: str | None,
    written_at: datetime,
    computed_at: datetime | None,
) -> pa.Table:
    """*rows* as the stored columns of *declared*, or ValueError naming the first row refused.

    *fixed* holds the columns the write fills itself, the dataset and collection ids and the
    collection's version: a row may name them only with the same value. *feature_ids* are the
    collection's, *period_start* the start of the period holding a day, and *unit* the dataset's,
    None before its first write.
    """
    table = _from_arrow(rows, declared, fixed) if isinstance(rows, pa.Table) else _from_mappings(rows, declared, fixed)
    if table.num_rows == 0:
        raise ValueError(f"no rows to write to table dataset '{dataset_id}'")
    for column in declared.columns:
        if not column.nullable:
            _refuse(pc.is_null(table.column(column.name)), f"{column.name} must have a value")
    if feature := declared.represented_by("feature_id"):
        features = table.column(feature)
        _refuse(pc.equal(features, ""), f"{feature} must be a non-empty string")
        if feature_ids is not None:
            _refuse(
                pc.invert(pc.is_in(features, value_set=pa.array(sorted(feature_ids), pa.string()))),
                f"feature '{{value}}' is not in feature collection '{collection_id}'",
                features,
            )
    if coverage_column := declared.represented_by("coverage"):
        coverage = table.column(coverage_column)
        _refuse(
            pc.or_(pc.less(coverage, 0), pc.greater(coverage, 1)),
            f"{coverage_column} must be between 0 and 1, got {{value}}",
            coverage,
        )
        for name in declared.values:
            values = table.column(name)
            _refuse(
                pc.and_(pc.equal(coverage, 0), pc.is_valid(values)),
                f"{name} {{value}} has coverage 0; a feature with no valid data has no value, "
                "so store None rather than a number",
                values,
            )
    if (period := declared.represented_by("period_start")) and period_start is not None:
        days = table.column(period)
        unique = pc.unique(days)
        starts = pa.array([period_start(day) for day in unique.to_pylist()], pa.date32())
        table = table.set_column(
            table.schema.get_field_index(period), period, starts.take(pc.index_in(days, value_set=unique))
        )
    if unit_column := declared.represented_by("unit"):
        units = table.column(unit_column)
        first = unit if unit is not None else pc.drop_null(units)[0].as_py() if units.null_count < len(units) else None
        if first is not None:
            _refuse(
                pc.not_equal(units, first),
                f"table dataset '{dataset_id}' is in {first}; it cannot take rows in {{value}}",
                units,
            )
    # The columns the write fills hold one value, so they tell no two rows apart.
    _refuse_repeated_keys(table, [name for name in declared.key if name not in fixed])
    count, stamp = table.num_rows, TYPES["timestamp"]
    table = table.append_column(WRITTEN_AT, pa.repeat(pa.scalar(written_at, stamp), count))
    table = table.append_column(COMPUTED_AT, pa.repeat(pa.scalar(computed_at, stamp), count))
    return table.cast(declared.arrow)


def _from_mappings(rows: Iterable[Mapping[str, Any]], declared: TableSchema, fixed: Mapping[str, str]) -> pa.Table:
    """The declared columns of *rows*, each value typed as its column stores it."""
    columns: dict[str, list[Any]] = {column.name: [] for column in declared.columns}
    for index, row in enumerate(rows):
        for name, value in _typed_row(row, index=index, schema=declared, fixed=fixed).items():
            columns[name].append(value)
    return pa.table({column.name: pa.array(columns[column.name], TYPES[column.type]) for column in declared.columns})


def _typed_row(row: object, *, index: int, schema: TableSchema, fixed: Mapping[str, str]) -> dict[str, Any]:
    """One row's declared columns, typed, or ValueError naming the row."""
    if not isinstance(row, Mapping):
        raise ValueError(f"row {index}: expected a mapping, got {type(row).__name__}")
    unknown = sorted(set(row) - {column.name for column in schema.columns})
    if unknown:
        raise ValueError(f"row {index}: unknown columns {unknown}")
    missing = [column.name for column in schema.columns if column.required and column.name not in row]
    if missing:
        raise ValueError(f"row {index}: missing required columns {missing}")
    for name, expected in fixed.items():
        if row.get(name, expected) != expected:
            raise ValueError(f"row {index}: {name} '{row[name]}' does not match '{expected}' this write is for")
    return {
        column.name: _typed(fixed.get(column.name, row.get(column.name)), column.name, column.type, index=index)
        for column in schema.columns
    }


def _from_arrow(table: pa.Table, declared: TableSchema, fixed: Mapping[str, str]) -> pa.Table:
    """The declared columns of *table*, each cast to its column's type, as `_typed` types a value."""
    unknown = sorted(set(table.column_names) - {column.name for column in declared.columns})
    if unknown:
        raise ValueError(f"unknown columns {unknown}")
    missing = [column.name for column in declared.columns if column.required and column.name not in table.column_names]
    if missing:
        raise ValueError(f"missing required columns {missing}")
    count, arrays = table.num_rows, {}
    for column in declared.columns:
        name, target = column.name, TYPES[column.type]
        if name in fixed:
            if name in table.column_names:
                given = table.column(name)
                _refuse(
                    pc.not_equal(given, fixed[name]),
                    f"{name} '{{value}}' does not match '{fixed[name]}' this write is for",
                    given,
                )
            arrays[name] = pa.repeat(pa.scalar(fixed[name], target), count)
        elif name not in table.column_names:
            arrays[name] = pa.nulls(count, target)
        else:
            arrays[name] = _cast(table.column(name), name, column.type)
    return pa.table(arrays)


def _cast(values: pa.ChunkedArray, name: str, kind: str) -> pa.ChunkedArray:
    """*values* as a column of type *kind* stores them; refused as `_typed` refuses a value."""
    source, target = values.type, TYPES[kind]
    allowed = {
        "string": pa.types.is_string(source) or pa.types.is_large_string(source),
        "double": pa.types.is_integer(source) or pa.types.is_floating(source),
        "int32": pa.types.is_integer(source),
        "int64": pa.types.is_integer(source),
        "bool": pa.types.is_boolean(source),
        "date": pa.types.is_date(source),
        "timestamp": pa.types.is_timestamp(source) and source.tz is not None,
    }[kind]
    if not (allowed or pa.types.is_null(source)):
        article = "an" if kind[0] in "aeiou" else "a"
        raise ValueError(f"{name} must be {article} {kind}, not {source}")
    if kind == "double":
        values = pc.cast(values, target)
        _refuse(pc.is_inf(values), f"{name} must be finite")
        # NaN means missing, as in a row of numbers.
        return pc.if_else(pc.is_nan(values), pa.scalar(None, target), values)
    try:
        return pc.cast(values, target)
    except pa.ArrowInvalid:
        raise ValueError(f"{name} has a value outside the {kind} range") from None


def _refuse(failing: pa.ChunkedArray | pa.Array, message: str, column: pa.ChunkedArray | None = None) -> None:
    """Raise ValueError naming the first row *failing* marks; a null marks none.

    `{value}` in *message* is that row's value in *column*.
    """
    marked = pc.fill_null(failing, False)
    if pc.any(marked).as_py():
        index = int(np.flatnonzero(marked.to_numpy(zero_copy_only=False))[0])
        value = column[index].as_py() if column is not None else None
        raise ValueError(f"row {index}: {message.format(value=value)}")


def _refuse_repeated_keys(table: pa.Table, key: Iterable[str]) -> None:
    """Refuse a write with two rows of one *key*, naming the later; a null equals a null in a key.

    By sorting and comparing neighbours, which holds far less than hashing every key would.
    """
    names = list(key)
    if not names or table.num_rows < 2:
        return
    order = pc.sort_indices(table.select(names), [(name, "ascending") for name in names])
    same: Any = None
    for name in names:
        column = table.column(name).take(order)
        later, earlier = column.slice(1), column.slice(0, len(column) - 1)
        equal = pc.or_(pc.fill_null(pc.equal(later, earlier), False), pc.and_(pc.is_null(later), pc.is_null(earlier)))
        same = equal if same is None else pc.and_(same, equal)
    if pc.any(same).as_py():
        at = int(np.flatnonzero(same.to_numpy(zero_copy_only=False))[0])
        second = max(order[at].as_py(), order[at + 1].as_py())
        raise ValueError(f"row {second}: another row in this write has the same key")


def _typed(value: object, name: str, kind: str, *, index: int) -> Any:
    """*value* as a column of type *kind* stores it, None for a missing one, or ValueError naming the row."""
    if value is None:
        return None
    if kind == "string" and isinstance(value, str):
        return value
    if kind == "double":
        return _number(value, name, index=index)
    if kind in _INT_RANGES and isinstance(value, int) and not isinstance(value, bool):
        low, high = _INT_RANGES[kind]
        if not low <= value <= high:
            raise ValueError(f"row {index}: {name} {value} is outside the {kind} range")
        return value
    if kind == "bool" and isinstance(value, bool):
        return value
    if kind == "date":
        return _date(value, name, index=index)
    if kind == "timestamp":
        return utc(value, f"row {index}: {name}")
    article = "an" if kind[0] in "aeiou" else "a"
    raise ValueError(f"row {index}: {name} must be {article} {kind}, got {value!r}")


def _date(value: object, name: str, *, index: int) -> date:
    """A date, from a date or an ISO date string. A datetime is refused: periods are days."""
    if isinstance(value, datetime):
        raise ValueError(f"row {index}: {name} must be a date, not a datetime")
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise ValueError(f"row {index}: {name} must be a date or an ISO date string, got {value!r}")


def _number(value: object, name: str, *, index: int) -> float | None:
    """A finite float, or None for a missing one. NaN means missing; infinity and booleans are refused."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"row {index}: {name} must be a number or None, got {value!r}")
    number = float(value)
    if math.isnan(number):
        return None
    if math.isinf(number):
        raise ValueError(f"row {index}: {name} must be finite")
    return number


def utc(value: object, name: str) -> datetime:
    """*value*, a timezone-aware datetime, in UTC; ValueError naming *name* for anything else."""
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError(f"{name} must be a timezone-aware datetime")
    return value.astimezone(UTC)
