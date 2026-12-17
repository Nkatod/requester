"""Auth application through the applier interface, resolution of auth fields, masked display."""

import asyncio
import logging
from collections.abc import Callable

import pytest

from requester.core.models import (
    Auth,
    Body,
    BodyPayload,
    Collection,
    MultipartPart,
    PreparedRequest,
    QueryParam,
    Request,
)
from requester.core.prepare import (
    DISPLAY_BODY_LIMIT,
    AuthApplyContext,
    NullAuthApplier,
    PrepareResult,
    build_display,
)

type Run = Callable[..., PrepareResult]
type Make = Callable[..., Request]

SECRET = "s3cr3t-Value-42"


def basic(user: str, password: str) -> Auth:
    return Auth(type="basic", configs={"basic": {"username": user, "password": password}})


def test_applier_gets_only_active_type_fields_resolved(
    make_request: Make, run_prepare: Run, recording_applier: Callable[..., object]
) -> None:
    applier = recording_applier()
    auth = Auth(
        type="basic",
        configs={
            "basic": {"username": "{{u}}", "password": "{{p}}", "flag": True, "n": 3},
            "bearer": {"token": "{{ignored_missing}}"},
        },
    )
    result = run_prepare(
        make_request(auth=auth), values={"u": "bob", "p": "pw"}, auth_applier=applier
    )
    (_, got, ctx) = applier.calls[0]  # type: ignore[attr-defined]
    assert got.type == "basic"
    assert got.configs == {"basic": {"username": "bob", "password": "pw", "flag": True, "n": 3}}
    assert ctx.source == "Request 'Req'"
    assert result.request.unresolved_variables == []  # fields of other types are not resolved


def test_applier_sees_url_and_user_headers_but_no_auto_headers(
    make_request: Make, run_prepare: Run, recording_applier: Callable[..., object]
) -> None:
    applier = recording_applier()
    run_prepare(
        make_request("https://h.test/a", headers=[("X-U", "1")], auth=basic("a", "b")),
        auth_applier=applier,
    )
    seen: PreparedRequest = applier.calls[0][0]  # type: ignore[attr-defined]
    assert seen.url == "https://h.test/a"
    assert seen.headers == [("X-U", "1")]


def test_applied_header_goes_between_user_and_automatic_headers(
    make_request: Make, run_prepare: Run, recording_applier: Callable[..., object]
) -> None:
    result = run_prepare(
        make_request(headers=[("X-U", "1")], auth=basic("a", "b")),
        auth_applier=recording_applier(),
    )
    names = [n for n, _ in result.request.headers]
    assert names[:2] == ["X-U", "Authorization"]
    assert names[2] == "Cache-Control"


def test_inherited_auth_is_applied_and_labelled(
    make_request: Make, run_prepare: Run, recording_applier: Callable[..., object]
) -> None:
    collection = Collection(id="c", name="Petstore", auth=basic("{{u}}", "pw"))
    applier = recording_applier()
    result = run_prepare(
        make_request(), chain=[collection], values={"u": "bob"}, auth_applier=applier
    )
    assert result.request.auth_source == "Collection 'Petstore'"
    assert applier.calls[0][1].configs["basic"]["username"] == "bob"  # type: ignore[attr-defined]


def test_own_auth_has_no_auth_source(
    make_request: Make, run_prepare: Run, recording_applier: Callable[..., object]
) -> None:
    result = run_prepare(make_request(auth=basic("a", "b")), auth_applier=recording_applier())
    assert result.request.auth_source is None


def test_noauth_does_not_call_the_applier(
    make_request: Make, run_prepare: Run, recording_applier: Callable[..., object]
) -> None:
    applier = recording_applier()
    collection = Collection(id="c", name="C", auth=basic("a", "b"))
    run_prepare(make_request(auth=Auth(type="noauth")), chain=[collection], auth_applier=applier)
    run_prepare(make_request(auth=Auth(type="inherit")), auth_applier=applier)  # all inherit
    assert applier.calls == []  # type: ignore[attr-defined]


def test_unsupported_auth_is_passed_to_the_applier(
    make_request: Make, run_prepare: Run, recording_applier: Callable[..., object]
) -> None:
    applier = recording_applier(None)
    raw = {"type": "hawk", "hawk": []}
    run_prepare(make_request(auth=Auth(type="unsupported", raw_postman=raw)), auth_applier=applier)
    assert applier.calls[0][1].type == "unsupported"  # type: ignore[attr-defined]
    assert applier.calls[0][1].raw_postman == raw  # type: ignore[attr-defined]


def test_null_applier_warns_instead_of_silently_sending_without_auth(
    make_request: Make, run_prepare: Run
) -> None:
    result = run_prepare(make_request(auth=basic("a", "b")))
    assert [(w.kind, "'basic'" in w.message) for w in result.warnings] == [("auth", True)]
    ctx = AuthApplyContext.__new__(AuthApplyContext)  # NullAuthApplier needs only warn()
    ctx.warnings = []
    asyncio.run(NullAuthApplier().apply(PreparedRequest(url="x"), Auth(type="digest"), ctx))
    assert "digest" in ctx.warnings[0].message


def test_applier_error_propagates(make_request: Make, run_prepare: Run) -> None:
    from requester.core.errors import AuthError

    class Failing:
        async def apply(self, prepared: PreparedRequest, auth: Auth, ctx: AuthApplyContext) -> None:
            raise AuthError("boom", user_message="Could not get a token.")

    with pytest.raises(AuthError):
        run_prepare(make_request(auth=basic("a", "b")), auth_applier=Failing())


def test_applier_can_add_query_parameter_and_it_is_masked(
    make_request: Make, run_prepare: Run
) -> None:
    class QueryKey:
        async def apply(self, prepared: PreparedRequest, auth: Auth, ctx: AuthApplyContext) -> None:
            prepared.url += "?api=" + auth.configs["apikey"]["value"]  # type: ignore[operator]

    auth = Auth(type="apikey", configs={"apikey": {"key": "api", "value": SECRET, "in": "query"}})
    result = run_prepare(make_request("https://h.test/", auth=auth), auth_applier=QueryKey())
    assert result.request.url == f"https://h.test/?api={SECRET}"
    assert SECRET not in result.display.url
    assert result.display.url == "https://h.test/?api=***"


# ------------------------------------------------------------------------------- display


def everything(result: PrepareResult) -> str:
    """All the text that may be shown or logged."""
    return repr(result) + repr(result.display) + str(result.display) + repr(result.warnings)


def test_secret_variable_masked_in_url_headers_and_body(
    make_request: Make, run_prepare: Run, fake_body_builder: Callable[..., object]
) -> None:
    request = make_request(
        "https://h.test/{{tok}}?k={{tok}}",
        method="POST",
        headers=[("X-Custom", "pre-{{tok}}-post")],
        body=Body(mode="raw", raw='{"t": "{{tok}}"}'),
    )
    result = run_prepare(request, secret={"tok": SECRET}, body_builder=fake_body_builder())
    assert SECRET in result.request.url  # the real request carries it
    assert SECRET.encode() in result.request.body.data
    shown = everything(result)
    assert SECRET not in shown
    assert result.display.url == "https://h.test/***?k=***"
    assert ("X-Custom", "pre-***-post") in result.display.headers
    assert result.display.body == '{"t": "***"}'


def test_nested_secret_is_masked_in_its_resolved_form(make_request: Make, run_prepare: Run) -> None:
    request = make_request("https://h.test/{{outer}}")
    result = run_prepare(request, values={"outer": "pre-{{inner}}"}, secret={"inner": SECRET})
    assert SECRET in result.request.url
    assert SECRET not in everything(result)


def test_secret_variable_that_references_a_plain_one(make_request: Make, run_prepare: Run) -> None:
    from requester.core.variables import VarEntry, VariableContext, VarScope

    ctx = VariableContext()
    ctx.set_entries(VarScope.GLOBAL, [VarEntry("base", "abc123")])
    ctx.set_entries(VarScope.ENVIRONMENT, [VarEntry("tok", "x-{{base}}-y", secret=True)])
    result = run_prepare(make_request("https://h.test/{{tok}}"), ctx=ctx)
    assert "x-abc123-y" in result.request.url
    assert "abc123" not in everything(result)


@pytest.mark.parametrize(
    "name", ["Authorization", "authorization", "Proxy-Authorization", "Cookie"]
)
def test_sensitive_headers_are_masked_by_name(
    make_request: Make, run_prepare: Run, name: str
) -> None:
    result = run_prepare(make_request(headers=[(name, "Bearer abcdefgh")]))
    assert (name, "***") in result.display.headers
    assert "abcdefgh" not in everything(result)


def test_cookie_from_the_jar_is_masked(make_request: Make, run_prepare: Run) -> None:
    result = run_prepare(make_request(), cookie_provider=lambda url: "sid=zzz-session")
    assert ("Cookie", "zzz-session") not in result.display.headers
    assert ("Cookie", "***") in result.display.headers
    assert "zzz-session" in str(result.request.headers)
    assert "zzz-session" not in everything(result)


def test_sensitive_query_parameters_and_userinfo_are_masked(
    make_request: Make, run_prepare: Run
) -> None:
    result = run_prepare(
        make_request(
            "https://user:hunter22@h.test/p",
            query=[QueryParam(key="token", value="tt-1"), QueryParam(key="ok", value="v")],
        )
    )
    assert result.display.url == "https://user:***@h.test/p?token=***&ok=v"
    assert "hunter22" not in everything(result)


def test_literal_auth_secrets_are_masked_after_the_applier_used_them(
    make_request: Make, run_prepare: Run
) -> None:
    class Echo:
        async def apply(self, prepared: PreparedRequest, auth: Auth, ctx: AuthApplyContext) -> None:
            prepared.headers.append(("X-Api-Key", str(auth.configs["apikey"]["value"])))
            prepared.headers.append(("X-Derived", "d-" + str(auth.configs["apikey"]["value"])))

    auth = Auth(type="apikey", configs={"apikey": {"key": "X-Api-Key", "value": "{{k}}"}})
    result = run_prepare(
        make_request(auth=auth), values={"k": "plain-key-777"}, auth_applier=Echo()
    )
    assert ("X-Api-Key", "plain-key-777") in result.request.headers
    assert ("X-Api-Key", "***") in result.display.headers
    assert ("X-Derived", "d-***") in result.display.headers
    assert "plain-key-777" not in everything(result)


def test_applier_registered_secret_is_masked(make_request: Make, run_prepare: Run) -> None:
    class Token:
        async def apply(self, prepared: PreparedRequest, auth: Auth, ctx: AuthApplyContext) -> None:
            ctx.add_secret("fetched-token-xyz")
            prepared.headers.append(("X-Trace", "t=fetched-token-xyz"))

    result = run_prepare(make_request(auth=basic("a", "b")), auth_applier=Token())
    assert ("X-Trace", "t=***") in result.display.headers


def test_secrets_do_not_reach_logs_or_errors(
    make_request: Make, run_prepare: Run, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    request = make_request("https://h.test/{{tok}}/{{loop}}", headers=[("X-A", "{{tok}}{{nope}}")])
    result = run_prepare(request, values={"loop": "{{loop}}"}, secret={"tok": SECRET})
    assert SECRET not in caplog.text
    assert SECRET not in everything(result)
    assert result.request.unresolved_variables == ["nope"]
    with pytest.raises(Exception) as info:  # a header with a line break
        run_prepare(make_request(headers=[("X", "{{tok}}")]), secret={"tok": "a\nb" + SECRET})
    assert SECRET not in str(info.value) + getattr(info.value, "user_message", "")


def test_prepare_result_and_contexts_have_safe_reprs(make_request: Make, run_prepare: Run) -> None:
    result = run_prepare(
        make_request(headers=[("Authorization", "Bearer abcdefgh")]), secret={"tok": SECRET}
    )
    assert "abcdefgh" not in repr(result)
    ctx = AuthApplyContext(None, None, "Request 'x'")  # type: ignore[arg-type]
    ctx.add_secret(SECRET)
    assert SECRET not in repr(ctx)


def test_display_does_not_modify_the_prepared_request(make_request: Make, run_prepare: Run) -> None:
    result = run_prepare(make_request(headers=[("Authorization", "Bearer abcdefgh")]))
    assert ("Authorization", "Bearer abcdefgh") in result.request.headers
    assert result.display.headers is not result.request.headers


# ------------------------------------------------------------------------- display bodies


def prepared(body: BodyPayload, **fields: object) -> PreparedRequest:
    return PreparedRequest(method="POST", url="https://h.test/", body=body, **fields)  # type: ignore[arg-type]


def test_display_body_kinds() -> None:
    none = build_display(prepared(BodyPayload()), [])
    assert none.body is None
    text = build_display(
        prepared(BodyPayload(kind="bytes", data="héllo".encode())), [], body_size=6
    )
    assert (text.body, text.body_size, text.body_truncated) == ("héllo", 6, False)
    binary = build_display(prepared(BodyPayload(kind="bytes", data=b"\x00\x01\x02")), [])
    assert binary.body == "<binary data, 3 bytes>"
    file = build_display(prepared(BodyPayload(kind="file", file_path="/some/dir/photo.png")), [])
    assert file.body == "<file: photo.png>"


def test_display_multipart_hides_file_paths_and_masks_text() -> None:
    payload = BodyPayload(
        kind="multipart",
        boundary="BND",
        parts=[
            MultipartPart(name="a", data=b"value " + SECRET.encode()),
            MultipartPart(
                name="f",
                filename="r.txt",
                content_type="text/plain",
                file_path="/private/dir/r.txt",
            ),
        ],
    )
    shown = build_display(prepared(payload), [SECRET]).body or ""
    assert SECRET not in shown
    assert "value ***" in shown
    assert 'filename="r.txt"' in shown
    assert "<file: r.txt>" in shown
    assert "/private/dir" not in shown
    assert shown.rstrip().endswith("--BND--")


def test_display_body_is_truncated_and_a_secret_at_the_cut_is_masked() -> None:
    data = b"a" * (DISPLAY_BODY_LIMIT - 5) + SECRET.encode() + b"tail" * 100
    shown = build_display(prepared(BodyPayload(kind="bytes", data=data)), [SECRET])
    assert shown.body_truncated
    assert shown.body is not None
    assert len(shown.body) == DISPLAY_BODY_LIMIT
    assert SECRET[:6] not in shown.body


def test_display_masks_secret_in_json_escaped_form() -> None:
    secret = 'pa"ss\\word'
    body = b'{"p": "pa\\"ss\\\\word"}'
    assert "ss" not in (
        build_display(prepared(BodyPayload(kind="bytes", data=body)), [secret]).body or ""
    )


def test_unicode_secret_is_masked(make_request: Make, run_prepare: Run) -> None:
    result = run_prepare(make_request("https://h.test/{{t}}"), secret={"t": "пароль-😀"})
    assert "пароль" not in everything(result)


def test_large_input_with_many_secret_references_is_fast_enough(
    make_request: Make, run_prepare: Run
) -> None:
    rows = [(f"X-{i}", "{{tok}}-{{plain}}") for i in range(1000)]
    result = run_prepare(make_request(headers=rows), values={"plain": "p"}, secret={"tok": SECRET})
    assert len(result.display.headers) == 1000 + 6
    assert all(v == "***-p" for n, v in result.display.headers if n.startswith("X-"))
    assert SECRET not in everything(result)
