"""Execution data (docs/DATA_MODEL.md section 2.9).

These models describe one run of a request: what was prepared, what came back and what the
scripts did. They are not written to the workspace (only the history keeps a trimmed
snapshot), but they follow the same conventions as persisted models: pydantic v2,
``extra="forbid"``, mutable, JSON round-trip (``bytes`` are encoded as base64).

Exception: :attr:`ExecutionResult.error` holds a :class:`~requester.core.errors.TransportError`
and is excluded from serialization and from the JSON Schema.
"""

from typing import Literal

from pydantic import AwareDatetime, ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema

from ..errors import TransportError
from .base import RequesterModel

__all__ = [
    "AutoHeader",
    "BodyPayload",
    "CookieData",
    "ExecutionResult",
    "MultipartPart",
    "NetworkInfo",
    "PreparedRequest",
    "RedirectHop",
    "ResponseData",
    "SameSite",
    "ScopeChanges",
    "ScriptErrorInfo",
    "ScriptLog",
    "ScriptLogLevel",
    "SentRequest",
    "TestResult",
    "TestStatus",
    "Timings",
    "VariableChanges",
]

type Headers = list[tuple[str, str]]
type BodyPayloadKind = Literal["none", "bytes", "file", "multipart"]
type SameSite = Literal["Lax", "Strict", "None"]
type TestStatus = Literal["passed", "failed", "skipped"]
type ScriptLogLevel = Literal["log", "info", "warn", "error"]


class _BytesModel(RequesterModel):
    """Base of models with ``bytes`` fields: base64 in JSON, so any byte string round-trips."""

    model_config = ConfigDict(ser_json_bytes="base64", val_json_bytes="base64")


# --------------------------------------------------------------------------- request side


class AutoHeader(RequesterModel):
    """An automatically added header (``Host``, ``User-Agent``...) that the user may disable."""

    name: str
    value: str
    enabled: bool = True


class MultipartPart(_BytesModel):
    """A ``multipart/form-data`` part: inline ``data`` or a file streamed from ``file_path``."""

    name: str
    filename: str | None = None
    content_type: str | None = None
    data: bytes = b""
    file_path: str | None = None


class BodyPayload(_BytesModel):
    """The body to put on the wire, with all variables resolved.

    * ``none``: no body;
    * ``bytes``: ``data`` (raw, urlencoded);
    * ``file``: stream ``file_path`` (binary mode);
    * ``multipart``: ``parts`` joined with ``boundary`` (the ``Content-Type`` header carries it).
    """

    kind: BodyPayloadKind = "none"
    data: bytes = b""
    file_path: str | None = None
    boundary: str | None = None
    parts: list[MultipartPart] = Field(default_factory=list)


class PreparedRequest(RequesterModel):
    """The exact request to send, produced by ``core.prepare``."""

    method: str = "GET"
    url: str
    headers: Headers = Field(default_factory=list)
    body: BodyPayload = Field(default_factory=BodyPayload)
    auto_headers: list[AutoHeader] = Field(default_factory=list)
    unresolved_variables: list[str] = Field(default_factory=list)
    auth_source: str | None = None  # "Collection 'Petstore'" - a hint for the UI


class SentRequest(_BytesModel):
    """What really went over the wire (including what the HTTP library added)."""

    method: str
    url: str
    headers: Headers = Field(default_factory=list)
    body_preview: bytes = b""  # the first bytes of the body
    body_size: int = Field(default=0, ge=0)  # full size of the body in bytes


# -------------------------------------------------------------------------- response side


class Timings(RequesterModel):
    """Phase durations in milliseconds; ``None`` means unknown."""

    prepare: float | None = None
    dns: float | None = None
    tcp: float | None = None
    tls: float | None = None
    request_sent: float | None = None
    waiting: float | None = None  # time to first byte
    download: float | None = None
    process: float | None = None
    total: float | None = None


class NetworkInfo(RequesterModel):
    """Connection details of a response."""

    http_version: str | None = None
    local_address: str | None = None
    remote_address: str | None = None
    tls_version: str | None = None
    cipher: str | None = None
    cert_subject_cn: str | None = None
    cert_issuer_cn: str | None = None
    cert_valid_from: AwareDatetime | None = None
    cert_valid_to: AwareDatetime | None = None
    cert_san: list[str] = Field(default_factory=list)


class RedirectHop(RequesterModel):
    """One redirect response on the way to the final one."""

    url: str
    status: int = Field(ge=0)
    headers: Headers = Field(default_factory=list)


class CookieData(RequesterModel):
    """A cookie from a ``Set-Cookie`` header (same fields as ``.local/cookies.json``, section 5)."""

    name: str
    value: str
    domain: str = ""
    host_only: bool = True
    path: str = "/"
    expires: AwareDatetime | None = None
    secure: bool = False
    http_only: bool = False
    same_site: SameSite | None = None
    created_at: AwareDatetime | None = None


class ResponseData(_BytesModel):
    """A complete response. Headers keep order, case and duplicates.

    A large response (or "Send and Download") is not kept in memory: ``body`` is ``None`` and
    ``body_file`` points to a temporary file.
    """

    status: int = Field(ge=0)
    reason: str = ""
    http_version: str = ""
    headers: Headers = Field(default_factory=list)
    body: bytes | None = None
    body_file: str | None = None
    body_size: int = Field(default=0, ge=0)  # size after decompression
    body_size_compressed: int | None = Field(default=None, ge=0)
    headers_size: int = Field(default=0, ge=0)
    content_type: str | None = None
    charset: str | None = None
    timings: Timings = Field(default_factory=Timings)
    network: NetworkInfo = Field(default_factory=NetworkInfo)
    redirects: list[RedirectHop] = Field(default_factory=list)
    request_sent: SentRequest
    cookies: list[CookieData] = Field(default_factory=list)


# --------------------------------------------------------------------------- script results


class TestResult(RequesterModel):
    """Outcome of one ``pm.test``."""

    __test__ = False  # not a pytest test class

    name: str
    status: TestStatus
    message: str | None = None
    source: str = ""


class ScriptLog(RequesterModel):
    """A console line written by a script."""

    level: ScriptLogLevel = "log"
    text: str
    source: str = ""
    line: int | None = None


class ScriptErrorInfo(RequesterModel):
    """An error raised by a user script (the ``errors`` entries of the ScriptHost protocol)."""

    source: str = ""
    type: str = ""
    message: str = ""
    line: int | None = None
    traceback: str = ""


class ScopeChanges(RequesterModel):
    """Changes a script made to one variable scope."""

    set: dict[str, str] = Field(default_factory=dict)
    unset: list[str] = Field(default_factory=list)


class VariableChanges(RequesterModel):
    """Changes made by scripts, per scope (SCRIPTING.md section 10)."""

    globals_: ScopeChanges = Field(default_factory=ScopeChanges, alias="globals")
    collection: ScopeChanges = Field(default_factory=ScopeChanges)
    environment: ScopeChanges = Field(default_factory=ScopeChanges)
    local: ScopeChanges = Field(default_factory=ScopeChanges)


class ExecutionResult(RequesterModel):
    """Everything one run of a request produced.

    ``error`` (a network-level failure, no ``response``) is a live exception object: it is
    excluded from JSON and from the JSON Schema; the history stores its ``kind`` and message.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    response: ResponseData | None = None
    error: SkipJsonSchema[TransportError | None] = Field(default=None, exclude=True)
    tests: list[TestResult] = Field(default_factory=list)
    logs: list[ScriptLog] = Field(default_factory=list)
    script_errors: list[ScriptErrorInfo] = Field(default_factory=list)
    variable_changes: VariableChanges = Field(default_factory=VariableChanges)
    skipped: bool = False
