"""Authorization (docs/DATA_MODEL.md section 2.4).

Configurations of all types are kept at once; switching the type in the UI does not
lose values.
"""

from typing import Literal

from pydantic import Field, JsonValue

from .base import RequesterModel

__all__ = ["Auth", "AuthConfig", "AuthConfigValue", "AuthType"]

type AuthType = Literal[
    "noauth",
    "inherit",
    "basic",
    "bearer",
    "apikey",
    "digest",
    "oauth2",
    "oauth1",
    "awsv4",
    "ntlm",
    "jwt",
    "unsupported",
]
type AuthConfigValue = str | bool | int
type AuthConfig = dict[str, AuthConfigValue]


class Auth(RequesterModel):
    """Authorization settings of a collection, folder or request.

    ``configs`` maps an auth type name to its fields (see DATA_MODEL.md section 2.4);
    ``raw_postman`` keeps the original Postman object for ``type="unsupported"``.
    """

    type: AuthType
    configs: dict[str, AuthConfig] = Field(default_factory=dict)
    raw_postman: dict[str, JsonValue] | None = None
