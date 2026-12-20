"""Examples on the Python client page, included from here so the type check covers them."""

# --8<-- [start:example]
from open_geo_service import GeoService

service = GeoService("https://geoservice.example.org")

# Every published dataset: [{"id": "districts", "title": "Districts", "href": "…/collection.json", "kind": "vector"}, …]
datasets = service.datasets()

# A feature collection's features as a GeoDataFrame, and a table's rows as a DataFrame.
districts = service.features("districts")
rainfall = service.rows("district_rainfall")
# --8<-- [end:example]

print(datasets, districts, rainfall)
