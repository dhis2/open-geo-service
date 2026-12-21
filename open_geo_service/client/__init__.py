"""Client for what an Open Geo Service instance publishes, and for its openEO API.

The base install needs only ``httpx``. It lists a catalog's datasets, reads their STAC
collections, lists processes and workflows, and runs process graphs. Reading data takes an
extra::

    pip install open-geo-service             # the catalog and openEO
    pip install open-geo-service[xarray]     # + rasters as xarray
    pip install open-geo-service[tables]     # + tables and feature collections as (Geo)DataFrames
    pip install open-geo-service[server]     # run your own instance

It reads as the JavaScript library (``open-geo-service`` on npm) does, with the same method
names: a dataset's files are found by their media type and role, any Portolan or STAC catalog
is walked, and the headers given go only to the address's own origin.

Example:
    >>> from open_geo_service import GeoService
    >>> service = GeoService("https://my-instance.example.org")
    >>> service.datasets()  # every published dataset, with its kind
    >>> rain = service.open_dataset("chirps3_precipitation_daily")  # needs [xarray]
    >>> cover = service.rows("cover_by_district")  # needs [tables]
"""

from open_geo_service.client.service import GeoService

__all__ = ["GeoService"]
