"""Read credentials on S3: STS `AssumeRole` with a session policy naming one dataset's folder (CLIM-2167).

The writer assumes `storage.read_role` and narrows the session to reading the folder: the
credential can do no more than both the role and the session policy allow. AWS STS, MinIO and
RustFS take the same call, at the bucket's endpoint outside AWS. Listing is allowed under the
folder too, so a missing key answers 404 rather than 403.
"""

from __future__ import annotations

import functools
import json
import re
from datetime import UTC
from typing import TYPE_CHECKING, Any

import boto3
import botocore.exceptions

from open_geo_service.storage.read_credentials import LIFETIME, CredentialsNotIssued, S3ReadCredentials

if TYPE_CHECKING:
    from mypy_boto3_sts import STSClient

    from open_geo_service.storage.s3 import S3Settings


class StsIssuer:
    """Issues credentials for a folder of the bucket *settings* name, by assuming their `read_role`."""

    scheme = "s3"

    def __init__(self, settings: S3Settings) -> None:
        if settings.read_role is None:
            raise ValueError("an STS issuer needs storage.read_role")
        self.settings = settings
        self.role = settings.read_role

    def href(self, key: str) -> str:
        return f"s3://{self.settings.bucket}/{self.settings.under_prefix(key)}"

    def storage_scheme(self) -> dict[str, Any]:
        settings = self.settings
        if settings.reader_endpoint is None:
            scheme = {"type": "aws-s3", "platform": "https://{bucket}.s3.{region}.amazonaws.com"}
        else:
            # No {bucket} in the address: clients address the bucket by path, as `reader_bucket_url` does.
            scheme = {"type": "custom-s3", "platform": settings.reader_endpoint}
        scheme["bucket"] = settings.bucket
        return scheme if settings.region is None else {**scheme, "region": settings.region}

    def issue(self, folder: str, reader: str) -> S3ReadCredentials:
        settings = self.settings
        prefix = settings.under_prefix(folder.rstrip("/") + "/")
        try:
            response = _sts(settings).assume_role(
                RoleArn=self.role,
                RoleSessionName=session_name(reader),
                Policy=json.dumps(session_policy(settings.bucket, prefix)),
                DurationSeconds=int(LIFETIME.total_seconds()),
            )
        except (botocore.exceptions.BotoCoreError, botocore.exceptions.ClientError) as exc:
            raise CredentialsNotIssued(f"Could not assume {self.role} for {prefix}: {exc}") from exc
        issued = response["Credentials"]
        return S3ReadCredentials(
            bucket=settings.bucket,
            prefix=prefix,
            region=settings.region,
            endpoint=settings.reader_endpoint,
            url=f"{settings.reader_bucket_url}/{prefix}",
            AccessKeyId=issued["AccessKeyId"],
            SecretAccessKey=issued["SecretAccessKey"],
            Token=issued["SessionToken"],
            Expiration=issued["Expiration"].astimezone(UTC),  # GDAL reads the time without its offset
        )


def session_policy(bucket: str, prefix: str) -> dict[str, Any]:
    """Read the objects under *prefix*, and list them, and nothing else."""
    return {
        "Version": "2012-10-17",
        "Statement": [
            {"Effect": "Allow", "Action": "s3:GetObject", "Resource": f"arn:aws:s3:::{bucket}/{prefix}*"},
            {
                "Effect": "Allow",
                "Action": "s3:ListBucket",
                "Resource": f"arn:aws:s3:::{bucket}",
                "Condition": {"StringLike": {"s3:prefix": f"{prefix}*"}},
            },
        ],
    }


def session_name(reader: str) -> str:
    """*reader* as an STS session name, which the bucket's access logs and CloudTrail show."""
    return re.sub(r"[^\w+=,.@-]", "-", f"geoservice-{reader}")[:64]


@functools.cache
def _sts(settings: S3Settings) -> STSClient:
    """An STS client with the writer's credentials, at the bucket's endpoint outside AWS."""
    return boto3.client(
        "sts",
        endpoint_url=settings.endpoint,
        region_name=settings.region,
        aws_access_key_id=settings.access_key_id,
        aws_secret_access_key=settings.secret_access_key,
        config=settings.boto_config(),
    )
