"""Preparing a request for sending: auth inheritance, variables, URL, headers (T-014).

``prepare(request, chain, ctx, settings, ...)`` turns a saved request into a
:class:`~requester.core.models.PreparedRequest` plus a masked version for the console and the
history. The body (T-014b) and the auth types (T-015) plug in through :class:`BodyBuilder` and
:class:`AuthApplier`. Pure Python, no Qt, no network.
"""

from .contracts import (
    AuthApplier,
    AuthApplyContext,
    BodyBuildContext,
    BodyBuilder,
    BuiltBody,
    CookieProvider,
    NullAuthApplier,
    PrepareWarning,
)
from .display import DISPLAY_BODY_LIMIT, DisplayRequest, build_display
from .headers import AUTO_HEADER_NAMES, host_header_value
from .inheritance import AuthChain, auth_chain, effective_auth, source_label
from .resolving import TextResolver
from .service import NoBodyBuilder, PrepareResult, prepare

__all__ = [
    "AUTO_HEADER_NAMES",
    "DISPLAY_BODY_LIMIT",
    "AuthApplier",
    "AuthApplyContext",
    "AuthChain",
    "BodyBuildContext",
    "BodyBuilder",
    "BuiltBody",
    "CookieProvider",
    "DisplayRequest",
    "NoBodyBuilder",
    "NullAuthApplier",
    "PrepareResult",
    "PrepareWarning",
    "TextResolver",
    "auth_chain",
    "build_display",
    "effective_auth",
    "host_header_value",
    "prepare",
    "source_label",
]
