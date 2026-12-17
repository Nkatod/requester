"""``formdata`` bodies: golden bytes, exact size, escaping, files, errors."""

import asyncio
import sys
from pathlib import Path

import pytest

from requester.core.errors import ValidationError
from requester.core.http.body import PreparedBody
from requester.core.models import Body, FormField
from requester.core.prepare import BodyBuildContext
from requester.core.prepare.body import StandardBodyBuilder
from requester.core.prepare.body_multipart import random_boundary
from requester.core.prepare.contracts import BuiltBody

GOLDEN = Path(__file__).parent / "golden"
BOUNDARY = "BOUNDARY123"


def build(fields: list[FormField], boundary: str = BOUNDARY, **kw: object) -> BuiltBody:
    kw.setdefault("resolve", lambda t: t)
    return StandardBodyBuilder(lambda: boundary).build(
        Body(mode="formdata", formdata=fields),
        BodyBuildContext(**kw),  # type: ignore[arg-type]
    )


def wire(built: BuiltBody) -> bytes:
    """Bytes the transport really sends (through ``PreparedBody.open()``)."""
    stream = PreparedBody(built.payload).open()
    assert stream is not None

    async def collect() -> bytes:
        return b"".join([chunk async for chunk in stream])

    return asyncio.run(collect())


def text(key: str, value: str, **kw: object) -> FormField:
    return FormField(key=key, type="text", value=value, **kw)  # type: ignore[arg-type]


def file(key: str, *src: str, **kw: object) -> FormField:
    return FormField(key=key, type="file", src=list(src), **kw)  # type: ignore[arg-type]


def test_golden_mixed_parts(tmp_path: Path) -> None:
    (tmp_path / "data.txt").write_bytes(b"hello\n")
    (tmp_path / "файл.bin").write_bytes(bytes(range(256)))
    built = build(
        [
            text("name", "Ünï ©"),
            text("note", "line1\r\nline2", content_type="text/plain; charset=utf-8"),
            text("empty", ""),
            text("off", "x", enabled=False),
            file("upload", "data.txt"),
            file(
                "upload",
                "файл.bin",
                content_type="application/x-custom",
            ),
        ],
        working_directory=tmp_path,
    )
    golden = (GOLDEN / "multipart_mixed.bin").read_bytes()
    assert wire(built) == golden
    assert built.content_type == f"multipart/form-data; boundary={BOUNDARY}"
    assert built.size == len(golden)
    assert built.payload.boundary == BOUNDARY
    assert all(Path(p.file_path).is_absolute() for p in built.payload.parts if p.file_path)


def test_size_matches_prepared_body_and_wire(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_bytes(b"x" * 1000)
    built = build(
        [text("a", "b"), file("f", "a.txt"), text("c", "я" * 10)], working_directory=tmp_path
    )
    assert built.size == PreparedBody(built.payload).size == len(wire(built))


def test_names_are_escaped_and_cannot_inject_headers() -> None:
    built = build([text('a"b\r\nX-Evil: 1', "v")])
    assert wire(built) == (GOLDEN / "multipart_escaped.bin").read_bytes()
    assert b"\r\nX-Evil" not in wire(built)


@pytest.mark.skipif(sys.platform == "win32", reason="a quote cannot be part of a Windows file name")
def test_filename_with_quote_and_newline(tmp_path: Path) -> None:
    name = 'we"ird\nname.txt'
    (tmp_path / name).write_bytes(b"x")
    built = build([file("f", name)], working_directory=tmp_path)
    data = wire(built)
    assert b'filename="we%22ird%0Aname.txt"' in data
    assert b"\nname.txt" not in data.split(b"\r\n\r\n")[0]


def test_part_content_type_rejects_line_breaks() -> None:
    with pytest.raises(ValidationError) as info:
        build([text("k", "v", content_type="text/plain\r\nX-Evil: 1")])
    assert "'k'" in info.value.user_message
    assert "X-Evil" not in info.value.user_message


def test_variables_resolved_everywhere(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_bytes(b"A")
    table = {"{{k}}": "key", "{{v}}": "val", "{{ct}}": "text/x-t", "{{p}}": "a.txt"}

    def resolve(t: str) -> str:
        for var, value in table.items():
            t = t.replace(var, value)
        return t

    built = build(
        [text("{{k}}", "{{v}}", content_type="{{ct}}"), file("f", "{{p}}", content_type="{{ct}}")],
        resolve=resolve,
        working_directory=tmp_path,
    )
    data = wire(built)
    assert b'name="key"' in data
    assert b"val\r\n" in data
    assert data.count(b"Content-Type: text/x-t") == 2
    assert b'filename="a.txt"' in data


def test_file_content_type_guessed_with_default(tmp_path: Path) -> None:
    (tmp_path / "a.json").write_bytes(b"{}")
    (tmp_path / "b.zzunknown").write_bytes(b"1")
    built = build([file("a", "a.json"), file("b", "b.zzunknown")], working_directory=tmp_path)
    types = [p.content_type for p in built.payload.parts]
    assert types == ["application/json", "application/octet-stream"]


def test_text_part_without_content_type_has_no_header() -> None:
    built = build([text("a", "b")])
    assert built.payload.parts[0].content_type is None
    assert b"Content-Type" not in wire(built)


def test_multiple_files_in_one_field(tmp_path: Path) -> None:
    (tmp_path / "1.txt").write_bytes(b"1")
    (tmp_path / "2.txt").write_bytes(b"2")
    built = build([file("f", "1.txt", "2.txt")], working_directory=tmp_path)
    assert [(p.name, p.filename) for p in built.payload.parts] == [("f", "1.txt"), ("f", "2.txt")]


def test_file_field_without_file_is_skipped_with_warning() -> None:
    built = build([file("f"), text("a", "b")])
    assert len(built.payload.parts) == 1
    assert built.warnings
    assert "'f'" in built.warnings[0]


def test_only_empty_file_field_is_no_body() -> None:
    built = build([file("f")])
    assert built.payload.kind == "none"
    assert built.content_type is None


def test_trim_keys_values() -> None:
    built = build([text("  k ", " v\n"), text(" ", " ")], trim_keys_values=True)
    assert [(p.name, p.data) for p in built.payload.parts] == [("k", b"v")]
    kept = build([text("  k ", " v\n")], trim_keys_values=False)
    assert kept.payload.parts[0].data == b" v\n"


def test_relative_paths_and_dot_dot(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.txt").write_bytes(b"A")
    built = build([file("f", "sub/a.txt")], working_directory=tmp_path)
    assert built.payload.parts[0].file_path == str((tmp_path / "sub" / "a.txt").resolve())


def test_missing_file_message_names_field_and_file(tmp_path: Path) -> None:
    with pytest.raises(ValidationError) as info:
        build([file("avatar", "me.png")], working_directory=tmp_path)
    message = info.value.user_message
    assert "me.png" in message
    assert "form-data field 'avatar'" in message
    assert "not found" in message


def test_directory_instead_of_file(tmp_path: Path) -> None:
    (tmp_path / "d").mkdir()
    with pytest.raises(ValidationError) as info:
        build([file("f", "d")], working_directory=tmp_path)
    assert "folder" in info.value.user_message


def test_unreadable_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "locked.txt").write_bytes(b"x")
    real_open = Path.open

    def deny(self: Path, *args: object, **kwargs: object):  # type: ignore[no-untyped-def]
        if self.name == "locked.txt":
            raise PermissionError(13, "Permission denied")
        return real_open(self, *args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(Path, "open", deny)
    with pytest.raises(ValidationError) as info:
        build([file("f", "locked.txt")], working_directory=tmp_path)
    assert "permission denied" in info.value.user_message


def test_outside_working_directory(tmp_path: Path) -> None:
    wd = tmp_path / "wd"
    wd.mkdir()
    (tmp_path / "out.txt").write_bytes(b"x")
    with pytest.raises(ValidationError) as info:
        build(
            [file("f", "../out.txt")],
            working_directory=wd,
            allow_outside_working_dir=False,
        )
    assert "outside the working directory" in info.value.user_message
    assert build([file("f", "../out.txt")], working_directory=wd).size is not None


def test_file_is_not_read_by_the_builder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    big = tmp_path / "big.bin"
    with big.open("wb") as handle:
        handle.truncate(50 * 1024 * 1024)

    def forbidden(*_a: object, **_k: object) -> bytes:
        raise AssertionError("file contents must not be read")

    monkeypatch.setattr(Path, "read_bytes", forbidden)
    built = build([text("a", "b"), file("f", str(big))])
    assert built.size is not None
    assert built.size > 50 * 1024 * 1024
    assert built.size == PreparedBody(built.payload).size


def test_random_boundary_by_default() -> None:
    fields = [text("a", "b")]
    first = StandardBodyBuilder().build(
        Body(mode="formdata", formdata=fields), BodyBuildContext(resolve=lambda t: t)
    )
    second = StandardBodyBuilder().build(
        Body(mode="formdata", formdata=fields), BodyBuildContext(resolve=lambda t: t)
    )
    assert first.payload.boundary != second.payload.boundary
    boundary = random_boundary()
    assert boundary.startswith("-" * 26)
    assert boundary[26:].isdigit()
    assert len(boundary) == 50
    assert first.content_type == f"multipart/form-data; boundary={first.payload.boundary}"


def test_boundary_colliding_with_a_field_is_regenerated() -> None:
    values = iter(["AAA", "BBB"])
    built = StandardBodyBuilder(lambda: next(values)).build(
        Body(mode="formdata", formdata=[text("a", "xxAAAxx")]),
        BodyBuildContext(resolve=lambda t: t),
    )
    assert built.payload.boundary == "BBB"


def test_boundary_that_always_collides_is_an_error() -> None:
    with pytest.raises(ValidationError):
        build([text("a", "xxBOUNDARY123xx")])


@pytest.mark.parametrize("boundary", ["", "a b ", "a\r\nb", "я", "x" * 71])
def test_invalid_boundary_rejected(boundary: str) -> None:
    with pytest.raises(ValidationError):
        build([text("a", "b")], boundary=boundary)


def test_boundary_with_special_chars_is_quoted_in_header() -> None:
    assert build([text("a", "b")], boundary="a:b=c").content_type == (
        'multipart/form-data; boundary="a:b=c"'
    )


def test_no_enabled_fields_is_no_body() -> None:
    assert build([text("a", "b", enabled=False)]).payload.kind == "none"
    assert build([]).content_type is None


def test_secret_values_not_in_repr_or_errors() -> None:
    built = build([text("k", "TOPSECRETVALUE")])
    assert "TOPSECRETVALUE" not in repr(built)
    with pytest.raises(ValidationError) as info:
        build(
            [file("f", "{{p}}")],
            resolve=lambda t: t.replace("{{p}}", "TOPSECRETVALUE/none.txt"),
        )
    assert "TOPSECRETVALUE" not in str(info.value)
    assert "TOPSECRETVALUE" not in info.value.user_message
