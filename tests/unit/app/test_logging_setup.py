"""Logging set-up and the redaction filter (secrets must never reach the log file)."""

import io
import logging
import sys
from collections.abc import Iterator
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest

from requester.app.logging_setup import (
    LOG_BACKUP_COUNT,
    LOG_MAX_BYTES,
    MASK,
    LoggingHandle,
    RedactionFilter,
    get_redaction_filter,
    setup_logging,
)


@pytest.fixture(autouse=True)
def _restore_logging() -> Iterator[None]:
    """Setting up logging changes global state; put it back after every test."""
    root = logging.getLogger()
    saved = (list(root.handlers), root.level, logging.getLogger("requester").level)
    yield
    get_redaction_filter().clear_secrets()
    for handler in list(root.handlers):
        if handler not in saved[0]:
            root.removeHandler(handler)
            handler.close()
    root.setLevel(saved[1])
    logging.getLogger("requester").setLevel(saved[2])


@pytest.fixture
def handle(tmp_path: Path) -> LoggingHandle:
    return setup_logging(tmp_path / "logs" / "requester.log", level="DEBUG")


def read_log(handle: LoggingHandle) -> str:
    for h in handle.handlers:
        h.flush()
    return handle.log_file.read_text(encoding="utf-8")


# ----------------------------------------------------------------------------- set-up


def test_log_file_and_directory_are_created(handle: LoggingHandle) -> None:
    logging.getLogger("requester.test").info("hello")
    text = read_log(handle)
    assert handle.log_file.parent.name == "logs"
    assert "hello" in text
    assert "INFO" in text
    assert "requester.test" in text


def test_rotation_is_five_files_of_five_megabytes(handle: LoggingHandle) -> None:
    (file_handler,) = (h for h in handle.handlers if isinstance(h, RotatingFileHandler))
    assert file_handler.maxBytes == 5 * 1024 * 1024 == LOG_MAX_BYTES
    assert file_handler.backupCount == 5 == LOG_BACKUP_COUNT


def test_rotation_happens(tmp_path: Path) -> None:
    handle = setup_logging(tmp_path / "r.log", level="INFO")
    (file_handler,) = (h for h in handle.handlers if isinstance(h, RotatingFileHandler))
    file_handler.maxBytes = 2000
    log = logging.getLogger("requester.rotation")
    for i in range(100):
        log.info("line %03d %s", i, "x" * 50)
    handle.shutdown()
    assert (tmp_path / "r.log.1").exists()


def test_level_applies_to_requester_loggers_only(tmp_path: Path) -> None:
    handle = setup_logging(tmp_path / "l.log", level="WARNING")
    logging.getLogger("requester.x").info("quiet")
    logging.getLogger("requester.x").warning("loud")
    logging.getLogger("thirdparty").debug("hidden")
    logging.getLogger("niquests").debug("hidden http debug")
    text = read_log(handle)
    assert "loud" in text
    assert "quiet" not in text
    assert "hidden" not in text


def test_third_party_debug_is_never_logged_even_at_debug(handle: LoggingHandle) -> None:
    logging.getLogger("niquests").debug("GET / Authorization: Bearer s3cr3t-token-123")
    logging.getLogger("urllib3.connectionpool").debug("anything")
    assert "Bearer" not in read_log(handle)
    assert "anything" not in read_log(handle)


def test_setup_twice_replaces_handlers(tmp_path: Path) -> None:
    first = setup_logging(tmp_path / "a.log")
    second = setup_logging(tmp_path / "b.log")
    root_handlers = logging.getLogger().handlers
    assert not any(h in root_handlers for h in first.handlers)
    assert all(h in root_handlers for h in second.handlers)
    logging.getLogger("requester.t").warning("only b")
    assert "only b" in (tmp_path / "b.log").read_text(encoding="utf-8")
    assert "only b" not in (tmp_path / "a.log").read_text(encoding="utf-8")


def test_shutdown_removes_handlers_and_is_repeatable(handle: LoggingHandle) -> None:
    handle.shutdown()
    handle.shutdown()
    assert not any(h in logging.getLogger().handlers for h in handle.handlers)


def test_console_handler_only_when_requested(tmp_path: Path) -> None:
    quiet = setup_logging(tmp_path / "q.log", console=False)
    assert len(quiet.handlers) == 1
    verbose = setup_logging(tmp_path / "v.log", console=True)
    assert len(verbose.handlers) == 2
    assert all(RedactionFilter in {type(f) for f in h.filters} for h in verbose.handlers)


def test_console_output_is_redacted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stderr = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stderr)
    setup_logging(tmp_path / "c.log", console=True)
    logging.getLogger("requester.c").warning("shown: Authorization: Bearer abcdef123456")
    assert "shown" in stderr.getvalue()
    assert "abcdef123456" not in stderr.getvalue()


# ------------------------------------------------------------------------- redaction


@pytest.fixture
def flt() -> RedactionFilter:
    return RedactionFilter()


REDACTED = [
    # (input, secret that must disappear)
    ("Authorization: Bearer abc.def.ghi123", "abc.def.ghi123"),
    ("authorization: Basic dXNlcjpwYXNzd29yZA==", "dXNlcjpwYXNzd29yZA=="),
    ("Proxy-Authorization: Basic cHJveHk6c2VjcmV0", "cHJveHk6c2VjcmV0"),
    ("Cookie: sid=abc123; theme=dark", "abc123"),
    ("Set-Cookie: session=xyz789; HttpOnly; Secure", "xyz789"),
    ("headers={'Authorization': 'Bearer tok-12345678', 'Accept': 'json'}", "tok-12345678"),
    ('{"Authorization": "Bearer tok-12345678", "Accept": "json"}', "tok-12345678"),
    ("[('Cookie', 'a=secretcookie'), ('Accept', 'x')]", "secretcookie"),
    ("GET https://api.test/x?token=abc123&page=2", "abc123"),
    ("GET https://api.test/x?page=2&access_token=abc123", "abc123"),
    ("refresh_token=rrr111 id_token=iii222", "rrr111"),
    ("body client_secret=cs-999&grant_type=x", "cs-999"),
    ('{"password": "hunter2hunter2"}', "hunter2hunter2"),
    ("password=hunter2hunter2", "hunter2hunter2"),
    ("passwd: letmein", "letmein"),
    ("X-Api-Key: key-abcdef", "key-abcdef"),
    ("csrf_token=zzz999", "zzz999"),
    ("sent with Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig", "eyJhbGciOiJIUzI1NiJ9"),
    ("proxy http://user:p4ssw0rd@proxy.local:8080 failed", "p4ssw0rd"),
]


@pytest.mark.parametrize(("text", "secret"), REDACTED)
def test_secret_values_are_masked(flt: RedactionFilter, text: str, secret: str) -> None:
    result = flt.redact(text)
    assert secret not in result
    assert MASK in result


def test_surrounding_text_and_structure_survive(flt: RedactionFilter) -> None:
    assert flt.redact("GET /x?token=abc&page=2 done") == f"GET /x?token={MASK}&page=2 done"
    assert (
        flt.redact("{'Authorization': 'Bearer abcdefgh', 'Accept': 'json'}")
        == f"{{'Authorization': '{MASK}', 'Accept': 'json'}}"
    )
    assert flt.redact("http://user:pw@host/x") == f"http://user:{MASK}@host/x"


def test_case_insensitive_header_names(flt: RedactionFilter) -> None:
    assert "token123" not in flt.redact("AUTHORIZATION: Bearer token123")
    assert "c=1" not in flt.redact("cookie: c=1")


def test_ordinary_text_is_untouched(flt: RedactionFilter) -> None:
    for text in [
        "Opened workspace C:/work/default",
        "Request finished: 200 OK in 35 ms",
        "cookies.json loaded: 3 cookies",
        "max_tokens=100",
        "http://host/path?page=2",
        "Authorization header missing",
    ]:
        assert flt.redact(text) == text


def test_redaction_is_idempotent(flt: RedactionFilter) -> None:
    once = flt.redact("Authorization: Bearer abc12345678 token=zzz&password='p'")
    assert flt.redact(once) == once


def test_registered_secret_values_are_masked_everywhere(flt: RedactionFilter) -> None:
    flt.add_secrets(["my-api-secret-value", "ab", ""])  # too short ones are ignored
    result = flt.redact("sending my-api-secret-value to host; ab stays; also my-api-secret-value")
    assert "my-api-secret-value" not in result
    assert "ab stays" in result
    flt.set_secrets(["other-secret"])
    assert flt.redact("my-api-secret-value other-secret") == f"my-api-secret-value {MASK}"
    flt.clear_secrets()
    assert flt.redact("other-secret") == "other-secret"


def test_longer_secret_wins_over_its_prefix(flt: RedactionFilter) -> None:
    flt.add_secrets(["secret", "secret-long-value"])
    assert flt.redact("x secret-long-value y") == f"x {MASK} y"


# -- through real logging: the acceptance criterion (a token never reaches the log file)


def test_authorization_token_never_reaches_the_log_file(handle: LoggingHandle) -> None:
    log = logging.getLogger("requester.http")
    log.info("Sending request, Authorization: Bearer SUPER-SECRET-TOKEN-1")
    log.info(
        "headers: %s", {"Authorization": "Bearer SUPER-SECRET-TOKEN-2", "Cookie": "s=COOKIE-3"}
    )
    log.warning("retry with %s", "https://u:PASSWORD-4@host/?access_token=TOKEN-5")
    text = read_log(handle)
    for leaked in ("SUPER-SECRET-TOKEN", "COOKIE-3", "PASSWORD-4", "TOKEN-5"):
        assert leaked not in text
    assert "Sending request" in text


def test_child_logger_records_are_redacted(handle: LoggingHandle) -> None:
    # a filter on the "requester" logger would be skipped for this child logger
    logging.getLogger("requester.deep.child").error("Cookie: sid=LEAK-ME")
    assert "LEAK-ME" not in read_log(handle)


def test_third_party_warning_is_redacted_too(handle: LoggingHandle) -> None:
    logging.getLogger("some.library").warning("failed: password=LEAK-ME")
    assert "LEAK-ME" not in read_log(handle)


def test_registered_values_are_masked_in_the_file(handle: LoggingHandle) -> None:
    handle.redaction.add_secrets(["env-secret-value"])
    logging.getLogger("requester.vars").info("resolved env-secret-value for host")
    text = read_log(handle)
    assert "env-secret-value" not in text
    assert "resolved" in text


def test_exception_traceback_is_redacted(handle: LoggingHandle) -> None:
    try:
        raise ValueError("bad header Authorization: Bearer LEAK-IN-TRACEBACK")
    except ValueError:
        logging.getLogger("requester.err").exception("request failed")
    text = read_log(handle)
    assert "LEAK-IN-TRACEBACK" not in text
    assert "ValueError" in text
    assert "Traceback" in text


def test_format_args_are_redacted(handle: LoggingHandle) -> None:
    logging.getLogger("requester.a").info("value=%s", "token=LEAK-ARG")
    assert "LEAK-ARG" not in read_log(handle)


def test_filter_survives_unformattable_percent_in_message(handle: LoggingHandle) -> None:
    logging.getLogger("requester.p").info("100% done, Authorization: LEAK-PCT")
    text = read_log(handle)
    assert "100% done" in text
    assert "LEAK-PCT" not in text


# ------------------------------------------------------------ more patterns (T-006 review)

MORE_REDACTED = [
    ("secret_key=sk-live-12345", "sk-live-12345"),
    ("aws_secret_access_key=AKIAEXAMPLEKEY12345", "AKIAEXAMPLEKEY12345"),
    ("AWS_SECRET_ACCESS_KEY: wJalrXUtnFEMI", "wJalrXUtnFEMI"),
    ("secret-key: hush-hush-1", "hush-hush-1"),
    ("pwd=letmein99", "letmein99"),
    ("GET /blob?sv=2020&sig=abc%2Fdef%3D&se=2030", "abc%2Fdef%3D"),
    ("X-Amz-Signature=0123abcd4567", "0123abcd4567"),
    ('{"signature": "deadbeefcafe"}', "deadbeefcafe"),
    (
        "user sent eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.dBjftJeZ4CVP-mB92K27uh in the body",
        "dBjftJeZ4CVP",
    ),
    ("jwt=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.sig_part-9", "eyJzdWIiOiIxMjM0In0"),
]


@pytest.mark.parametrize(("text", "secret"), MORE_REDACTED)
def test_more_secret_shapes_are_masked(flt: RedactionFilter, text: str, secret: str) -> None:
    result = flt.redact(text)
    assert secret not in result
    assert MASK in result


def test_bare_jwt_is_replaced_and_text_around_it_stays(flt: RedactionFilter) -> None:
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.dBjftJeZ4CVPmB92K27uh"
    assert flt.redact(f"got {jwt} ok") == f"got {MASK} ok"


def test_signature_keyword_needs_a_boundary(flt: RedactionFilter) -> None:
    for text in ["assign=1", "design=dark", "resign: yes", "csig2=3"]:
        assert flt.redact(text) == text


# -- adversarial input: redaction runs on the UI thread and under the handler lock

_PATHOLOGICAL_SIZE = 100_000
PATHOLOGICAL = {
    "dots": "a." * (_PATHOLOGICAL_SIZE // 2),
    "dashes": "a-" * (_PATHOLOGICAL_SIZE // 2),
    "equals": "=" * _PATHOLOGICAL_SIZE,
    "ampersands": "&" * _PATHOLOGICAL_SIZE,
    "question marks": "?" * _PATHOLOGICAL_SIZE,
    "percent": "%" * _PATHOLOGICAL_SIZE,
    "long token": "A" * _PATHOLOGICAL_SIZE,
    "bearer repeats": "Bearer " * (_PATHOLOGICAL_SIZE // 7),
    "a= repeats": "a=" * (_PATHOLOGICAL_SIZE // 2),
    "scheme repeats": "a://" * (_PATHOLOGICAL_SIZE // 4),
    "ip dashes": "10.0.0.1-" * (_PATHOLOGICAL_SIZE // 9),
    "spaces": " " * _PATHOLOGICAL_SIZE,
    "cookie then spaces": "Cookie" + " " * _PATHOLOGICAL_SIZE,
    "token then spaces": "token" + " " * _PATHOLOGICAL_SIZE,
    "token repeats": "token " * (_PATHOLOGICAL_SIZE // 6),
    "token= repeats": "token=" * (_PATHOLOGICAL_SIZE // 6),
    "token=quote repeats": 'token="' * (_PATHOLOGICAL_SIZE // 7),
    "cookie repeats": "Cookie:" * (_PATHOLOGICAL_SIZE // 7),
    "cookie quote repeats": "Cookie:'" * (_PATHOLOGICAL_SIZE // 8),
    "authorization pair repeats": "Authorization'," * (_PATHOLOGICAL_SIZE // 15),
    "jwt prefix repeats": "eyJ" * (_PATHOLOGICAL_SIZE // 3),
    "jwt segment repeats": "eyJaaaaa." * (_PATHOLOGICAL_SIZE // 9),
    "jwt long run": "eyJ" + "a" * _PATHOLOGICAL_SIZE,
    "url password without at": "http://u:" + "p" * _PATHOLOGICAL_SIZE,
    "url userinfo repeats": "http://u:p" * (_PATHOLOGICAL_SIZE // 10),
    "secret_ repeats": "secret_access_" * (_PATHOLOGICAL_SIZE // 14),
    "whitespace around equals": "token \t = " * (_PATHOLOGICAL_SIZE // 10),
    "quotes": "'" * _PATHOLOGICAL_SIZE,
}


@pytest.mark.parametrize("text", list(PATHOLOGICAL.values()), ids=list(PATHOLOGICAL))
def test_redaction_is_linear_on_pathological_input(flt: RedactionFilter, text: str) -> None:
    import time

    start = time.perf_counter()
    flt.redact(text)
    assert time.perf_counter() - start < 1.0


# -- a malformed logging call must not raise from the filter


def test_malformed_format_string_does_not_raise_and_is_redacted(handle: LoggingHandle) -> None:
    log = logging.getLogger("requester.bad")
    log.info("bad %s %s", "token=LEAK-ARG-1")  # too few arguments
    log.info("%d", "Authorization: Bearer LEAK-ARG-2")  # wrong type
    log.info("no placeholder", "password=LEAK-ARG-3")  # too many arguments
    log.info("fine, still logged")
    text = read_log(handle)
    assert "fine, still logged" in text
    assert "formatting failed" in text
    for leaked in ("LEAK-ARG-1", "LEAK-ARG-2", "LEAK-ARG-3"):
        assert leaked not in text


def test_filter_returns_true_and_survives_hostile_objects(flt: RedactionFilter) -> None:
    class Hostile:
        def __str__(self) -> str:
            raise RuntimeError("no str")

        def __repr__(self) -> str:
            raise RuntimeError("no repr")

    record = logging.LogRecord("x", logging.INFO, __file__, 1, "%s %s", (Hostile(),), None)
    assert flt.filter(record) is True
    assert "LEAK" not in record.getMessage()
    record2 = logging.LogRecord("x", logging.INFO, __file__, 1, Hostile(), (), None)  # type: ignore[arg-type]
    assert flt.filter(record2) is True
    assert record2.args is None
