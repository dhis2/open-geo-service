"""Response schemas for the feature collection API."""

from datetime import datetime

from pydantic import BaseModel, Field

from open_geo_service.ingestions.schemas import ArtifactCoverage, ArtifactVersion


class FeatureCollectionRecord(BaseModel):
    """One registered feature collection, as `POST /features/{id}/refresh` answers it.

    What was stored: count, geometry types, CRS, coverage and version. What the collection *is*
    (description, licence, providers) is in its STAC collection once published, else in its
    template (`GET /data-sources/{id}`).
    """

    id: str = Field(description="Stable identifier of the collection, and the name it is loaded by.")
    name: str = Field(description="Display name of the collection.")
    id_property: str = Field(
        description=(
            "Property each feature is identified by. The value that becomes the location column "
            "of a DHIS2 or CHAP export, which is why it can never be absent."
        )
    )
    feature_count: int = Field(description="Number of features stored in the collection.")
    geometry_types: list[str] = Field(
        default_factory=list,
        description=(
            "Geometry types the stored file declares, for example ['Polygon']. Empty when the "
            "file declares none, which is 'not stated' rather than 'no geometry'."
        ),
    )
    primary_geometry: str = Field(description="Name of the geometry column in the stored file.")
    crs: str = Field(description="Coordinate reference system the geometry is stored in.")
    version: ArtifactVersion | None = Field(
        default=None,
        description="Release identity of the stored collection, when its source publishes one.",
    )
    extent: ArtifactCoverage = Field(description="Spatial extent of the stored collection.")
    last_updated: datetime = Field(description="When this collection was last written.")


class FeatureNames(BaseModel):
    """Each feature's display name by its id, as `GET /features/{collection_id}/names` returns them."""

    names: dict[str, str] = Field(
        description="Display name by feature id; a feature with no name is left out.",
        examples=[{"O6uvpzGd5pu": "Bo"}],
    )
