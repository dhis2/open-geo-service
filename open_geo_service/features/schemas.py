"""Response schemas for the feature collection API."""

from datetime import datetime

from pydantic import BaseModel, Field

from open_geo_service.ingestions.schemas import ArtifactCoverage, ArtifactVersion, RestrictedDataset


class FeatureCollectionRecord(BaseModel):
    """One registered feature collection, as `GET /features` reports it.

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
    refresh_blocked: str | None = Field(
        default=None,
        description=(
            "Why `POST /features/{id}/refresh` would be refused, such as 'no provider on this instance "
            "fetches it'; None when a refresh would run. Only `GET /features/{id}` answers it: the "
            "listing leaves it None rather than check every collection's provider."
        ),
    )


class FeatureCollectionListResponse(BaseModel):
    """Envelope response for registered feature collections."""

    kind: str = Field(
        default="FeatureCollectionList",
        description="Self-describing envelope type for this collection response.",
        examples=["FeatureCollectionList"],
    )
    items: list[FeatureCollectionRecord] = Field(
        default_factory=list,
        description=(
            "Feature collections registered in this Open Geo Service instance. A GeoParquet "
            "file in the store directory that nothing registered is not one of these: the listing "
            "reads records, never the filesystem."
        ),
    )

    restricted: list[RestrictedDataset] = Field(
        default_factory=list,
        description=(
            "Restricted feature collections the caller may not read, by id and title only; "
            "reading them needs sign-in as one of their readers."
        ),
    )


class FeatureNames(BaseModel):
    """Each feature's display name by its id, as `GET /features/{collection_id}/names` returns them."""

    names: dict[str, str] = Field(
        description="Display name by feature id; a feature with no name is left out.",
        examples=[{"O6uvpzGd5pu": "Bo"}],
    )
