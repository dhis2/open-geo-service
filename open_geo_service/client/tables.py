"""A table's or feature collection's rows, as the JavaScript library reads them (`tables/rows.ts`).

Needs the ``tables`` extra (pandas, pyarrow, GeoPandas), imported only when rows are read.
"""

from __future__ import annotations

import importlib.util
import io
from datetime import date
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import geopandas as gpd
    import pandas as pd

_TABLES_INSTALL_HINT = (
    "Reading tables and feature collections needs extra dependencies that are not part of the "
    "base client. Install them with: pip install 'open-geo-service[tables]'"
)


def _require(*modules: str) -> None:
    if any(importlib.util.find_spec(module) is None for module in modules):
        raise ModuleNotFoundError(_TABLES_INSTALL_HINT)


def read_rows(file: bytes, collection: dict[str, Any]) -> pd.DataFrame:
    """The rows of a Parquet file, with each period's name as ``period`` where the collection names a period type.

    ``2026-01``, ``2026-W01``, as Open Geo Service names a period, from the column its
    ``table:columns`` says represents ``period_start``.
    """
    _require("pandas", "pyarrow")
    import pandas as pd

    from open_geo_service.tables.periods import period_label

    rows = pd.read_parquet(io.BytesIO(file))
    columns = collection.get("table:columns") or []
    period = next((column for column in columns if column.get("ogs:represents") == "period_start"), None)
    if period and period.get("name") in rows.columns:
        period_type = period.get("ogs:period_type")
        rows["period"] = [
            None if pd.isna(start) else period_label(_day(start), period_type) for start in rows[period["name"]]
        ]
    return rows


def _day(value: Any) -> date:
    """A stored date as a date, whether pandas reads it as a date or a timestamp."""
    import pandas as pd

    return value if type(value) is date else pd.Timestamp(value).date()


def read_features(file: bytes) -> gpd.GeoDataFrame:
    """A GeoParquet file's features, with their geometries and the reference system it declares."""
    _require("pandas", "pyarrow", "geopandas")
    import geopandas as gpd

    # GeoPandas reads a file-like object, though its stubs name only paths.
    return gpd.read_parquet(io.BytesIO(file))  # pyright: ignore[reportArgumentType]
