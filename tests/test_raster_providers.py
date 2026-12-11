"""Each provider's key: the credentials built from it, and what a user is told when it is missing or refused."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, NoReturn
from unittest.mock import Mock

import aiohttp
import pytest
import xarray as xr

from open_geo_service.plugins.rasters.copdem import CopDEMPlugin
from open_geo_service.plugins.rasters.era5_land_cds import ERA5LandCDSDailyFromHourlyPlugin
from open_geo_service.plugins.rasters.providers import cds, cdse, edh
from open_geo_service.shared.upstream_errors import upstream_failure

_KEYS = ("EDH_API_KEY", "CDS_API_KEY", "CDSE_S3_ACCESS_KEY", "CDSE_S3_SECRET_KEY")
_BBOX = [28.0, -3.0, 29.5, -1.5]


@pytest.fixture(autouse=True)
def _keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _KEYS:
        monkeypatch.setenv(name, name.lower())


def _cdse_options() -> dict[str, str]:
    return cdse.rasterio_session().get_credential_options()


@pytest.mark.parametrize(
    ("build", "expected"),
    [
        # base64 of "edh:edh_api_key"
        (edh.auth_headers, {"Authorization": "Basic ZWRoOmVkaF9hcGlfa2V5"}),
        (cds.auth_headers, {"Authorization": "Bearer cds_api_key"}),
        (_cdse_options, {"AWS_ACCESS_KEY_ID": "cdse_s3_access_key", "AWS_SECRET_ACCESS_KEY": "cdse_s3_secret_key"}),
    ],
)
def test_each_provider_builds_its_credentials_from_the_environment(
    build: Callable[[], dict[str, str]], expected: dict[str, str]
) -> None:
    assert build() == expected


@pytest.mark.parametrize(
    ("build", "name", "where", "anchor"),
    [
        # Keys made under Account Settings, API Keys are refused by EDH's data stores.
        (edh.auth_headers, "EDH_API_KEY", "(Quota & API keys)", "edh"),
        (cds.auth_headers, "CDS_API_KEY", "accept the dataset's licence", "cds"),
        (_cdse_options, "CDSE_S3_ACCESS_KEY", "expires", "cdse"),
        (_cdse_options, "CDSE_S3_SECRET_KEY", "expires", "cdse"),
    ],
)
def test_a_missing_key_is_named_with_where_to_get_it(
    monkeypatch: pytest.MonkeyPatch, build: Callable[[], dict[str, str]], name: str, where: str, anchor: str
) -> None:
    monkeypatch.setenv(name, "  ")

    with pytest.raises(PermissionError) as raised:
        build()

    message = str(raised.value)
    assert message.startswith(f"{name} is not set. Set ")
    assert where in message
    assert message.endswith(f"See https://open-geo-service.dhis2.org/credentials/#{anchor}.")


def _fetch_era5_land_daily() -> object:
    plugin = ERA5LandCDSDailyFromHourlyPlugin(
        variable="t2m", temporal_aggregation="mean", unit_transform="kelvin_to_celsius"
    )
    return plugin.fetch_period("2020-01-01", _BBOX)


def _fetch_copdem() -> object:
    return CopDEMPlugin().fetch(bbox=_BBOX)


@pytest.mark.parametrize(
    ("fetch", "status", "expected"),
    [
        # A DestinE Platform key; aiohttp keeps nothing of EDH's answer but the status.
        (_fetch_copdem, 426, "Earth Data Hub refused EDH_API_KEY (HTTP 426): it is a DestinE Platform API key"),
        (_fetch_era5_land_daily, 403, "The CDS refused this dataset (HTTP 403): accept its licence"),
        # A status the provider's refusals do not list: the generic message, with the provider's host.
        (_fetch_copdem, 429, "The data provider data.earthdatahub.destine.eu answered 429 Too Many Requests"),
        (_fetch_era5_land_daily, 503, "The data provider arco.datastores.ecmwf.int answered 503 Service Unavailable"),
    ],
)
def test_a_refused_store_says_what_to_fix(
    monkeypatch: pytest.MonkeyPatch, fetch: Callable[[], object], status: int, expected: str
) -> None:
    def refuse(url: str, **_: Any) -> NoReturn:
        raise aiohttp.ClientResponseError(Mock(real_url=url), (), status=status, message="")

    monkeypatch.setattr(xr, "open_zarr", refuse)
    monkeypatch.setattr(xr, "open_dataset", refuse)

    with pytest.raises(Exception) as raised:
        fetch()

    # What the ingestion's response and job error say.
    assert (upstream_failure(raised.value) or "").startswith(expected)
