"""Logging: rotating log file, optional console, redaction of secrets (ARCHITECTURE.md section 9).

Only the ``requester`` logger gets the level chosen by the user; the root logger stays at
``WARNING`` so that DEBUG output of HTTP libraries (which may contain headers) never reaches
the log. Redaction is a handler-level filter, because logger-level filters are skipped for
records coming from child loggers. Application code must still never log secrets, bodies,
``Authorization`` or ``Cookie`` values (AGENTS.md section 6.3); the filter is a safety net.
"""

import logging
import re
import sys
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from logging.handlers import RotatingFileHandler
from pathlib import Path

__all__ = [
    "LOG_BACKUP_COUNT",
    "LOG_FORMAT",
    "LOG_MAX_BYTES",
    "MASK",
    "LoggingHandle",
    "RedactionFilter",
    "get_redaction_filter",
    "redact",
    "setup_logging",
]

MASK = "***"
LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_BACKUP_COUNT = 5  # requester.log + requester.log.1 ... .5, up to 5 MB each
LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s [%(threadName)s] %(message)s"
MIN_SECRET_LENGTH = 3  # shorter values would garble ordinary text
_NOISY_LIBRARIES = ("urllib3", "urllib3_future", "niquests", "qh3", "keyring")
_HANDLER_TAG = "_requester_handler"

# ``Authorization: Bearer abc``, ``'Cookie': 'a=b'``, ``"Set-Cookie": "x"``; the whole header
# value (up to the end of the line, or the closing quote) is masked.
_HEADER_RE = re.compile(
    r"""\b(?P<key>(?:Proxy-)?Authorization|Set-Cookie|Cookie)(?P<kq>["']?)(?P<sep>\s*[:=]\s*)"""
    r"""(?P<val>"[^"\r\n]*"|'[^'\r\n]*'|[^\r\n]*)""",
    re.IGNORECASE,
)
# Tuple/list repr of a header: ``('Authorization', 'Bearer abc')``.
_HEADER_PAIR_RE = re.compile(
    r"""\b(?P<key>(?:Proxy-)?Authorization|Set-Cookie|Cookie)(?P<kq>["'])(?P<sep>\s*,\s*)"""
    r"""(?P<val>"[^"\r\n]*"|'[^'\r\n]*')""",
    re.IGNORECASE,
)
# Parameters whose name ends in token, secret, password, passwd or api key:
# ``token=abc``, ``"password": "x"``, ``client_secret='x'``, ``X-Api-Key: k``.
_PARAM_RE = re.compile(
    r"""\b(?P<key>[\w.-]*(?:token|secret|password|passwd|api[_-]?key))(?P<kq>["']?)"""
    r"""(?P<sep>\s*[:=]\s*)"""
    r"""(?P<val>"[^"\r\n]*"|'[^'\r\n]*'|[^\s&,;"')\]}]+)""",
    re.IGNORECASE,
)
_BEARER_RE = re.compile(r"\b(?P<key>Bearer)(?P<sep>\s+)(?P<val>[A-Za-z0-9._~+/=-]{8,})", re.I)
# Credentials in URLs: ``http://user:password@host``.
_URL_CREDENTIALS_RE = re.compile(
    r"(?P<scheme>\b[a-z][a-z0-9+.-]*://)(?P<user>[^/\s:@]*):(?P<val>[^/\s@]+)@", re.IGNORECASE
)


def _mask_value(value: str) -> str:
    if value[:1] in ("'", '"') and value[-1:] == value[:1] and len(value) >= 2:
        return value[0] + MASK + value[-1]
    return MASK


def _sub_key_sep_val(match: re.Match[str]) -> str:
    return f"{match['key']}{match['kq']}{match['sep']}{_mask_value(match['val'])}"


def _sub_bearer(match: re.Match[str]) -> str:
    return f"{match['key']}{match['sep']}{MASK}"


def _sub_url(match: re.Match[str]) -> str:
    return f"{match['scheme']}{match['user']}:{MASK}@"


class RedactionFilter(logging.Filter):
    """Masks secrets in log records (message, exception text, stack).

    Patterns: values of ``Authorization``, ``Proxy-Authorization``, ``Cookie`` and
    ``Set-Cookie``; parameters whose name ends in ``token`` (``token``, ``access_token``...),
    ``secret`` (``client_secret``), ``password``, ``passwd`` or ``api_key``; ``Bearer`` tokens;
    passwords in URLs; and any literal secret value registered with :meth:`add_secrets`
    (values shorter than ``MIN_SECRET_LENGTH`` are ignored).
    """

    def __init__(self) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._secrets: tuple[str, ...] = ()
        self._formatter = logging.Formatter()

    def add_secrets(self, values: Iterable[str]) -> None:
        """Start masking these literal values (for example secret variables)."""
        with self._lock:
            merged = set(self._secrets)
            merged.update(v for v in values if len(v) >= MIN_SECRET_LENGTH)
            self._secrets = tuple(sorted(merged, key=len, reverse=True))

    def set_secrets(self, values: Iterable[str]) -> None:
        """Replace the whole list of masked literal values."""
        with self._lock:
            self._secrets = ()
        self.add_secrets(values)

    def clear_secrets(self) -> None:
        """Forget all registered literal values."""
        with self._lock:
            self._secrets = ()

    def redact(self, text: str) -> str:
        """Return ``text`` with secrets masked."""
        text = _HEADER_PAIR_RE.sub(_sub_key_sep_val, text)
        text = _HEADER_RE.sub(_sub_key_sep_val, text)
        text = _PARAM_RE.sub(_sub_key_sep_val, text)
        text = _BEARER_RE.sub(_sub_bearer, text)
        text = _URL_CREDENTIALS_RE.sub(_sub_url, text)
        with self._lock:
            secrets = self._secrets
        for secret in secrets:
            text = text.replace(secret, MASK)
        return text

    def filter(self, record: logging.LogRecord) -> bool:
        """Redact ``record`` in place (always lets it through)."""
        record.msg = self.redact(record.getMessage())
        record.args = None
        if record.exc_info:
            if not record.exc_text:
                record.exc_text = self._formatter.formatException(record.exc_info)
            record.exc_info = None
        if record.exc_text:
            record.exc_text = self.redact(record.exc_text)
        if record.stack_info:
            record.stack_info = self.redact(record.stack_info)
        return True


_REDACTION = RedactionFilter()


def get_redaction_filter() -> RedactionFilter:
    """The process-wide filter; register secret values on it."""
    return _REDACTION


def redact(text: str) -> str:
    """Mask secrets in ``text`` with the process-wide filter."""
    return _REDACTION.redact(text)


@dataclass(slots=True)
class LoggingHandle:
    """What :func:`setup_logging` installed; call :meth:`shutdown` to remove it."""

    log_file: Path
    redaction: RedactionFilter
    handlers: list[logging.Handler] = field(default_factory=list)

    def shutdown(self) -> None:
        """Remove and close the handlers (safe to call twice)."""
        root = logging.getLogger()
        for handler in self.handlers:
            root.removeHandler(handler)
            handler.close()
        self.handlers.clear()


def _remove_installed_handlers() -> None:
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, _HANDLER_TAG, False):
            root.removeHandler(handler)
            handler.close()


def setup_logging(
    log_file: Path,
    *,
    level: int | str = logging.INFO,
    console: bool = False,
    redaction: RedactionFilter | None = None,
) -> LoggingHandle:
    """Install the rotating file handler (and a console handler if ``console``).

    Calling it again replaces the handlers installed earlier. ``redaction`` defaults to the
    process-wide filter from :func:`get_redaction_filter`.
    """
    _remove_installed_handlers()
    redaction = _REDACTION if redaction is None else redaction
    log_file.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(LOG_FORMAT)
    handlers: list[logging.Handler] = [
        RotatingFileHandler(
            log_file, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8"
        )
    ]
    if console and sys.stderr is not None:  # no stderr in a windowed (pythonw) build
        handlers.append(logging.StreamHandler(sys.stderr))
    root = logging.getLogger()
    for handler in handlers:
        handler.setFormatter(formatter)
        handler.addFilter(redaction)
        setattr(handler, _HANDLER_TAG, True)
        root.addHandler(handler)
    root.setLevel(logging.WARNING)
    logging.getLogger("requester").setLevel(level)
    for name in _NOISY_LIBRARIES:
        logging.getLogger(name).setLevel(logging.WARNING)
    return LoggingHandle(log_file=log_file, redaction=redaction, handlers=handlers)
