"""Masking of secrets before anything is written to the history (docs/ARCHITECTURE.md section 9).

The history is a long-lived store of requests and responses, so every value that reaches it passes
through a :class:`Masker`:

* values of ``Authorization``, ``Proxy-Authorization``, ``Cookie`` and ``Set-Cookie`` headers and
  of the query parameters ``token``, ``access_token``, ``client_secret`` and ``password`` are
  replaced with :data:`~requester.core.events.redaction.MASK` (the rules of ``core.events``);
* every occurrence of a value from the caller-supplied ``secrets`` list (resolved values of secret
  variables, tokens obtained by auth handlers...) is replaced too - in the URL, in the request
  snapshot, in error messages, in response headers and in the response body. Besides the literal
  text the JSON-escaped (with and without \\uXXXX) and the percent-encoded forms are masked.
  Only the UTF-8 form of a value is searched for in binary bodies.

Empty values are ignored; any other value is masked, however short, so a one-character secret
garbles the entry rather than leaking.
"""

import json
import re
from collections.abc import Iterable
from urllib.parse import quote, quote_plus

from ..events.redaction import MASK, is_sensitive_header, is_sensitive_param, redact_url
from ..models import Auth, Body, Request

__all__ = ["Masker"]

# ``{{name}}`` and nothing else: a reference to a variable is not a secret itself.
_TEMPLATE_ONLY = re.compile(r"^\s*\{\{[^{}]*\}\}\s*$")
_URL_IN_TEXT = re.compile(r"https?://\S+")
# Auth config keys that hold secrets besides everything containing "password"/"secret".
_SECRET_AUTH_KEYS = frozenset(
    {"token", "access_token", "refresh_token", "value", "code_verifier", "passphrase", "opaque"}
)


def _is_secret_auth_key(key: str) -> bool:
    lowered = key.lower()
    return lowered in _SECRET_AUTH_KEYS or "password" in lowered or "secret" in lowered


class Masker:
    """Replaces known secret values and sensitive headers/parameters with ``***``."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        variants: set[str] = set()
        for secret in secrets:
            if not secret:
                continue
            variants.add(secret)
            variants.add(json.dumps(secret, ensure_ascii=False)[1:-1])
            variants.add(json.dumps(secret)[1:-1])  # non-ASCII as \uXXXX
            variants.add(quote(secret, safe=""))
            variants.add(quote_plus(secret))
        # Longest first: a secret that contains another one is masked as a whole.
        self._texts: tuple[str, ...] = tuple(sorted(variants, key=lambda v: (-len(v), v)))
        self._blobs: tuple[bytes, ...] = tuple(text.encode("utf-8") for text in self._texts)

    def __repr__(self) -> str:
        return f"Masker(<{len(self._texts)} variants>)"

    # ------------------------------------------------------------------ plain values

    def text(self, value: str) -> str:
        """Mask the secret values inside ``value``."""
        for secret in self._texts:
            if secret in value:
                value = value.replace(secret, MASK)
        return value

    def data(self, value: bytes) -> bytes:
        """Mask the secret values (UTF-8 form) inside the binary ``value``."""
        mask = MASK.encode("ascii")
        for secret in self._blobs:
            if secret in value:
                value = value.replace(secret, mask)
        return value

    def url(self, url: str) -> str:
        """Mask the userinfo password, sensitive query values and secret values of a URL."""
        return self.text(redact_url(url))

    def error_message(self, message: str) -> str:
        """Mask a free-form error text, including URLs mentioned in it."""
        message = _URL_IN_TEXT.sub(lambda match: redact_url(match.group()), message)
        return self.text(message)

    def headers(self, headers: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
        """Mask header values: sensitive headers entirely, the others by secret value."""
        return [
            (name, MASK if is_sensitive_header(name) else self.text(value))
            for name, value in headers
        ]

    # ------------------------------------------------------------------ request snapshot

    def request_json(self, request: Request) -> str:
        """Return the JSON snapshot of ``request`` with all secrets masked.

        The argument is not modified. The result parses back with
        ``Request.model_validate_json``.
        """
        masked = request.model_copy(deep=True)
        self._mask_structure(masked)
        data = json.loads(masked.model_dump_json(exclude_defaults=True))
        return json.dumps(self._mask_json(data), ensure_ascii=False, separators=(",", ":"))

    def _mask_structure(self, request: Request) -> None:
        """Mask by meaning (header names, parameter names, auth fields), in place."""
        request.url.raw = redact_url(request.url.raw)
        for param in request.url.query:
            if param.value is not None and is_sensitive_param(param.key):
                param.value = MASK
        for header in request.headers:
            if is_sensitive_header(header.key):
                header.value = MASK
        self._mask_body(request.body)
        self._mask_auth(request.auth)

    @staticmethod
    def _mask_body(body: Body) -> None:
        for pair in body.urlencoded:
            if is_sensitive_param(pair.key):
                pair.value = MASK
        for field in body.formdata:
            if field.type == "text" and is_sensitive_param(field.key):
                field.value = MASK

    @staticmethod
    def _mask_auth(auth: Auth) -> None:
        for config in auth.configs.values():
            for key, value in list(config.items()):
                if (
                    isinstance(value, str)
                    and value
                    and _is_secret_auth_key(key)
                    and not _TEMPLATE_ONLY.match(value)
                ):
                    config[key] = MASK
        # A raw Postman auth object is opaque: nothing in it can be trusted to be harmless.
        if auth.raw_postman is not None:
            auth.raw_postman = {"masked": True}

    def _mask_json(self, value: object) -> object:
        match value:
            case str():
                return self.text(value)
            case list():
                return [self._mask_json(item) for item in value]
            case dict():
                return {key: self._mask_json(item) for key, item in value.items()}
            case _:
                return value
