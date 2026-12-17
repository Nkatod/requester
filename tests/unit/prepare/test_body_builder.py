"""``StandardBodyBuilder``: raw, urlencoded and binary bodies, golden bytes and prepare()."""

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path

import pytest

from requester.core.errors import ValidationError
from requester.core.http.body import PreparedBody
from requester.core.models import Body, KeyValue
from requester.core.models.app_settings import AppSettings
from requester.core.prepare import BodyBuildContext
from requester.core.prepare.body import RAW_CONTENT_TYPES, StandardBodyBuilder
from requester.core.prepare.contracts import BuiltBody

GOLDEN = Path(__file__).parent / "golden"


def ctx_for(**kw: object) -> BodyBuildContext:
    kw.setdefault("resolve", lambda t: t)
    return BodyBuildContext(**kw)  # type: ignore[arg-type]


def build(body: Body, **kw: object) -> BuiltBody:
    return StandardBodyBuilder().build(body, ctx_for(**kw))


def stream_bytes(built: BuiltBody) -> bytes:
    """What the transport would put on the wire for ``built``."""
    prepared = PreparedBody(built.payload)
    stream = prepared.open()
    if stream is None:
        return b""

    async def collect() -> bytes:
        return b"".join([chunk async for chunk in stream])

    return asyncio.run(collect())


# --------------------------------------------------------------------------------- none / raw


def test_mode_none_is_empty() -> None:
    built = build(Body(mode="none", raw="ignored"))
    assert built.payload.kind == "none"
    assert built.content_type is None


def test_raw_golden_json_utf8() -> None:
    text = '{\n  "name": "Я",\r\n  "n": 1}\n'
    built = build(Body(mode="raw", raw=text, raw_language="json"))
    assert built.payload.kind == "bytes"
    assert built.payload.data == (GOLDEN / "raw_json.json").read_bytes()
    assert built.content_type == "application/json"
    assert built.size == len(built.payload.data)


@pytest.mark.parametrize(
    ("language", "content_type"),
    [
        ("json", "application/json"),
        ("xml", "application/xml"),
        ("text", "text/plain"),
        ("html", "text/html"),
        ("javascript", "application/javascript"),
    ],
)
def test_raw_content_type_follows_language(language: str, content_type: str) -> None:
    built = build(Body(mode="raw", raw="x", raw_language=language))  # type: ignore[arg-type]
    assert built.content_type == content_type
    assert set(RAW_CONTENT_TYPES) == {"json", "xml", "text", "html", "javascript"}


def test_raw_empty_is_no_body() -> None:
    built = build(Body(mode="raw", raw=""))
    assert built.payload.kind == "none"
    assert built.content_type is None


def test_raw_resolves_variables_only_through_ctx() -> None:
    built = build(Body(mode="raw", raw="a {{x}} b"), resolve=lambda t: t.replace("{{x}}", "Ж"))
    assert built.payload.data == "a Ж b".encode()


# ----------------------------------------------------------------------------- urlencoded


def _kv(key: str, value: str, enabled: bool = True) -> KeyValue:
    return KeyValue(key=key, value=value, enabled=enabled)


def test_urlencoded_golden() -> None:
    body = Body(
        mode="urlencoded",
        urlencoded=[
            _kv("name", "Я и ты"),
            _kv("q", "a+b&c=d% ~+"),
            _kv("empty", ""),
            _kv("", "only value"),
            _kv("skipped", "x", enabled=False),
            _kv("", ""),
            _kv("ke:y &", '[1,2]\r\n"q"\''),
        ],
    )
    built = build(body)
    assert built.payload.data == (GOLDEN / "urlencoded.txt").read_bytes()
    assert built.content_type == "application/x-www-form-urlencoded"
    assert built.size == len(built.payload.data)


def test_urlencoded_space_is_percent_20_and_plus_is_escaped() -> None:
    built = build(Body(mode="urlencoded", urlencoded=[_kv("a b", "c+d e")]))
    assert built.payload.data == b"a%20b=c%2Bd%20e"


def test_urlencoded_resolves_keys_and_values() -> None:
    built = build(
        Body(mode="urlencoded", urlencoded=[_kv("{{k}}", "{{v}}")]),
        resolve=lambda t: t.replace("{{k}}", "a&b").replace("{{v}}", "c=d"),
    )
    assert built.payload.data == b"a%26b=c%3Dd"


def test_urlencoded_trim_keys_values() -> None:
    body = Body(mode="urlencoded", urlencoded=[_kv("  k  ", "\tv v \n"), _kv("  ", "  ")])
    assert build(body, trim_keys_values=True).payload.data == b"k=v%20v"
    assert (
        build(body, trim_keys_values=False).payload.data
        == b"%20%20k%20%20=%09v%20v%20%0A&%20%20=%20%20"
    )


def test_urlencoded_without_enabled_rows_is_no_body() -> None:
    built = build(Body(mode="urlencoded", urlencoded=[_kv("a", "1", enabled=False)]))
    assert built.payload.kind == "none"
    assert built.content_type is None


def test_urlencoded_lone_surrogate_does_not_crash() -> None:
    built = build(Body(mode="urlencoded", urlencoded=[_kv("k", "a\ud800b")]))
    assert built.payload.data.startswith(b"k=a")


# ---------------------------------------------------------------------------------- binary


def test_binary_streams_file_with_mimetype(tmp_path: Path) -> None:
    file = tmp_path / "pic.png"
    file.write_bytes(b"\x89PNG\r\n" + bytes(range(256)))
    built = build(Body(mode="binary", binary_src=str(file)))
    assert built.payload.kind == "file"
    assert built.payload.file_path == str(file.resolve())
    assert built.content_type == "image/png"
    assert built.size == file.stat().st_size
    assert stream_bytes(built) == file.read_bytes()


def test_binary_unknown_extension_is_octet_stream(tmp_path: Path) -> None:
    file = tmp_path / "data.zzunknown"
    file.write_bytes(b"x")
    assert build(Body(mode="binary", binary_src=str(file))).content_type == (
        "application/octet-stream"
    )


def test_binary_relative_to_working_directory(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.txt").write_bytes(b"abc")
    built = build(Body(mode="binary", binary_src="sub/a.txt"), working_directory=tmp_path)
    assert built.payload.file_path == str((tmp_path / "sub" / "a.txt").resolve())
    assert Path(built.payload.file_path or "").is_absolute()
    assert built.size == 3


def test_binary_path_is_resolved_through_variables(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_bytes(b"abc")
    built = build(
        Body(mode="binary", binary_src="{{dir}}/a.txt"),
        resolve=lambda t: t.replace("{{dir}}", str(tmp_path)),
    )
    assert built.size == 3


@pytest.mark.parametrize("src", [None, "", "   "])
def test_binary_without_file_is_no_body_with_warning(src: str | None) -> None:
    built = build(Body(mode="binary", binary_src=src))
    assert built.payload.kind == "none"
    assert built.warnings


def test_binary_large_file_is_not_read_into_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / "big.bin"
    with file.open("wb") as handle:
        handle.truncate(50 * 1024 * 1024)

    def forbidden(*_a: object, **_k: object) -> bytes:
        raise AssertionError("the builder must not read file contents")

    monkeypatch.setattr(Path, "read_bytes", forbidden)
    built = build(Body(mode="binary", binary_src=str(file)))
    assert built.size == 50 * 1024 * 1024
    assert built.payload.data == b""


# --------------------------------------------------------------------------- file errors


def test_missing_file_has_clear_message(tmp_path: Path) -> None:
    with pytest.raises(ValidationError) as info:
        build(Body(mode="binary", binary_src="nope.bin"), working_directory=tmp_path)
    assert "nope.bin" in info.value.user_message
    assert "not found" in info.value.user_message
    assert str(tmp_path) not in info.value.user_message


def test_directory_instead_of_file(tmp_path: Path) -> None:
    (tmp_path / "d").mkdir()
    with pytest.raises(ValidationError) as info:
        build(Body(mode="binary", binary_src="d"), working_directory=tmp_path)
    assert "folder" in info.value.user_message


def test_unreadable_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = tmp_path / "secret.bin"
    file.write_bytes(b"x")
    real_open = Path.open

    def deny(self: Path, *args: object, **kwargs: object):  # type: ignore[no-untyped-def]
        if self.name == "secret.bin":
            raise PermissionError(13, "Permission denied")
        return real_open(self, *args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(Path, "open", deny)
    with pytest.raises(ValidationError) as info:
        build(Body(mode="binary", binary_src=str(file)))
    assert "permission denied" in info.value.user_message


def test_path_outside_working_directory_forbidden(tmp_path: Path) -> None:
    wd = tmp_path / "wd"
    wd.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"x")
    inside = wd / "in.txt"
    inside.write_bytes(b"y")
    forbid = {"working_directory": wd, "allow_outside_working_dir": False}
    for src in (str(outside), "../outside.txt"):
        with pytest.raises(ValidationError) as info:
            build(Body(mode="binary", binary_src=src), **forbid)
        assert "outside the working directory" in info.value.user_message
    assert build(Body(mode="binary", binary_src="in.txt"), **forbid).size == 1
    assert build(Body(mode="binary", binary_src=str(inside)), **forbid).size == 1
    allowed = build(Body(mode="binary", binary_src="../outside.txt"), working_directory=wd)
    assert allowed.size == 1


def test_error_message_names_the_path_as_written_not_its_value(tmp_path: Path) -> None:
    with pytest.raises(ValidationError) as info:
        build(
            Body(mode="binary", binary_src="{{dir}}/gone.txt"),
            resolve=lambda t: t.replace("{{dir}}", str(tmp_path / "TOPSECRETDIR")),
        )
    assert "{{dir}}/gone.txt" in info.value.user_message
    assert "TOPSECRETDIR" not in info.value.user_message
    assert "TOPSECRETDIR" not in str(info.value)
    assert "TOPSECRETDIR" not in info.value.details


def test_control_characters_in_path_are_rejected() -> None:
    with pytest.raises(ValidationError):
        build(Body(mode="binary", binary_src="a\nb.txt"))
    with pytest.raises(ValidationError):
        build(Body(mode="binary", binary_src="a\x00b.txt"))


# ---------------------------------------------------------------------------- prepare()


def test_prepare_uses_the_standard_builder_by_default(
    make_request: Callable[..., object], run_prepare: Callable[..., object]
) -> None:
    request = make_request(
        "https://example.com/",
        method="POST",
        body=Body(mode="urlencoded", urlencoded=[_kv("a", "{{v}}")]),
    )
    result = run_prepare(request, values={"v": "x y"})
    prepared = result.request  # type: ignore[attr-defined]
    assert prepared.body.data == b"a=x%20y"
    headers = dict(prepared.headers)
    assert headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert headers["Content-Length"] == "7"


def test_prepare_user_content_type_wins_over_raw_language(
    make_request: Callable[..., object], run_prepare: Callable[..., object]
) -> None:
    request = make_request(
        "https://example.com/",
        method="POST",
        headers=[("content-type", "application/vnd.api+json")],
        body=Body(mode="raw", raw="{}", raw_language="json"),
    )
    prepared = run_prepare(request).request  # type: ignore[attr-defined]
    types = [v for k, v in prepared.headers if k.lower() == "content-type"]
    assert types == ["application/vnd.api+json"]


def test_prepare_missing_file_raises_validation_error(
    make_request: Callable[..., object], run_prepare: Callable[..., object], tmp_path: Path
) -> None:
    request = make_request(
        "https://example.com/",
        method="POST",
        body=Body(mode="binary", binary_src=str(tmp_path / "gone.bin")),
    )
    with pytest.raises(ValidationError) as info:
        run_prepare(request)
    assert "gone.bin" in info.value.user_message


def test_prepare_passes_settings_to_context(
    make_request: Callable[..., object],
    run_prepare: Callable[..., object],
    tmp_path: Path,
) -> None:
    wd = tmp_path / "wd"
    wd.mkdir()
    (wd / "f.txt").write_bytes(b"12345")
    settings = AppSettings()
    settings.general.working_directory = str(wd)
    settings.general.allow_reading_outside_working_dir = False
    settings.general.trim_keys_values = True
    request = make_request(
        "https://example.com/",
        method="POST",
        body=Body(mode="binary", binary_src="f.txt"),
    )
    prepared = run_prepare(request, settings=settings).request  # type: ignore[attr-defined]
    assert prepared.body.file_path == str((wd / "f.txt").resolve())
    assert dict(prepared.headers)["Content-Length"] == "5"
    outside = make_request(
        "https://example.com/",
        method="POST",
        body=Body(mode="binary", binary_src="../wd/../x.txt"),
    )
    with pytest.raises(ValidationError):
        run_prepare(outside, settings=settings)


def test_secret_in_body_is_masked_in_display_and_not_logged(
    make_request: Callable[..., object],
    run_prepare: Callable[..., object],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    request = make_request(
        "https://example.com/",
        method="POST",
        body=Body(mode="urlencoded", urlencoded=[_kv("k", "{{tok}}")]),
    )
    result = run_prepare(request, secret={"tok": "TOPSECRETVALUE"})
    assert b"TOPSECRETVALUE" in result.request.body.data  # type: ignore[attr-defined]
    assert "TOPSECRETVALUE" not in repr(result)
    assert "TOPSECRETVALUE" not in (result.display.body or "")  # type: ignore[attr-defined]
    assert "TOPSECRETVALUE" not in caplog.text
    assert "TOPSECRETVALUE" not in repr(build(Body(mode="raw", raw="TOPSECRETVALUE")))
