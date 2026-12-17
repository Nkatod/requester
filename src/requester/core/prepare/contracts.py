"""Interfaces between ``core.prepare`` and the parts that plug into it.

* :class:`BodyBuilder` - turns the saved :class:`~requester.core.models.Body` into a
  :class:`~requester.core.models.BodyPayload` (implemented by T-014b);
* :class:`AuthApplier` - applies the effective auth to the prepared request (the registry of
  T-015 implements it; :class:`NullAuthApplier` is the stand-in until then);
* :data:`CookieProvider` - the ``Cookie`` header value for a URL (``core.cookies``).
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable

from ..models import Auth, Body, BodyPayload, PreparedRequest
from ..models.app_settings import AppSettings
from ..variables import VariableContext

__all__ = [
    "AuthApplier",
    "AuthApplyContext",
    "BodyBuildContext",
    "BodyBuilder",
    "BuiltBody",
    "CookieProvider",
    "NullAuthApplier",
    "PrepareWarning",
    "TextResolve",
]

type TextResolve = Callable[[str], str]
"""``text -> text`` with every resolvable ``{{variable}}`` replaced."""

type CookieProvider = Callable[[str], str | None]
"""``url -> value of the Cookie header`` (``None`` or ``""`` when there are no cookies)."""


@dataclass(slots=True, frozen=True)
class PrepareWarning:
    """A problem that did not stop the preparation (shown in the console).

    ``kind``: ``variable`` (cycle / depth / expansion limit while resolving), ``url`` (an unused
    or empty path variable), ``auth`` (reported by the auth applier) or ``body`` (reported by the
    body builder). The text never contains
    variable values.
    """

    kind: Literal["variable", "url", "auth", "body"]
    message: str


# ---------------------------------------------------------------------------------- body


@dataclass(slots=True, frozen=True)
class BodyBuildContext:
    """What a :class:`BodyBuilder` needs besides the body itself.

    * ``resolve`` - the shared resolver, a plain ``text -> text`` callable: use it for **every**
      string that comes from the model - raw text, keys and values of urlencoded/form-data rows,
      field content types, file paths (``DATA_MODEL.md`` section 4.2); unresolved names and
      secrets are collected behind the scenes (tests may pass ``str.upper`` or ``lambda t: t``);
    * ``working_directory`` - base for relative file paths (``None``: relative to the current
      directory of the process);
    * ``allow_outside_working_dir`` - the setting "allow reading files outside the working
      directory";
    * ``trim_keys_values`` - the setting "trim keys and values in the request body".
    """

    resolve: TextResolve
    working_directory: Path | None = None
    allow_outside_working_dir: bool = True
    trim_keys_values: bool = False


@dataclass(slots=True, frozen=True)
class BuiltBody:
    """The result of building a body.

    * ``payload`` - goes into ``PreparedRequest.body``; the transport wraps it in
      ``core.http.PreparedBody(payload)`` and calls ``open()`` for every attempt, so file parts
      are referenced by path (``file_path``) and never read here. The transport opens those paths
      from the process's current directory, so they must be **absolute** or already resolved
      against ``BodyBuildContext.working_directory``;
    * ``content_type`` - the value of the automatic ``Content-Type`` header for this body
      (``application/json`` for raw JSON, ``application/x-www-form-urlencoded``,
      ``multipart/form-data; boundary=...``...); ``None`` - no such header. A user-defined
      ``Content-Type`` wins over it, and the user may disable it (``disabled_auto_headers``);
    * ``size`` - exact size of the body in bytes (including multipart framing; ``core.http.body``
      has ``multipart_part_head`` / ``multipart_chunks`` for that) if the builder knows it; ``None``
      lets ``prepare`` compute it for ``none``/``bytes``/``file`` payloads
      and omit ``Content-Length`` for the others (the transport adds it itself);
    * ``warnings`` - texts for the console (no values).

    The repr hides the payload, which may contain secrets.
    """

    payload: BodyPayload = field(repr=False)
    content_type: str | None = None
    size: int | None = None
    warnings: tuple[str, ...] = ()


@runtime_checkable
class BodyBuilder(Protocol):
    """Builds the body of a request (implemented by T-014b in ``core/prepare/body*.py``).

    Contract:

    * called only when ``body.mode != "none"`` (``prepare`` handles "none" itself);
    * synchronous and quick: it may ``stat`` files (existence, size, permissions) but must not
      read their contents - the transport streams them from ``BodyPayload.file_path`` /
      ``MultipartPart.file_path``;
    * resolves variables only through ``ctx.resolve``;
    * a problem the user can fix (missing file, unreadable file, path outside the working
      directory while that is forbidden) raises
      :class:`~requester.core.errors.ValidationError` with a ``user_message`` that names the
      file or field but never a variable value or the body content;
    * does not log or put values into messages.
    """

    def build(self, body: Body, ctx: BodyBuildContext) -> BuiltBody:
        """Build the payload for ``body`` (mode other than ``none``)."""
        ...


# ---------------------------------------------------------------------------------- auth


class AuthApplyContext:
    """What an :class:`AuthApplier` gets besides the request and the auth config.

    ``source`` is the label of the level the auth comes from (``Collection 'Petstore'``).
    :meth:`warn` adds a console warning, :meth:`add_secret` registers a value (a token obtained
    from a server, a derived key) that must be masked in the displayed request, in addition to
    the secret fields of the config, which ``prepare`` registers itself.
    """

    def __init__(
        self, variables: VariableContext, settings: AppSettings, source: str | None = None
    ) -> None:
        self.variables = variables
        self.settings = settings
        self.source = source
        self.warnings: list[PrepareWarning] = []
        self.secrets: list[str] = []

    def __repr__(self) -> str:
        return f"AuthApplyContext(source={self.source!r}, warnings={len(self.warnings)})"

    def warn(self, message: str) -> None:
        """Add a console warning (``message`` must not contain secret values)."""
        self.warnings.append(PrepareWarning("auth", message))

    def add_secret(self, value: str) -> None:
        """Mask ``value`` wherever it appears in the displayed request."""
        if value:
            self.secrets.append(value)


@runtime_checkable
class AuthApplier(Protocol):
    """Applies the effective auth to the prepared request (the auth registry of T-015).

    Contract:

    * ``prepare`` calls it for every effective type except ``noauth`` (``inherit`` has been
      resolved by then); ``unsupported`` is passed on, so that the applier can warn;
    * ``auth`` is a copy whose ``configs`` holds **only** the fields of ``auth.type``, with all
      variables resolved (``auth.raw_postman`` untouched);
    * ``prepared`` holds the final URL (resolved and encoded), the user's headers and the body;
      the applier changes it in place - appends headers to ``prepared.headers`` (and does not
      duplicate a header the user set by hand, case-insensitively) or a parameter to
      ``prepared.url``. Automatic headers are added later and yield to any header present now;
    * it may await (OAuth 2.0 can fetch a token) and raises
      :class:`~requester.core.errors.AuthError` with a ``user_message`` on failure.
    """

    async def apply(self, prepared: PreparedRequest, auth: Auth, ctx: AuthApplyContext) -> None:
        """Apply ``auth`` to ``prepared``."""
        ...


class NullAuthApplier:
    """Stand-in until the registry of T-015 exists: applies nothing and says so."""

    async def apply(self, prepared: PreparedRequest, auth: Auth, ctx: AuthApplyContext) -> None:
        """Do nothing but warn that ``auth.type`` was not applied."""
        ctx.warn(f"Authorization type '{auth.type}' is not available yet; nothing was applied")
