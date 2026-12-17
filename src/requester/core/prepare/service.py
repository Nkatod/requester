"""``prepare``: a saved request plus a context -> the exact request to send.

Order of work (docs/ARCHITECTURE.md section 4, steps 3-6):

1. the effective auth is found (request -> folders -> collection);
2. the URL is built: enabled query, path variables, variables resolved, encoding;
3. the user's headers are resolved; the body is built through the :class:`BodyBuilder`;
4. the auth is applied through the :class:`AuthApplier`;
5. automatic headers are added (unless the user set or disabled them) and the ``Cookie`` header
   from the jar;
6. the displayed (masked) version is made.

Nothing here touches the network or reads file contents.
"""

import logging
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..errors import ValidationError
from ..models import Auth, AuthConfig, AutoHeader, Body, BodyPayload, PreparedRequest, Request
from ..models.app_settings import AppSettings
from ..urlkit import encode_variants
from ..variables import MASK, VariableContext
from .body import StandardBodyBuilder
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
from .display import DisplayRequest, build_display
from .headers import (
    BODY_METHODS_WITH_LENGTH,
    build_auto_headers,
    header_names,
    host_header_value,
    resolve_user_headers,
)
from .inheritance import AuthChain, effective_auth
from .resolving import TextResolver, is_secret_auth_key
from .url_builder import build_final_url, check_no_control_chars

__all__ = ["NoBodyBuilder", "PrepareResult", "prepare"]

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PrepareResult:
    """Outcome of :func:`prepare`.

    ``request`` is what the transport sends (it holds real secrets); ``display`` is the same
    request with every secret masked - the only version for the console, the history and logs;
    ``warnings`` are the problems that did not stop the preparation. Unresolved variable names
    are in ``request.unresolved_variables``. The repr shows the masked version only.
    """

    request: PreparedRequest = field(repr=False)
    display: DisplayRequest
    warnings: list[PrepareWarning] = field(default_factory=list)

    def __repr__(self) -> str:
        return (
            f"PrepareResult(display={self.display!r}, "
            f"unresolved={self.request.unresolved_variables!r}, warnings={len(self.warnings)})"
        )


class NoBodyBuilder:
    """Stand-in until T-014b: refuses every body mode (``prepare`` never asks about ``none``)."""

    def build(self, body: Body, ctx: BodyBuildContext) -> BuiltBody:
        """Always raises :class:`ValidationError`."""
        raise ValidationError(
            "no body builder",
            user_message="Sending a request body is not available yet.",
        )


def _resolve_auth(auth: Auth, resolve: TextResolver) -> Auth:
    """Copy of ``auth`` with only the fields of its type, variables resolved.

    Resolved values of secret fields (passwords, tokens, API key values) are registered with the
    resolver, so that they are masked in the displayed request.
    """
    resolved: AuthConfig = {}
    for key, value in auth.configs.get(auth.type, {}).items():
        if isinstance(value, str):
            text = resolve(value)
            resolved[key] = text
            if is_secret_auth_key(key):
                resolve.add_secret(text)
        else:
            resolved[key] = value
    return Auth(type=auth.type, configs={auth.type: resolved}, raw_postman=auth.raw_postman)


def _known_size(payload: BodyPayload) -> int | None:
    match payload.kind:
        case "none":
            return 0
        case "bytes":
            return len(payload.data)
        case "file":
            try:
                return Path(payload.file_path or "").stat().st_size
            except OSError:
                return None
        case "multipart":
            return None


def _mask_derived_host(display: DisplayRequest, autos: list[AutoHeader]) -> DisplayRequest:
    """Show the automatic ``Host`` as derived from the masked URL.

    A secret typed into the URL may contain ``/``, ``?`` or ``#``; the URL then falls apart and
    the real ``Host`` holds a piece of the secret that no masking by whole value can find.
    """
    real = next((a.value for a in autos if a.enabled and a.name == "Host"), None)
    if real is None:
        return display
    shown = host_header_value(display.url) or MASK
    headers = [(n, shown if n == "Host" and v == real else v) for n, v in display.headers]
    return replace(display, headers=headers)


def _with_url_forms(secrets: list[str]) -> list[str]:
    """``secrets`` plus the forms in which each may appear in an encoded URL."""
    result: dict[str, None] = {}
    for secret in secrets:
        result.setdefault(secret, None)
        for form in encode_variants(secret):
            result.setdefault(form, None)
    return list(result)


async def prepare(
    request: Request,
    chain: AuthChain,
    ctx: VariableContext,
    settings: AppSettings,
    *,
    body_builder: BodyBuilder | None = None,
    auth_applier: AuthApplier | None = None,
    cookie_provider: CookieProvider | None = None,
) -> PrepareResult:
    """Prepare ``request`` for sending.

    ``chain`` is the list of ancestors, collection first (see
    :func:`~requester.core.prepare.auth_chain`); ``ctx`` the variable scopes of this run;
    ``settings`` the application settings (``send_no_cache_header``, working directory...).
    ``cookie_provider`` returns the ``Cookie`` header value for the final URL; it is not asked
    when the request disables the cookie jar.

    A user header with the same name as an automatic one (any letter case) replaces it; names in
    ``request.disabled_auto_headers`` are listed in ``auto_headers`` as ``enabled=False`` and not
    sent. ``Host`` and ``Content-Length`` are mandatory for HTTP: the transport adds them if they
    are not in the list. Raises :class:`ValidationError` (empty URL, header with a line break,
    unusable body) and whatever the applier raises (:class:`~requester.core.errors.AuthError`).
    """
    resolver = TextResolver(ctx)
    warnings: list[PrepareWarning] = []

    auth, auth_label = effective_auth(request, chain)
    url = build_final_url(
        request.url,
        resolver,
        encode_mode="auto" if request.settings.encode_url else "none",
        warn=lambda message: warnings.append(PrepareWarning("url", message)),
    )
    headers = resolve_user_headers(request.headers, resolver)

    built: BuiltBody
    if request.body.mode == "none":
        built = BuiltBody(BodyPayload())
    else:
        working_directory = settings.general.working_directory
        built = (body_builder or StandardBodyBuilder()).build(
            request.body,
            BodyBuildContext(
                resolve=resolver,
                working_directory=Path(working_directory) if working_directory else None,
                allow_outside_working_dir=settings.general.allow_reading_outside_working_dir,
                trim_keys_values=settings.general.trim_keys_values,
            ),
        )
        warnings.extend(PrepareWarning("body", message) for message in built.warnings)

    prepared = PreparedRequest(
        method=request.method,
        url=url,
        headers=headers,
        body=built.payload,
        auth_source=auth_label if request.auth.type == "inherit" else None,
    )

    extra_secrets: list[str] = []
    if auth.type != "noauth":
        auth_ctx = AuthApplyContext(ctx, settings, auth_label)
        await (auth_applier or NullAuthApplier()).apply(
            prepared, _resolve_auth(auth, resolver), auth_ctx
        )
        warnings.extend(auth_ctx.warnings)
        extra_secrets = auth_ctx.secrets

    size = built.size if built.size is not None else _known_size(built.payload)
    wants_length = (
        built.payload.kind != "none" or request.method.upper() in BODY_METHODS_WITH_LENGTH
    )
    cookie: str | None = None
    if cookie_provider is not None and not request.settings.disable_cookie_jar:
        cookie = cookie_provider(prepared.url)
        check_no_control_chars(cookie or "", "cookie value")

    autos = build_auto_headers(
        settings=settings,
        disabled=request.disabled_auto_headers,
        user_names=header_names(prepared.headers),
        url=prepared.url,
        content_type=built.content_type,
        content_length=size if wants_length else None,
        cookie=cookie,
    )
    prepared.auto_headers = autos
    prepared.headers = [*prepared.headers, *((a.name, a.value) for a in autos if a.enabled)]
    prepared.unresolved_variables = resolver.unresolved

    warnings.extend(PrepareWarning("variable", w.message) for w in resolver.warnings)
    for name in resolver.unresolved:
        logger.debug("unresolved variable: %s", name)

    secrets = _with_url_forms([*resolver.secret_values(), *extra_secrets])
    display = build_display(prepared, secrets, body_size=size)
    display = _mask_derived_host(display, autos)
    return PrepareResult(request=prepared, display=display, warnings=warnings)
