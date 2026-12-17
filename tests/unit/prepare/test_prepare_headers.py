"""User and automatic headers, ``Content-Type``/``Content-Length``, cookies, body hand-off."""

from collections.abc import Callable
from typing import Any

import pytest

from requester import __version__
from requester.core.errors import ValidationError
from requester.core.models import Body, Header, Request, RequestSettings
from requester.core.models.app_settings import AppSettings
from requester.core.prepare import (
    AUTO_HEADER_NAMES,
    NoBodyBuilder,
    PrepareResult,
    host_header_value,
)

type Run = Callable[..., PrepareResult]
type Make = Callable[..., Request]

BASE_AUTOS = [
    ("Cache-Control", "no-cache"),
    ("User-Agent", f"Requester/{__version__}"),
    ("Accept", "*/*"),
    ("Accept-Encoding", "gzip, deflate, br, zstd"),
    ("Connection", "keep-alive"),
    ("Host", "example.com"),
]


def names(result: PrepareResult) -> list[str]:
    return [name for name, _ in result.request.headers]


def test_get_without_body_has_the_default_automatic_headers(
    make_request: Make, run_prepare: Run
) -> None:
    result = run_prepare(make_request())
    assert result.request.headers == BASE_AUTOS
    assert [(a.name, a.value, a.enabled) for a in result.request.auto_headers] == [
        (n, v, True) for n, v in BASE_AUTOS
    ]


def test_auto_header_names_are_in_the_documented_order() -> None:
    assert AUTO_HEADER_NAMES == (
        "Cache-Control",
        "User-Agent",
        "Accept",
        "Accept-Encoding",
        "Connection",
        "Host",
        "Content-Type",
        "Content-Length",
        "Cookie",
    )


def test_user_header_replaces_auto_header_case_insensitively(
    make_request: Make, run_prepare: Run
) -> None:
    request = make_request(headers=[("user-agent", "mine/1"), ("ACCEPT", "text/plain")])
    result = run_prepare(request)
    assert result.request.headers[:2] == [("user-agent", "mine/1"), ("ACCEPT", "text/plain")]
    assert [n.lower() for n in names(result)].count("user-agent") == 1
    assert [n.lower() for n in names(result)].count("accept") == 1
    assert "User-Agent" not in [a.name for a in result.request.auto_headers]


def test_user_headers_keep_order_case_and_duplicates(make_request: Make, run_prepare: Run) -> None:
    request = make_request(headers=[("X-B", "1"), ("x-a", "2"), ("X-B", "3"), ("Set-Me", "")])
    result = run_prepare(request)
    assert result.request.headers[:4] == [("X-B", "1"), ("x-a", "2"), ("X-B", "3"), ("Set-Me", "")]


def test_disabled_and_nameless_user_headers_are_skipped(
    make_request: Make, run_prepare: Run
) -> None:
    request = make_request(
        headers=[
            Header(key="Off", value="1", enabled=False),
            Header(key="  ", value="x"),
            Header(key="{{blank}}", value="x"),
            Header(key=" On ", value="2"),
        ]
    )
    result = run_prepare(request, values={"blank": ""})
    assert ("On", "2") in result.request.headers
    assert not {"Off", ""} & set(names(result))


def test_variables_in_header_names_and_values(make_request: Make, run_prepare: Run) -> None:
    request = make_request(headers=[("X-{{n}}", "v={{v}}")])
    result = run_prepare(request, values={"n": "Tag", "v": "1"})
    assert result.request.headers[0] == ("X-Tag", "v=1")


@pytest.mark.parametrize("bad", ["a\r\nInjected: 1", "a\nb", "a\x00b"])
def test_control_characters_in_resolved_headers_are_rejected(
    make_request: Make, run_prepare: Run, bad: str
) -> None:
    request = make_request(headers=[("X-Test", "{{v}}")])
    with pytest.raises(ValidationError) as info:
        run_prepare(request, values={"v": bad})
    assert "X-Test" in info.value.user_message
    assert "Injected" not in info.value.user_message + str(info.value) + info.value.details


@pytest.mark.parametrize("name", ["User-Agent", "user-agent", "Accept-Encoding", "Cache-Control"])
def test_disabled_auto_headers_are_listed_but_not_sent(
    make_request: Make, run_prepare: Run, name: str
) -> None:
    result = run_prepare(make_request(disabled_auto_headers=[name]))
    assert name.lower() not in [n.lower() for n in names(result)]
    flags = {a.name.lower(): a.enabled for a in result.request.auto_headers}
    assert flags[name.lower()] is False
    assert sum(not enabled for enabled in flags.values()) == 1


def test_send_no_cache_header_setting(make_request: Make, run_prepare: Run) -> None:
    settings = AppSettings()
    settings.general.send_no_cache_header = False
    result = run_prepare(make_request(), settings=settings)
    assert "Cache-Control" not in names(result)
    assert "Cache-Control" not in [a.name for a in result.request.auto_headers]


def test_user_cache_control_survives_without_the_setting(
    make_request: Make, run_prepare: Run
) -> None:
    settings = AppSettings()
    settings.general.send_no_cache_header = False
    result = run_prepare(make_request(headers=[("Cache-Control", "max-age=5")]), settings=settings)
    assert ("Cache-Control", "max-age=5") in result.request.headers


@pytest.mark.parametrize(
    ("url", "host"),
    [
        ("https://example.com/x", "example.com"),
        ("https://example.com:443/x", "example.com"),
        ("http://example.com:80/x", "example.com"),
        ("http://example.com:8080/x", "example.com:8080"),
        ("https://example.com:80/x", "example.com:80"),
        ("https://user:pw@example.com/x", "example.com"),
        ("http://[::1]:3000/x", "[::1]:3000"),
        ("https://münchen.de/", "xn--mnchen-3ya.de"),
        ("http://{{host}}/", "{{host}}"),
    ],
)
def test_host_header_value(url: str, host: str) -> None:
    assert host_header_value(url) == host


def test_host_header_follows_the_final_url(make_request: Make, run_prepare: Run) -> None:
    result = run_prepare(make_request("{{base}}/p"), values={"base": "http://svc.test:8081"})
    assert ("Host", "svc.test:8081") in result.request.headers


def test_content_length_for_methods_that_carry_a_body(make_request: Make, run_prepare: Run) -> None:
    assert "Content-Length" not in names(run_prepare(make_request(method="GET")))
    post = run_prepare(make_request(method="POST"))
    assert ("Content-Length", "0") in post.request.headers
    assert "Content-Type" not in names(post)


def test_body_builder_is_called_with_resolver_and_settings(
    make_request: Make, run_prepare: Run, fake_body_builder: Callable[..., Any]
) -> None:
    fake = fake_body_builder()
    settings = AppSettings()
    settings.general.working_directory = "/work"
    settings.general.allow_reading_outside_working_dir = False
    settings.general.trim_keys_values = True
    body = Body(mode="raw", raw='{"a": "{{v}}", "b": "{{missing}}"}')
    result = run_prepare(
        make_request(method="POST", body=body),
        values={"v": "1"},
        body_builder=fake,
        settings=settings,
    )
    assert fake.calls == [body]
    ctx = fake.contexts[0]
    assert str(ctx.working_directory).replace("\\", "/").endswith("/work")
    assert ctx.allow_outside_working_dir is False
    assert ctx.trim_keys_values is True
    assert result.request.body.data == b'{"a": "1", "b": "{{missing}}"}'
    assert result.request.unresolved_variables == ["missing"]
    assert ("Content-Type", "application/json") in result.request.headers
    assert ("Content-Length", str(len(result.request.body.data))) in result.request.headers


def test_body_builder_is_not_called_for_mode_none(
    make_request: Make, run_prepare: Run, fake_body_builder: Callable[..., Any]
) -> None:
    fake = fake_body_builder()
    run_prepare(
        make_request(method="POST", body=Body(mode="none", raw="ignored")), body_builder=fake
    )
    assert fake.calls == []


def test_default_builder_builds_bodies_and_no_body_builder_refuses(
    make_request: Make, run_prepare: Run
) -> None:
    result = run_prepare(make_request(method="POST", body=Body(mode="raw", raw="x")))
    assert result.request.body.data == b"x"
    with pytest.raises(ValidationError):
        run_prepare(make_request(body=Body(mode="raw", raw="x")), body_builder=NoBodyBuilder())
    with pytest.raises(ValidationError):
        NoBodyBuilder().build(Body(mode="raw"), None)  # type: ignore[arg-type]


def test_builder_content_type_size_and_warnings(
    make_request: Make, run_prepare: Run, fake_body_builder: Callable[..., Any]
) -> None:
    fake = fake_body_builder(
        content_type="multipart/form-data; boundary=xyz", size=1234, warnings=("w1",)
    )
    result = run_prepare(
        make_request(method="POST", body=Body(mode="raw", raw="x")), body_builder=fake
    )
    assert ("Content-Type", "multipart/form-data; boundary=xyz") in result.request.headers
    assert ("Content-Length", "1234") in result.request.headers
    assert [(w.kind, w.message) for w in result.warnings] == [("body", "w1")]


def test_user_content_type_wins_over_the_body_one(
    make_request: Make, run_prepare: Run, fake_body_builder: Callable[..., Any]
) -> None:
    result = run_prepare(
        make_request(
            method="POST",
            headers=[("content-type", "application/vnd.api+json")],
            body=Body(mode="raw", raw="{}"),
        ),
        body_builder=fake_body_builder(),
    )
    types = [(n, v) for n, v in result.request.headers if n.lower() == "content-type"]
    assert types == [("content-type", "application/vnd.api+json")]


def test_content_type_and_length_can_be_disabled(
    make_request: Make, run_prepare: Run, fake_body_builder: Callable[..., Any]
) -> None:
    result = run_prepare(
        make_request(
            method="POST",
            body=Body(mode="raw", raw="{}"),
            disabled_auto_headers=["content-type", "Content-Length"],
        ),
        body_builder=fake_body_builder(),
    )
    assert not {"content-type", "content-length"} & {n.lower() for n in names(result)}


def test_unknown_size_omits_content_length(
    make_request: Make, run_prepare: Run, fake_body_builder: Callable[..., Any]
) -> None:
    class Multipart(type(fake_body_builder())):
        def build(self, body, ctx):  # type: ignore[no-untyped-def]
            built = super().build(body, ctx)
            payload = built.payload.model_copy(update={"kind": "multipart", "boundary": "b"})
            return type(built)(payload, "multipart/form-data; boundary=b", None, ())

    result = run_prepare(
        make_request(method="POST", body=Body(mode="formdata")), body_builder=Multipart()
    )
    assert "Content-Length" not in names(result)
    assert ("Content-Type", "multipart/form-data; boundary=b") in result.request.headers


def test_cookie_header_from_the_provider_with_the_final_url(
    make_request: Make, run_prepare: Run
) -> None:
    seen: list[str] = []

    def provider(url: str) -> str | None:
        seen.append(url)
        return "a=1; b=2"

    result = run_prepare(make_request("https://c.test/p?x=1"), cookie_provider=provider)
    assert seen == ["https://c.test/p?x=1"]
    assert result.request.headers[-1] == ("Cookie", "a=1; b=2")


def test_cookie_jar_can_be_disabled_per_request(make_request: Make, run_prepare: Run) -> None:
    result = run_prepare(
        make_request(settings=RequestSettings(disable_cookie_jar=True)),
        cookie_provider=lambda url: "a=1",
    )
    assert "Cookie" not in names(result)


def test_user_cookie_header_replaces_the_jar(make_request: Make, run_prepare: Run) -> None:
    result = run_prepare(
        make_request(headers=[("cookie", "mine=1")]), cookie_provider=lambda url: "a=1"
    )
    assert [v for n, v in result.request.headers if n.lower() == "cookie"] == ["mine=1"]


def test_empty_cookie_value_adds_nothing(make_request: Make, run_prepare: Run) -> None:
    assert "Cookie" not in names(run_prepare(make_request(), cookie_provider=lambda url: ""))
    assert "Cookie" not in names(run_prepare(make_request(), cookie_provider=lambda url: None))


def test_many_headers_keep_everything(make_request: Make, run_prepare: Run) -> None:
    rows = [(f"X-H{i % 400}", f"{{{{v}}}}-{i}") for i in range(1000)]
    result = run_prepare(make_request(headers=rows), values={"v": "val"})
    assert result.request.headers[:1000] == [(k, f"val-{i}") for i, (k, _) in enumerate(rows)]
    assert len(result.request.headers) == 1000 + len(BASE_AUTOS)


def test_unicode_header_values_are_kept(make_request: Make, run_prepare: Run) -> None:
    result = run_prepare(make_request(headers=[("X-Имя", "значение")]))
    assert result.request.headers[0] == ("X-Имя", "значение")


def test_method_is_passed_as_stored(make_request: Make, run_prepare: Run) -> None:
    assert run_prepare(make_request(method="purge")).request.method == "PURGE"
