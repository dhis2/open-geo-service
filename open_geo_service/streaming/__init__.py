"""Internal streaming ingest engine.

The public ingestion API continues to live under `open_geo_service.ingestions`.
This package contains the internal execution pieces for the new per-period
streaming path introduced for issue #64 / CLIM-715.

This package is also the single import surface for writing a dataset plugin —
`BaseDatasetPlugin` plus the helpers a plugin reaches for (`normalize_period`,
`daily_period_ids`, `monthly_period_ids`, `dekad_period_ids`, `dekad_bounds`, and
`SourceRefusedError` to raise when the source cannot serve a request) — so contributors don't
have to hunt across modules. The period-id helpers are re-exported from
`open_geo_service.shared.time`, their canonical home.
"""

from open_geo_service.shared.time import daily_period_ids, dekad_bounds, dekad_period_ids, monthly_period_ids
from open_geo_service.shared.upstream_errors import SourceRefusedError
from open_geo_service.streaming.base import BaseDatasetPlugin
from open_geo_service.streaming.helpers import bbox_slice, cell_pad, normalize_period
from open_geo_service.streaming.orchestrator import StreamingIngestResult, run_streaming_ingest_sync
from open_geo_service.streaming.protocol import IngestionPlugin, StaticIngestionPlugin

__all__ = [
    "BaseDatasetPlugin",
    "IngestionPlugin",
    "SourceRefusedError",
    "StaticIngestionPlugin",
    "StreamingIngestResult",
    "bbox_slice",
    "cell_pad",
    "daily_period_ids",
    "dekad_bounds",
    "dekad_period_ids",
    "monthly_period_ids",
    "normalize_period",
    "run_streaming_ingest_sync",
]
