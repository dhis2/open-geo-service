"""Temporary credentials that let a reader read one dataset's folder straight from the bucket (CLIM-2167).

GeoService decides who may read a dataset when the reader asks for a credential; the bucket
enforces it on every read. A credential reads the dataset's folder, `catalog/{kind}/{id}/`, and
nothing else, for `LIFETIME`. The S3 issuer (`s3_credentials.py`) is the only one so far;
`storage.read_credential_issuer` returns it where `storage.read_role` is set, and elsewhere
readers of a restricted dataset read it through GeoService.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

LIFETIME = timedelta(minutes=30)
"""How long a credential reads: revoking a reader takes effect when theirs expires.

Longer than the 15 minutes before expiry at which the AWS SDKs renew one, or they fetch one per request.
"""


class S3ReadCredentials(BaseModel):
    """Credentials that read one dataset's folder in an S3 bucket until they expire.

    The key fields have the names of the AWS SDKs' container credentials response, so an SDK or
    GDAL fetches and renews them from the route itself (docs/instance_guide.md).
    """

    type: Literal["s3"] = "s3"
    bucket: str
    prefix: str = Field(description="The key of the dataset's folder in the bucket, ending in '/'.")
    region: str | None = None
    endpoint: str | None = Field(
        None, description="The S3 endpoint of a bucket outside AWS, as readers reach it; none on AWS."
    )
    url: str = Field(description="The folder's address over HTTP, for a client that signs its own requests.")
    AccessKeyId: str
    SecretAccessKey: str
    Token: str
    Expiration: datetime


class CredentialsNotIssued(RuntimeError):
    """The provider refused or could not be reached; the reader can still read through GeoService."""
