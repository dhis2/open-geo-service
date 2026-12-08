"""A dataset's access policy, as stored and as `PUT /datasets/{dataset_id}/access` takes it.

Apart from the rules in `access.py`, so the stores of the policies can read it without importing them.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# A principal id as `GET /me` gives it: a named token or a person at an OIDC issuer.
_PRINCIPAL_ID = re.compile(r"^(token:[A-Za-z0-9][A-Za-z0-9_-]*|oidc:[^#\s]+#[^\s]+)$")


class DatasetAccess(BaseModel):
    """A dataset's access policy, as `PUT /datasets/{dataset_id}/access` takes and returns it."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["unrestricted", "restricted"] = Field(
        description=(
            "`unrestricted` follows the instance's read policy; `restricted` admits only operators and `readers`."
        )
    )
    readers: list[str] = Field(
        default_factory=list,
        description="Principal ids, as `GET /me` names them, who may read a restricted dataset. Empty: operators only.",
    )

    @field_validator("readers")
    @classmethod
    def _principal_ids(cls, readers: list[str]) -> list[str]:
        for reader in readers:
            if not _PRINCIPAL_ID.match(reader):
                raise ValueError(f"'{reader}' is not a principal id such as token:<id> or oidc:<issuer>#<subject>")
        return sorted(set(readers))


UNRESTRICTED = DatasetAccess(mode="unrestricted")
