"""A raster opened lazily with xarray: a point's time series, and one period's mean over an area."""

from open_geo_service import GeoService

service = GeoService("https://geoservice.example.org")

# --8<-- [start:example]
rain = service.open_dataset("chirps3_precipitation_daily")

# The value at a point on each day: only the chunks holding it are read.
freetown = rain["precip"].sel(x=-13.23, y=8.48, method="nearest")

# The mean over an area in one month.
january = rain["precip"].sel(t="2026-01").sel(x=slice(-13.3, -10.3), y=slice(10.0, 7.0)).mean()
# --8<-- [end:example]

print(freetown.values, float(january))
