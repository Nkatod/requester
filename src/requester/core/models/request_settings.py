"""Per-request settings (docs/DATA_MODEL.md section 2.7)."""

from typing import Literal

from pydantic import Field

from .base import RequesterModel

__all__ = ["HttpVersion", "RequestSettings"]

type HttpVersion = Literal["auto", "http1", "http2"]


class RequestSettings(RequesterModel):
    """Request settings. ``None`` means: take the value from the application settings."""

    http_version: HttpVersion = "auto"
    verify_ssl: bool | None = None
    follow_redirects: bool | None = None
    follow_original_method: bool = False
    follow_authorization_header: bool = False
    remove_referer_on_redirect: bool = False
    encode_url: bool = True
    disable_cookie_jar: bool = False
    max_redirects: int = Field(default=10, ge=0)
    timeout_ms: int | None = Field(default=None, ge=0)  # 0 = no timeout
