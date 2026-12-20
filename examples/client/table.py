"""A table over the feature collection it reports on."""

from open_geo_service import GeoService

service = GeoService("https://geoservice.example.org")

# --8<-- [start:example]
rainfall = service.rows("district_rainfall")
districts = service.features("districts")

# One period's value for each district, joined to its geometry, ready to plot.
january = rainfall[rainfall["period"] == "2026-01"]
mapped = districts.merge(january, left_on="id", right_on="feature_id")
mapped.plot(column="value", legend=True)
# --8<-- [end:example]
