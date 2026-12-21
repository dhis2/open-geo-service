"""A restricted dataset, read with the reader's token."""

import os

from open_geo_service import GeoService

instance = os.environ["GEOSERVICE_BASE_URL"]
token = os.environ["GEOSERVICE_TOKEN"]
renewed = token

# --8<-- [start:example]
service = GeoService(instance, headers={"Authorization": f"Bearer {token}"})
rows = service.rows("district_rainfall")

# When the reader's token is renewed:
service.set_headers({"Authorization": f"Bearer {renewed}"})
# --8<-- [end:example]

print(rows)
