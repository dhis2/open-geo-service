"""Temporary credentials that let a reader read one dataset's folder straight from the bucket (CLIM-2167).

GeoService decides who may read a dataset when the reader asks for a credential; the bucket
enforces it on every read. A credential reads the dataset's folder, `catalog/{kind}/{id}/`, and
nothing else, for `LIFETIME`. The S3 issuer (`s3_credentials.py`) is the only one so far;
`storage.read_credential_issuer` returns it where `storage.read_role` is set, and elsewhere
readers of a restricted dataset read it through GeoService.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from pydantic import BaseModel

LIFETIME = timedelta(minutes=30)
"""How long a credential reads: revoking a reader takes effect when theirs expires.

Longer than the 15 minutes before expiry at which the AWS SDKs renew one, or they fetch one per request.
"""


class S3ReadCredentials(BaseModel):
    """Credentials that read one dataset's folder in an S3 bucket until they expire.

    The AWS SDKs' container credentials response, so an SDK or GDAL fetches and renews them from
    the route itself (docs/operate/s3-bucket.md). Where the bucket and the files are is in the
    dataset's collection (`storage:schemes`, each asset's `alternate.s3`).
    """

    AccessKeyId: str
    SecretAccessKey: str
    Token: str
    Expiration: datetime


class CredentialsNotIssued(RuntimeError):
    """The provider refused or could not be reached; the reader can still read through GeoService."""
