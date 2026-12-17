"""Postman collection fragments -> Requester models (docs/DATA_MODEL.md section 8).

Pure conversion functions used by ``collection.py``. Each function takes parsed JSON and an
``ImportContext`` and returns models plus a *leftover*: the part of the source object that
has no counterpart in the model. Leftovers are stored in ``extras`` of the owning
collection / folder / request and **mirror the Postman layout** (``extras["request"]["body"]``
holds the unmapped keys of ``request.body``), so nothing is lost and an exporter can merge
them back at the same place.

Nothing here reads files or the network. Values (header values, tokens, bodies ...) end up
only in models; warnings carry fixed texts and item names.
"""

import json
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Final, Literal, cast

from pydantic import JsonValue

from ...models import (
    Auth,
    AuthConfig,
    AuthConfigValue,
    AuthType,
    Body,
    BodyMode,
    Example,
    ExampleRequest,
    ExampleResponse,
    FormField,
    Header,
    KeyValue,
    PathVariable,
    QueryParam,
    RawLanguage,
    RequestSettings,
    Script,
    Url,
)
from ...urlkit import apply_query_change, apply_raw_change
from ..report import ImportCode, ImportReport
from .variables import description_text

__all__ = [
    "PYTHON_MARKER",
    "ImportContext",
    "Obj",
    "RequestParts",
    "convert_auth",
    "convert_body",
    "convert_events",
    "convert_examples",
    "convert_headers",
    "convert_request_parts",
    "convert_settings",
    "convert_url",
    "rest",
]

type Obj = dict[str, JsonValue]

PYTHON_MARKER: Final = "// [requester-python]"
"""First line of a Python script exported as JavaScript comments (docs/BACKLOG.md T-060)."""

_MAX_LOCATION = 240
_RAW_LANGUAGES: Final[frozenset[str]] = frozenset({"text", "json", "xml", "html", "javascript"})


# ----------------------------------------------------------------------------- context


@dataclass(slots=True)
class ImportContext:
    """State shared by the conversion of one collection: report, ids and the item path."""

    report: ImportReport
    id_factory: Callable[[], str]
    seen_ids: set[str] = field(default_factory=set)
    names: list[str] = field(default_factory=list)

    def where(self, suffix: str = "") -> str:
        """Location of the current item (``Folder / Request``) plus an optional part."""
        path = " / ".join(self.names)
        text = f"{path}: {suffix}" if path and suffix else (path or suffix)
        return text if len(text) <= _MAX_LOCATION else text[: _MAX_LOCATION - 1] + "…"

    def warn(self, code: str, message: str, suffix: str = "") -> None:
        """Add a warning located at the current item."""
        self.report.warn(code, message, self.where(suffix))

    def claim_id(self, raw: JsonValue, what: str) -> tuple[str, JsonValue]:
        """Choose the id of an item or example.

        Returns ``(id, original)``. A valid, not yet used UUID is kept (``original`` is
        ``None``). A missing id gets a new one silently. An invalid or repeated id gets a new
        one with a warning, and ``original`` is the source value to keep in ``extras["id"]``.
        """
        if raw is None:
            return self._fresh(), None
        if isinstance(raw, str):
            try:
                value = str(uuid.UUID(raw))
            except ValueError:
                self.warn(ImportCode.INVALID_ID, f"The {what} id is not a valid UUID; replaced")
                return self._fresh(), raw
            if value not in self.seen_ids:
                self.seen_ids.add(value)
                return value, None
            self.warn(ImportCode.INVALID_ID, f"The {what} id is used twice; replaced")
            return self._fresh(), raw
        self.warn(ImportCode.INVALID_ID, f"The {what} id is not a string; replaced")
        return self._fresh(), raw

    def _fresh(self) -> str:
        value = self.id_factory()
        self.seen_ids.add(value)
        return value


# ----------------------------------------------------------------------------- helpers


def rest(source: Obj, consumed: frozenset[str] | set[str]) -> Obj:
    """The keys of ``source`` that are not in ``consumed`` (the part to keep in ``extras``)."""
    return {k: v for k, v in source.items() if k not in consumed}


def _text(value: JsonValue) -> str:
    """Scalar -> text (``null`` is empty; numbers and booleans in JSON notation)."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _rows(raw: JsonValue, ctx: ImportContext, what: str) -> Iterator[Obj]:
    """Dict rows of a Postman list; other entries are skipped with a warning."""
    if raw is None:
        return
    if not isinstance(raw, list):
        ctx.warn(ImportCode.INVALID_ENTRY, f"The {what} list is not an array; skipped")
        return
    for index, row in enumerate(raw):
        if isinstance(row, dict):
            yield row
        else:
            ctx.warn(ImportCode.INVALID_ENTRY, f"A {what} entry is not an object", f"[{index}]")


def _enabled(row: Obj) -> bool:
    return row.get("disabled") is not True and row.get("enabled") is not False


# ----------------------------------------------------------------------------- headers


def convert_headers(raw: JsonValue, ctx: ImportContext) -> list[Header]:
    """Headers: an array of ``{key, value, disabled, description}`` or (v2.0) strings /
    one ``"Key: Value\\nKey2: Value2"`` string."""
    if isinstance(raw, str):
        return [h for line in raw.splitlines() if (h := _header_line(line)) is not None]
    headers: list[Header] = []
    if raw is None:
        return headers
    if not isinstance(raw, list):
        ctx.warn(ImportCode.INVALID_ENTRY, "The header list is not an array; skipped")
        return headers
    for index, row in enumerate(raw):
        if isinstance(row, str):
            if (header := _header_line(row)) is not None:
                headers.append(header)
        elif isinstance(row, dict):
            key = row.get("key")
            if not isinstance(key, str):
                ctx.warn(
                    ImportCode.INVALID_ENTRY, "A header without a name was skipped", f"[{index}]"
                )
                continue
            headers.append(
                Header(
                    key=key,
                    value=_text(row.get("value")),
                    description=description_text(row.get("description")),
                    enabled=_enabled(row),
                )
            )
        else:
            ctx.warn(ImportCode.INVALID_ENTRY, "A header entry is not an object", f"[{index}]")
    return headers


def _header_line(line: str) -> Header | None:
    if not line.strip():
        return None
    key, _, value = line.partition(":")
    return Header(key=key.strip(), value=value.strip())


# ----------------------------------------------------------------------------- url

_URL_PARTS: Final = frozenset(
    {"raw", "protocol", "host", "port", "path", "query", "variable", "hash"}
)


def convert_url(raw: JsonValue, ctx: ImportContext) -> tuple[Url, Obj]:
    """Convert ``request.url`` (a string or an object).

    ``query`` (including disabled parameters) is the source of truth when present; ``raw``
    is rebuilt from it by ``urlkit`` (Postman's own ``raw`` may contain disabled parameters).
    Without ``raw`` it is assembled from ``protocol``, ``host``, ``port``, ``path``, ``hash``.
    Returns the URL and the unknown keys of the URL object.
    """
    if raw is None:
        return Url(raw=""), {}
    if isinstance(raw, str):
        return apply_raw_change(Url(raw=raw), raw), {}
    if not isinstance(raw, dict):
        ctx.warn(ImportCode.INVALID_ENTRY, "The request URL is neither a string nor an object")
        return Url(raw=""), {}

    text = raw.get("raw")
    base = text if isinstance(text, str) else _assemble_raw(raw)
    path_variables = _path_variables(raw.get("variable"), ctx)
    params = _query_params(raw.get("query"), ctx)
    url = Url(raw=base, path_variables=path_variables)
    url = apply_query_change(url, params) if params else apply_raw_change(url, base)
    return url, rest(raw, _URL_PARTS)


def _assemble_raw(url: Obj) -> str:
    protocol = url.get("protocol")
    host = url.get("host")
    port = url.get("port")
    path = url.get("path")
    fragment = url.get("hash")

    host_text = ".".join(_text(p) for p in host) if isinstance(host, list) else _text(host)
    segments: list[str] = []
    if isinstance(path, list):
        for part in path:
            value = part.get("value") if isinstance(part, dict) else part
            segments.append(_text(value))
    elif isinstance(path, str):
        segments.append(path.lstrip("/"))
    result = f"{protocol}://" if isinstance(protocol, str) and protocol else ""
    result += host_text
    if port not in (None, ""):
        result += f":{_text(port)}"
    if segments:
        result += "/" + "/".join(segments)
    if isinstance(fragment, str) and fragment:
        result += f"#{fragment}"
    return result


def _query_params(raw: JsonValue, ctx: ImportContext) -> list[QueryParam]:
    if isinstance(raw, str):  # some old exports keep the query as one string
        return [QueryParam(key=k, value=v) for k, v in _split_query_string(raw)]
    params: list[QueryParam] = []
    for row in _rows(raw, ctx, "query parameter"):
        key = row.get("key")
        value = row.get("value")
        key_text = key if isinstance(key, str) else ""
        if not key_text and value in (None, ""):
            continue  # an empty placeholder row
        # Postman writes ``?a`` as value=null and ``?a=`` as ""/equals=true.
        text = None if value is None and row.get("equals") is not True else _text(value)
        params.append(
            QueryParam(
                key=key_text,
                value=text,
                description=description_text(row.get("description")),
                enabled=_enabled(row),
            )
        )
    return params


def _split_query_string(query: str) -> list[tuple[str, str | None]]:
    items: list[tuple[str, str | None]] = []
    for piece in query.lstrip("?").split("&"):
        if not piece:
            continue
        key, eq, value = piece.partition("=")
        items.append((key, value if eq else None))
    return items


def _path_variables(raw: JsonValue, ctx: ImportContext) -> list[PathVariable]:
    variables: list[PathVariable] = []
    for row in _rows(raw, ctx, "path variable"):
        key = row.get("key", row.get("id"))
        if not isinstance(key, str) or not key:
            continue
        variables.append(
            PathVariable(
                key=key,
                value=_text(row.get("value")),
                description=description_text(row.get("description")),
            )
        )
    return variables


# ----------------------------------------------------------------------------- body

_BODY_CONSUMED: Final = frozenset({"mode", "raw", "urlencoded", "formdata", "file", "disabled"})


def convert_body(raw: JsonValue, ctx: ImportContext) -> tuple[Body, Obj]:
    """Convert ``request.body``. Data of all modes is kept (Body holds them side by side).

    * ``disabled: true`` -> ``mode="none"`` (the data stays);
    * ``graphql`` -> raw JSON ``{"query", "variables"}`` + ``GRAPHQL_BODY`` warning; the original
      ``graphql`` object stays in the leftover;
    * the leftover also carries the original ``mode`` / ``disabled`` when the model cannot say it.
    """
    if raw is None:
        return Body(), {}
    if not isinstance(raw, dict):
        ctx.warn(ImportCode.INVALID_ENTRY, "The request body is not an object; skipped")
        return Body(), {}

    leftover: Obj = {}
    mode_raw = raw.get("mode")
    raw_text = "" if raw.get("raw") is None else _text(raw.get("raw"))
    language = _raw_language(raw, leftover, ctx, has_text=bool(raw_text))
    binary_src: str | None = None
    file_obj = raw.get("file")
    if isinstance(file_obj, dict):
        src = file_obj.get("src")
        if isinstance(src, str) and src:
            binary_src = src
        elif mode_raw == "file":
            ctx.warn(ImportCode.MISSING_FILE, "The request body file has no path")
        if extra := rest(file_obj, {"src"}):
            leftover["file"] = extra
    elif file_obj is not None:
        leftover["file"] = file_obj

    mode = _body_mode(mode_raw)
    if "graphql" in raw:
        leftover["graphql"] = raw["graphql"]
    if mode_raw == "graphql":
        raw_text, language, mode = _graphql_to_raw(raw.get("graphql"), ctx), "json", "raw"
        leftover["mode"] = "graphql"
        ctx.warn(ImportCode.GRAPHQL_BODY, "A GraphQL body was converted to a raw JSON body")
    elif mode is None:
        if mode_raw is not None:
            ctx.warn(ImportCode.VALUE_CONVERTED, "An unknown body mode was replaced with 'none'")
            leftover["mode"] = mode_raw
        mode = "none"
    if raw.get("disabled") is True:
        leftover["disabled"] = True
        if isinstance(mode_raw, str):
            leftover.setdefault("mode", mode_raw)
        mode = "none"
    leftover.update(rest(raw, _BODY_CONSUMED | {"graphql", "options"}))
    body = Body(
        mode=mode,
        raw=raw_text,
        raw_language=language,
        urlencoded=_urlencoded(raw.get("urlencoded"), ctx),
        formdata=_formdata(raw.get("formdata"), ctx, report_missing=mode_raw == "formdata"),
        binary_src=binary_src,
    )
    return body, leftover


def _body_mode(mode: JsonValue) -> BodyMode | None:
    match mode:
        case "raw" | "urlencoded" | "formdata":
            return mode
        case "file" | "binary":
            return "binary"
        case "none" | "":
            return "none"
        case _:
            return None


def _raw_language(raw: Obj, leftover: Obj, ctx: ImportContext, *, has_text: bool) -> RawLanguage:
    options = raw.get("options")
    language: JsonValue = None
    if isinstance(options, dict):
        raw_options = options.get("raw")
        if isinstance(raw_options, dict):
            language = raw_options.get("language")
        extra = {k: v for k, v in options.items() if k != "raw"}
        if isinstance(raw_options, dict):
            extra_raw = rest(raw_options, {"language"})
            if extra_raw:
                extra["raw"] = extra_raw
        elif raw_options is not None:
            extra["raw"] = raw_options
        if extra:
            leftover["options"] = extra
    elif options is not None:
        leftover["options"] = options
    if language is None:
        # A raw body without a language is plain text in Postman; the model default is json.
        return "text" if has_text else "json"
    if isinstance(language, str) and language in _RAW_LANGUAGES:
        return cast(RawLanguage, language)
    ctx.warn(ImportCode.VALUE_CONVERTED, "An unknown raw body language was replaced with 'text'")
    options_left = leftover.setdefault("options", {})
    if isinstance(options_left, dict):
        options_left["raw"] = {"language": language}
    return "text"


def _urlencoded(raw: JsonValue, ctx: ImportContext) -> list[KeyValue]:
    rows: list[KeyValue] = []
    for row in _rows(raw, ctx, "urlencoded field"):
        key = row.get("key")
        if not isinstance(key, str):
            ctx.warn(ImportCode.INVALID_ENTRY, "A form field without a name was skipped")
            continue
        rows.append(
            KeyValue(
                key=key,
                value=_text(row.get("value")),
                description=description_text(row.get("description")),
                enabled=_enabled(row),
            )
        )
    return rows


def _formdata(raw: JsonValue, ctx: ImportContext, *, report_missing: bool) -> list[FormField]:
    fields: list[FormField] = []
    for row in _rows(raw, ctx, "form-data field"):
        key = row.get("key")
        if not isinstance(key, str):
            ctx.warn(ImportCode.INVALID_ENTRY, "A form-data field without a name was skipped")
            continue
        src = row.get("src")
        kind = row.get("type")
        is_file = kind == "file" or (kind is None and src not in (None, [], ""))
        content_type = row.get("contentType")
        field_ = FormField(
            key=key,
            type="file" if is_file else "text",
            value="" if is_file else _text(row.get("value")),
            src=_sources(src) if is_file else [],
            content_type=content_type if isinstance(content_type, str) and content_type else None,
            description=description_text(row.get("description")),
            enabled=_enabled(row),
        )
        if is_file and not field_.src and report_missing:
            ctx.warn(
                ImportCode.MISSING_FILE,
                "A form-data file field has no file; choose the file again",
                f"field {key!r}",
            )
        fields.append(field_)
    return fields


def _sources(src: JsonValue) -> list[str]:
    if isinstance(src, str):
        return [src] if src else []
    if isinstance(src, list):
        return [s for s in src if isinstance(s, str) and s]
    return []


def _graphql_to_raw(graphql: JsonValue, ctx: ImportContext) -> str:
    query: JsonValue = ""
    variables: JsonValue = None
    if isinstance(graphql, dict):
        query = graphql.get("query", "")
        variables = graphql.get("variables")
    document: dict[str, JsonValue] = {"query": query if isinstance(query, str) else _text(query)}
    if isinstance(variables, str):
        if variables.strip():
            try:
                document["variables"] = json.loads(variables)
            except ValueError:
                ctx.warn(
                    ImportCode.VALUE_CONVERTED,
                    "GraphQL variables are not valid JSON and were kept as text",
                )
                document["variables"] = variables
    elif variables is not None:
        document["variables"] = variables
    return json.dumps(document, ensure_ascii=False, indent=2)


# ----------------------------------------------------------------------------- auth

_CONFIG_TYPES: Final = frozenset({"basic", "bearer", "apikey", "digest", "oauth2"})
# ``oauth1``, ``awsv4``, ``ntlm`` and ``jwt`` exist in the model but are implemented only in
# T-085: until then they are imported as ``unsupported`` with the whole object kept.
# (Absent from ``_KNOWN_TYPES`` on purpose: when T-085 implements them, add them there and
# give them a key map.)
_KNOWN_TYPES: Final = _CONFIG_TYPES | {"noauth", "inherit"}

_DIGEST_KEYS: Final = {
    "nonceCount": "nonce_count",
    "clientNonce": "client_nonce",
    "disableRetryRequest": "disable_retry",
}
_OAUTH2_KEYS: Final = {
    "tokenName": "token_name",
    "authUrl": "auth_url",
    "accessTokenUrl": "access_token_url",
    "refreshTokenUrl": "refresh_token_url",
    "redirect_uri": "callback_url",
    "useBrowser": "use_browser",
    "clientId": "client_id",
    "clientSecret": "client_secret",
    "challengeAlgorithm": "code_challenge_method",
    "codeVerifier": "code_verifier",
    "headerPrefix": "header_prefix",
    "addTokenTo": "add_token_to",
    "authRequestParams": "extra_auth_params",
    "tokenRequestParams": "extra_token_params",
}
_OAUTH2_GRANTS: Final = {
    "authorization_code_with_pkce": "authorization_code_pkce",
    "password_credentials": "password",
}
_KEY_MAPS: Final[dict[str, dict[str, str]]] = {"digest": _DIGEST_KEYS, "oauth2": _OAUTH2_KEYS}


def convert_auth(raw: JsonValue, ctx: ImportContext, *, default: AuthType) -> tuple[Auth, Obj]:
    """Convert a Postman ``auth`` object.

    A missing object gives ``Auth(type=default)`` (``inherit`` for folders and requests,
    ``noauth`` for the collection). Configurations of supported types are all kept; an
    unknown or not yet supported type becomes ``unsupported`` with the whole object in
    ``raw_postman`` and an ``UNSUPPORTED_AUTH`` warning. Returns the auth and the leftover
    (configurations of other, unsupported types next to a supported one).
    """
    if raw is None:
        return Auth(type=default), {}
    if not isinstance(raw, dict):
        ctx.warn(ImportCode.INVALID_ENTRY, "The auth setting is not an object; skipped")
        return Auth(type=default), {}

    kind = raw.get("type")
    if kind is not None and not (isinstance(kind, str) and kind in _KNOWN_TYPES):
        name = f" {kind!r}" if isinstance(kind, str) and _is_plain_name(kind) else ""
        ctx.warn(
            ImportCode.UNSUPPORTED_AUTH,
            f"The auth type{name} is not supported; its settings are kept unchanged",
        )
        return Auth(type="unsupported", raw_postman=dict(raw)), {}

    configs: dict[str, AuthConfig] = {}
    for name in _CONFIG_TYPES:
        if name in raw:
            configs[name] = _auth_config(name, raw[name])
    leftover = rest(raw, _CONFIG_TYPES | {"type"})
    auth_type = cast(AuthType, kind) if kind is not None else default
    return Auth(type=auth_type, configs=configs), leftover


def _is_plain_name(text: str) -> bool:
    return 0 < len(text) <= 32 and all(c.isalnum() or c in "_-" for c in text)


def _auth_config(kind: str, params: JsonValue) -> AuthConfig:
    names = _KEY_MAPS.get(kind, {})
    config: AuthConfig = {}
    for key, value in _auth_pairs(params):
        target = names.get(key, key)
        config[target] = _auth_value(kind, target, value)
    return config


def _auth_pairs(params: JsonValue) -> Iterator[tuple[str, JsonValue]]:
    if isinstance(params, list):
        for entry in params:
            if isinstance(entry, dict) and isinstance(entry.get("key"), str):
                yield str(entry["key"]), entry.get("value")
    elif isinstance(params, dict):  # tolerated: {"username": "...", ...}
        yield from params.items()


def _auth_value(kind: str, key: str, value: JsonValue) -> AuthConfigValue:
    if kind == "oauth2":
        if key == "grant_type" and isinstance(value, str):
            return _OAUTH2_GRANTS.get(value, value)
        if key == "add_token_to" and value == "queryParams":
            return "url"
    if isinstance(value, bool | int | str):
        return value
    return _text(value)  # null -> "", floats / lists / objects -> JSON text


# ----------------------------------------------------------------------------- events


def convert_events(
    raw: JsonValue, ctx: ImportContext
) -> tuple[list[Script], list[JsonValue] | None]:
    """Convert ``event[]``.

    JavaScript is never run: scripts are stored disabled with ``SCRIPT_DISABLED`` warnings.
    A script that starts with ``// [requester-python]`` is restored as Python (commented
    lines uncommented) but is also **disabled** and warned about - a file from outside must
    not start executing code by itself. Returns the scripts and, when any event carries
    data beyond ``listen`` + ``script.exec`` (``disabled``, ``script.src`` ...), the original
    events with ``script.exec`` removed (the leftover for ``extras["event"]``).
    """
    scripts: list[Script] = []
    if raw is None:
        return scripts, None
    if not isinstance(raw, list):
        ctx.warn(ImportCode.INVALID_ENTRY, "The event list is not an array; skipped")
        return scripts, None
    meta: list[JsonValue] = []
    has_meta = False
    for index, event in enumerate(raw):
        listen = event.get("listen") if isinstance(event, dict) else None
        script = event.get("script") if isinstance(event, dict) else None
        if not isinstance(event, dict) or listen not in ("prerequest", "test"):
            ctx.warn(
                ImportCode.INVALID_ENTRY,
                "An event of an unknown kind was kept in extras",
                f"event[{index}]",
            )
            meta.append(event)
            has_meta = True
            continue
        converted = _script(listen, script, ctx, f"event[{index}]")
        scripts.append(converted)
        stripped = _strip_exec(event)
        meta.append(stripped)
        has_meta = has_meta or _has_extra_data(stripped)
    return scripts, meta if has_meta else None


def _script(listen: str, script: JsonValue, ctx: ImportContext, where: str) -> Script:
    event: Literal["prerequest", "postresponse"] = (
        "prerequest" if listen == "prerequest" else "postresponse"
    )
    lines: list[str] = []
    if isinstance(script, dict):
        exec_ = script.get("exec")
        if isinstance(exec_, list):
            lines = [_text(line) for line in exec_]
        elif isinstance(exec_, str):
            lines = exec_.split("\n")
        if "src" in script and script.get("src") not in (None, ""):
            ctx.warn(
                ImportCode.SCRIPT_DISABLED,
                "A script is loaded from a URL; only a reference was kept",
                where,
            )
    elif isinstance(script, str):
        lines = script.split("\n")
    if lines and lines[0].strip() == PYTHON_MARKER:
        code = "\n".join(_uncomment(line) for line in lines[1:])
        ctx.warn(
            ImportCode.SCRIPT_DISABLED,
            "A Python script was restored but disabled; review it and enable it",
            f"{where} ({listen})",
        )
        return Script(event=event, language="python", code=code, enabled=False)
    ctx.warn(
        ImportCode.SCRIPT_DISABLED,
        "A JavaScript script was imported disabled (scripts must be rewritten in Python)",
        f"{where} ({listen})",
    )
    return Script(event=event, language="javascript", code="\n".join(lines), enabled=False)


def _uncomment(line: str) -> str:
    if line.startswith("// "):
        return line[3:]
    return line[2:] if line.startswith("//") else line


def _strip_exec(event: Obj) -> Obj:
    script = event.get("script")
    if isinstance(script, dict):
        return {**event, "script": rest(script, {"exec"})}
    return dict(event)


def _has_extra_data(event: Obj) -> bool:
    """True when an event holds more than ``listen`` and a plain JavaScript ``script.exec``."""
    script = event.get("script")
    if not isinstance(script, dict) or rest(event, {"listen", "script"}):
        return True
    return bool(rest(script, {"type"})) or script.get("type") not in (None, "text/javascript")


# ----------------------------------------------------------------------------- settings

_SETTINGS_BOOL: Final = {
    "followRedirects": "follow_redirects",
    "followOriginalHttpMethod": "follow_original_method",
    "followAuthorizationHeader": "follow_authorization_header",
    "strictSSL": "verify_ssl",
    "disableCookies": "disable_cookie_jar",
    "removeRefererHeaderOnRedirect": "remove_referer_on_redirect",
}


def convert_settings(raw: JsonValue, ctx: ImportContext) -> tuple[RequestSettings, Obj]:
    """``protocolProfileBehavior`` -> ``RequestSettings``; unknown keys and values of the
    wrong type are returned as the leftover."""
    if raw is None:
        return RequestSettings(), {}
    if not isinstance(raw, dict):
        ctx.warn(ImportCode.INVALID_ENTRY, "protocolProfileBehavior is not an object; kept")
        return RequestSettings(), {"_invalid": raw}
    values: dict[str, bool | int] = {}
    leftover: Obj = {}
    for key, value in raw.items():
        if key in _SETTINGS_BOOL and isinstance(value, bool):
            values[_SETTINGS_BOOL[key]] = value
        elif key == "disableUrlEncoding" and isinstance(value, bool):
            values["encode_url"] = not value
        elif (
            key == "maxRedirects"
            and isinstance(value, int)
            and not isinstance(value, bool)
            and value >= 0
        ):
            values["max_redirects"] = value
        else:
            leftover[key] = value
    return RequestSettings.model_validate(values), leftover


# ----------------------------------------------------------------------------- request


@dataclass(slots=True)
class RequestParts:
    """The converted ``request`` object of an item (or an example's ``originalRequest``)."""

    method: str = "GET"
    url: Url = field(default_factory=lambda: Url(raw=""))
    headers: list[Header] = field(default_factory=list)
    body: Body = field(default_factory=Body)
    auth: Auth = field(default_factory=lambda: Auth(type="inherit"))
    description: str = ""
    leftover: Obj = field(default_factory=dict)


_REQUEST_CONSUMED: Final = frozenset({"method", "url", "header", "body", "auth", "description"})


def convert_request_parts(raw: JsonValue, ctx: ImportContext) -> RequestParts:
    """Convert a ``request`` value: a URL string (GET) or a request object."""
    if isinstance(raw, str):
        url, _ = convert_url(raw, ctx)
        return RequestParts(url=url)
    if not isinstance(raw, dict):
        ctx.warn(ImportCode.INVALID_ENTRY, "The request is neither a string nor an object")
        return RequestParts()
    parts = RequestParts()
    method = raw.get("method")
    if isinstance(method, str) and method.strip():
        parts.method = method
    elif method is not None:
        ctx.warn(ImportCode.INVALID_ENTRY, "The request method is not valid; GET is used")
    parts.url, url_left = convert_url(raw.get("url"), ctx)
    parts.headers = convert_headers(raw.get("header"), ctx)
    parts.body, body_left = convert_body(raw.get("body"), ctx)
    parts.auth, auth_left = convert_auth(raw.get("auth"), ctx, default="inherit")
    parts.description = description_text(raw.get("description"))
    leftover = rest(raw, _REQUEST_CONSUMED)
    for name, left in (("url", url_left), ("body", body_left), ("auth", auth_left)):
        if left:
            leftover[name] = left
    parts.leftover = leftover
    return parts


# ----------------------------------------------------------------------------- examples

_RESPONSE_CONSUMED: Final = frozenset(
    {
        "id",
        "name",
        "originalRequest",
        "status",
        "code",
        "header",
        "body",
        "_postman_previewlanguage",
    }
)


def convert_examples(
    raw: JsonValue, parent: RequestParts, ctx: ImportContext
) -> tuple[list[Example], list[JsonValue] | None]:
    """Convert ``item.response[]`` into examples.

    ``originalRequest`` becomes the example request (the parent request is used when it is
    missing). Returns the examples and, if any response carried unmapped data (cookies,
    ``responseTime`` ...), a list parallel to ``response[]`` with those leftovers.
    """
    examples: list[Example] = []
    if raw is None:
        return examples, None
    if not isinstance(raw, list):
        ctx.warn(ImportCode.INVALID_ENTRY, "The response list is not an array; skipped")
        return examples, None
    leftovers: list[JsonValue] = []
    has_left = False
    for index, entry in enumerate(raw):
        where = f"response[{index}]"
        if not isinstance(entry, dict):
            ctx.warn(ImportCode.INVALID_ENTRY, "A saved response is not an object", where)
            leftovers.append(entry)
            has_left = True
            continue
        example_id, original_id = ctx.claim_id(entry.get("id"), "example")
        left = rest(entry, _RESPONSE_CONSUMED)
        if original_id is not None:
            left["id"] = original_id
        original = entry.get("originalRequest")
        if original is None:
            request = ExampleRequest(
                method=parent.method,
                url=parent.url.model_copy(deep=True),
                headers=[h.model_copy() for h in parent.headers],
                body=parent.body.model_copy(deep=True),
            )
        else:
            parts = convert_request_parts(original, ctx)
            request = ExampleRequest(
                method=parts.method, url=parts.url, headers=parts.headers, body=parts.body
            )
            if parts.leftover:
                left["originalRequest"] = parts.leftover
        name = entry.get("name")
        examples.append(
            Example(
                id=example_id,
                name=name if isinstance(name, str) and name else "Example",
                request=request,
                response=_response(entry, ctx, where),
            )
        )
        leftovers.append(left)
        has_left = has_left or bool(left)
    return examples, leftovers if has_left else None


def _response(entry: Obj, ctx: ImportContext, where: str) -> ExampleResponse:
    code = entry.get("code")
    reason = entry.get("status")
    status = 0
    if isinstance(code, int) and not isinstance(code, bool) and code >= 0:
        status = code
    elif isinstance(reason, str) and reason.strip().isdigit():
        status, reason = int(reason), ""
    else:
        ctx.warn(ImportCode.INVALID_ENTRY, "A saved response has no valid status code", where)
    language = entry.get("_postman_previewlanguage")
    return ExampleResponse(
        status=status,
        reason=reason if isinstance(reason, str) else "",
        headers=convert_headers(entry.get("header"), ctx),
        body=_text(entry.get("body")),
        body_language=cast(RawLanguage, language)
        if isinstance(language, str) and language in _RAW_LANGUAGES
        else "text",
    )
