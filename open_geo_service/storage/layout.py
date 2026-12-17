"""Where each file in the data folder lives.

Every dataset has a folder of its own, `catalog/<kind>/<id>/`, holding its data and thumbnail;
GeoService's own state (records, the writer lease, jobs, staging files, markers) sits beside
`catalog/` at the data folder root. Every path to a dataset file is built here, as a key relative
to the catalog root, and :func:`local` joins a key to the data folder. Files are written and
read through `open_geo_service.storage`, whose keys are relative to the data folder. The layout
is described in `docs/reference/data-folder-layout.md`.
"""

from __future__ import annotations

from collections.abc import Iterator
from enum import StrEnum
from pathlib import Path

from open_geo_service import config as api_config

CATALOG = "catalog"
"""The catalog root, a folder of the data folder."""
STAGING = "tmp"
"""The folder files are written in before they are moved into place (`staging_dir`)."""
PROFILES = "profiles"
"""The folder of the profiles' files in `catalog/` (`profile_file`)."""
RASTER_STORE = "data.icechunk"
"""The name of a raster's Icechunk repository in its dataset folder, which names the dataset."""


class Kind(StrEnum):
    """The kinds of dataset, each a sub-catalog of its own under the catalog root."""

    RASTER = "rasters"
    VECTOR = "vectors"
    TABLE = "tables"


def kind_of(stored_as: str) -> Kind:
    """The kind of a dataset, from its `ArtifactFormat` or its `DatasetItemType`."""
    if stored_as in ("geoparquet", "feature"):
        return Kind.VECTOR
    if stored_as in ("parquet", "table"):
        return Kind.TABLE
    return Kind.RASTER


def local(key: str) -> Path:
    """The file or folder at *key*, a path relative to the catalog root, in the data folder."""
    return catalog_root() / key


def catalog_root() -> Path:
    """The folder holding every dataset, which is published as a catalog."""
    return api_config.get_data_root() / CATALOG


def kind_root(kind: Kind) -> Path:
    """The folder holding every dataset of *kind*."""
    return local(kind.value)


def dataset_key(kind: Kind, dataset_id: str) -> str:
    """The key of the folder holding *dataset_id*'s files."""
    return f"{kind.value}/{dataset_id}"


def dataset_dir(kind: Kind, dataset_id: str) -> Path:
    """The folder holding *dataset_id*'s files."""
    return local(dataset_key(kind, dataset_id))


def raster_store(dataset_id: str) -> Path:
    """The Icechunk store of the raster dataset *dataset_id*, whether or not it exists yet."""
    return dataset_dir(Kind.RASTER, dataset_id) / RASTER_STORE


def raster_stores() -> Iterator[Path]:
    """Every raster dataset's Icechunk store in the data folder."""
    from open_geo_service import storage

    stores = (raster_store(folder.name) for folder in storage.folders(kind_root(Kind.RASTER)))
    yield from (store for store in stores if storage.repository_exists(store))


def thumbnail(kind: Kind, dataset_id: str) -> Path:
    """The thumbnail of *dataset_id*, whether or not it exists yet."""
    return dataset_dir(kind, dataset_id) / "thumbnail.png"


def find_thumbnail(stored_as: str, dataset_id: str) -> Path | None:
    """The thumbnail of *dataset_id*, or None when it has none.

    *stored_as* is the dataset's `ArtifactFormat` or `DatasetItemType`, as for :func:`kind_of`.
    """
    from open_geo_service import storage

    path = thumbnail(kind_of(stored_as), dataset_id)
    return path if storage.exists(path) else None


def profiles_dir() -> Path:
    """The folder holding a folder of files for each profile (`profile_file`)."""
    return local(PROFILES)


def profile_folder(profile_id: str, digest: str) -> Path:
    """The folder of the files built from one definition of a profile, named by its *digest* (hex).

    A changed definition writes to a folder of its own, so a reader or a bucket grant naming
    the current digest's folder never meets a file built from an earlier one.
    """
    return local(f"{PROFILES}/{profile_id}/{digest[:12]}")


def profile_file(profile_id: str, collection_id: str, digest: str) -> Path:
    """The Parquet file holding a profile's values for every feature of *collection_id*, as *digest* defines them.

    In `catalog/`, so it is stored where the catalog is, on disk or in a bucket. A profile is a
    view rebuilt from table datasets, not a dataset: the profiles build it, and the catalog
    writer describes it as an asset of the profile's collection without writing it.
    """
    return profile_folder(profile_id, digest) / f"{collection_id}.parquet"


def staging_dir() -> Path:
    """A folder for files being written, which are then moved into place with `storage.write_file`.

    Outside the catalog, so a reader of the catalog never meets a partial file.
    """
    folder = api_config.get_data_root() / STAGING
    folder.mkdir(parents=True, exist_ok=True)
    return folder
