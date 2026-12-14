"""Copernicus Data Space Ecosystem (CDSE) S3 credentials."""

from typing import Any

from rasterio.session import Session

from open_geo_service.plugins.rasters.providers import require_env

_MISSING_KEY_HINT = (
    "Set the CDSE_S3_ACCESS_KEY and CDSE_S3_SECRET_KEY environment variables to a key pair from the "
    "CDSE S3 key manager, which expires on the date chosen when it was created."
)


def s3_access_key() -> str:
    """The CDSE S3 access key."""
    return require_env("CDSE_S3_ACCESS_KEY", hint=_MISSING_KEY_HINT, anchor="cdse")


def s3_secret_key() -> str:
    """The CDSE S3 secret key."""
    return require_env("CDSE_S3_SECRET_KEY", hint=_MISSING_KEY_HINT, anchor="cdse")


class _KeySession(Session):
    """Hands GDAL static S3 keys.

    rasterio refuses AWS keys as plain ``Env`` options, and its ``AWSSession`` needs boto3, which
    OGS does not install.
    """

    def __init__(self, credentials: dict[str, str]) -> None:
        self.credentials = credentials

    # The base methods are unannotated and return NotImplemented, which pyright takes as their type.
    @classmethod
    def hascreds(cls, config: dict[str, Any]) -> bool:  # pyright: ignore[reportIncompatibleMethodOverride]
        return "AWS_ACCESS_KEY_ID" in config

    def get_credential_options(self) -> dict[str, str]:  # pyright: ignore[reportIncompatibleMethodOverride]
        return dict(self.credentials)


def rasterio_session() -> Session:
    """A session for ``rasterio.Env(session=...)`` that reads the CDSE ``eodata`` bucket."""
    return _KeySession({"AWS_ACCESS_KEY_ID": s3_access_key(), "AWS_SECRET_ACCESS_KEY": s3_secret_key()})
