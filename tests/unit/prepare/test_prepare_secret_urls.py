"""Secret values never survive in the displayed URL, whatever way they were encoded."""

import random
from collections.abc import Callable

import pytest

from requester.core.models import QueryParam, Request, RequestSettings
from requester.core.prepare import PrepareResult
from requester.core.variables import DynamicSource, VarEntry, VariableContext, VarScope

type Run = Callable[..., PrepareResult]
type Make = Callable[..., Request]

SECRETS = [
    "a b/c",
    "p@ss word",
    "100% sure/ok",
    "tok/en+x==é",
    "p:w d",
    "a;b c",
    "a<b>c/d",
    "{br}ace d",
    "x#y&z=1?",
    "пароль 😀/1",
]


def shown(result: PrepareResult) -> str:
    return result.display.url + repr(result) + repr(result.display)


def leaked(result: PrepareResult, secret: str) -> bool:
    """True if the secret or any significant piece of it survives in what may be displayed."""
    text = shown(result)
    pieces = [
        piece
        for piece in ("a b", "p@ss", "100%", "tok/en", "p:w", "a;b", "a<b", "{br}", "x#y", "пароль")
        if piece in secret
    ]
    return secret in text or any(piece in text for piece in pieces)


@pytest.mark.parametrize("secret", SECRETS)
@pytest.mark.parametrize("encode_url", [True, False])
def test_secret_in_path_query_value_and_key(
    make_request: Make, run_prepare: Run, secret: str, encode_url: bool
) -> None:
    request = make_request(
        "https://x.io/p/{{t}}?k={{t}}",
        query=[QueryParam(key="k", value="{{t}}"), QueryParam(key="{{t}}", value="1")],
        settings=RequestSettings(encode_url=encode_url),
    )
    result = run_prepare(request, secret={"t": secret})
    assert not leaked(result, secret), result.display.url
    assert "***" in result.display.url


@pytest.mark.parametrize("secret", SECRETS)
def test_secret_in_path_variable_value(make_request: Make, run_prepare: Run, secret: str) -> None:
    request = make_request("https://x.io/u/:id", path_variables=[("id", "pv id={{t}}")])
    result = run_prepare(request, secret={"t": secret})
    assert not leaked(result, secret), result.display.url


@pytest.mark.parametrize("secret", SECRETS)
@pytest.mark.parametrize("encode_url", [True, False])
def test_secret_in_userinfo(
    make_request: Make, run_prepare: Run, secret: str, encode_url: bool
) -> None:
    request = make_request(
        "https://user:{{t}}@x.io/", settings=RequestSettings(encode_url=encode_url)
    )
    result = run_prepare(request, secret={"t": secret})
    assert not leaked(result, secret), result.display.url
    assert result.display.url.endswith("@x.io/")


def test_issue_repro_url_is_masked_but_real_request_keeps_the_secret(
    make_request: Make, run_prepare: Run
) -> None:
    request = make_request(
        "https://x.io/p/{{t}}?k={{t}}", query=[QueryParam(key="k", value="{{t}}")]
    )
    result = run_prepare(request, secret={"t": "a b/c"})
    assert result.request.url == "https://x.io/p/a%20b/c?k=a%20b/c"
    assert result.display.url == "https://x.io/p/***?k=***"


def test_secret_inside_a_longer_non_secret_text_of_the_url(
    make_request: Make, run_prepare: Run
) -> None:
    request = make_request("https://x.io/pre-{{t}}-post")
    result = run_prepare(request, secret={"t": "a b"})
    assert result.display.url == "https://x.io/pre-***-post"


# ------------------------------------------------------------------ dynamic in secrets


def dynamic_ctx(secret_value: str) -> VariableContext:
    ctx = VariableContext(dynamic=DynamicSource(rng=random.Random(11)))
    ctx.set_entries(VarScope.ENVIRONMENT, [VarEntry("o", secret_value, secret=True)])
    return ctx


def test_secret_with_dynamic_part_is_masked_entirely(make_request: Make, run_prepare: Run) -> None:
    request = make_request(
        "https://x.io/?",
        query=[QueryParam(key="q", value="{{o}}"), QueryParam(key="r", value="{{o}}")],
    )
    result = run_prepare(request, ctx=dynamic_ctx("abc-{{$randomInt}}"))
    assert result.display.url == "https://x.io/?q=***&r=***"
    q, r = (pair.split("=")[1] for pair in result.request.url.split("?")[1].split("&"))
    assert q == r  # generated once per preparation, so that it can be masked
    assert q.startswith("abc-")


def test_secret_depending_on_dynamic_through_another_variable(
    make_request: Make, run_prepare: Run
) -> None:
    ctx = VariableContext(dynamic=DynamicSource(rng=random.Random(2)))
    ctx.set_entries(VarScope.GLOBAL, [VarEntry("d", "{{$guid}}")])
    ctx.set_entries(VarScope.ENVIRONMENT, [VarEntry("o", "tok-{{d}}", secret=True)])
    result = run_prepare(make_request("https://x.io/{{o}}"), ctx=ctx)
    assert result.display.url == "https://x.io/***"
    assert "tok-" in result.request.url


def test_dynamic_secret_does_not_change_the_callers_context(
    make_request: Make, run_prepare: Run
) -> None:
    ctx = dynamic_ctx("abc-{{$randomInt}}")
    run_prepare(make_request("https://x.io/{{o}}"), ctx=ctx)
    assert ctx.scopes[VarScope.ENVIRONMENT]["o"].initial == "abc-{{$randomInt}}"


def test_plain_dynamic_variables_still_differ_per_occurrence(
    make_request: Make, run_prepare: Run
) -> None:
    ctx = VariableContext(dynamic=DynamicSource(rng=random.Random(3)))
    url = run_prepare(make_request("https://x.io/{{$guid}}/{{$guid}}"), ctx=ctx).request.url
    first, second = url.split("/")[3:]
    assert first != second


def test_host_header_of_the_display_never_shows_a_piece_of_a_secret(
    make_request: Make, run_prepare: Run
) -> None:
    """A secret with ``/`` typed into the user info splits the URL; the real Host holds a piece."""
    result = run_prepare(make_request("https://user:{{t}}@x.io/"), secret={"t": "100% sure/ok"})
    assert ("Host", "user:100% sure") in result.request.headers
    assert ("Host", "x.io") in result.display.headers
    assert "100%" not in repr(result.display)
