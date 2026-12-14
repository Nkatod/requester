"""Exception hierarchy (docs/ARCHITECTURE.md section 8)."""

from pathlib import Path

import pytest

from requester.core import errors as e


@pytest.mark.parametrize(
    "cls",
    [
        e.ValidationError,
        e.StorageError,
        e.ConflictError,
        e.MigrationError,
        e.ImportError_,
        e.TransportError,
        e.AuthError,
        e.ScriptError,
        e.RunnerError,
    ],
)
def test_all_derive_from_requester_error(cls: type[e.RequesterError]) -> None:
    assert issubclass(cls, e.RequesterError)
    assert not issubclass(cls, ImportError)  # ImportError_ must not clash with the builtin


def test_storage_subtree() -> None:
    assert issubclass(e.ConflictError, e.StorageError)
    assert issubclass(e.MigrationError, e.StorageError)
    assert not issubclass(e.ImportError_, e.StorageError)


def test_every_error_has_user_message_and_details() -> None:
    for cls in (
        e.RequesterError,
        e.ValidationError,
        e.StorageError,
        e.ConflictError,
        e.MigrationError,
        e.ImportError_,
        e.AuthError,
        e.ScriptError,
        e.RunnerError,
    ):
        err = cls()
        assert err.user_message
        assert err.details == ""
    assert e.TransportError(e.TransportErrorKind.DNS).user_message


def test_user_message_and_details() -> None:
    err = e.StorageError("boom", user_message="Could not save", details="errno 13", path=Path("x"))
    assert str(err) == "boom"
    assert err.user_message == "Could not save"
    assert err.details == "errno 13"
    assert err.path == Path("x")


def test_user_message_falls_back_to_message() -> None:
    assert e.AuthError("token expired").user_message == "token expired"


def test_transport_kinds() -> None:
    assert {k.name for k in e.TransportErrorKind} == {
        "DNS",
        "CONNECT",
        "TIMEOUT",
        "TLS",
        "PROXY",
        "PROTOCOL",
        "CANCELLED",
        "TOO_LARGE",
        "OTHER",
    }
    err = e.TransportError(e.TransportErrorKind.TIMEOUT, "timed out")
    assert err.kind is e.TransportErrorKind.TIMEOUT


def test_script_error_carries_line_and_traceback() -> None:
    err = e.ScriptError("NameError", line=3, traceback="Traceback ...")
    assert err.line == 3
    assert err.traceback == "Traceback ..."
    assert err.details == "Traceback ..."


def test_can_be_raised_and_caught_as_base() -> None:
    with pytest.raises(e.RequesterError):
        raise e.MigrationError("x")
