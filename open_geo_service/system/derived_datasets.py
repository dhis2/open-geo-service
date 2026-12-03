"""The datasets derived from a dataset, for its page (CLIM-2124).

Found through the provenance a derived dataset records: the inputs its producing job read. Any
kind is listed, such as a table a pipeline computed from a raster, a normal or anomaly computed
from it, or a table computed over a feature collection.
"""

from __future__ import annotations

from open_geo_service.ingestions.schemas import ArtifactFormat

_KINDS = {ArtifactFormat.GEOPARQUET: "Feature collection", ArtifactFormat.PARQUET: "Table"}
"""What a derived dataset is, by its stored format; any other is a raster."""


def derived_datasets(dataset_id: str) -> list[dict[str, str]]:
    """The published datasets whose provenance names *dataset_id* as an input, of any kind.

    Only those the viewer may read: the published listing leaves out the others.
    """
    from open_geo_service.ingestions.services import recorded_inputs, stac_eligible_artifacts_by_dataset

    return [
        {"id": derived_id, "name": record.dataset_name or derived_id, "kind": _KINDS.get(record.format, "Raster")}
        for derived_id, record in sorted(stac_eligible_artifacts_by_dataset().items())
        if derived_id != dataset_id and any(source["collection_id"] == dataset_id for source in recorded_inputs(record))
    ]
