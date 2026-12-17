"""Structured URL pieces (query rows, path variables) never change the URL structure."""

from collections.abc import Callable

import pytest

from requester.core.errors import ValidationError
from requester.core.models import QueryParam, Request, RequestSettings
from requester.core.prepare import PrepareResult
from requester.core.urlkit import parse

type Run = Callable[..., PrepareResult]
type Make = Callable[..., Request]

NASTY = ["x#y", "a&b=c", "a=b", "a?b=1#c", "a/b", "100% sure", "a+b c", "ключ é😀", "q=1&r=2#f"]


def rows(key: str, value: str) -> list[QueryParam]:
    return [QueryParam(key=key, value=value), QueryParam(key="z", value="1")]


@pytest.mark.parametrize("value", NASTY)
def test_query_value_cannot_inject_parameters_or_fragment(
    make_request: Make, run_prepare: Run, value: str
) -> None:
    request = make_request("https://x.io/", query=rows("k", "{{v}}"))
    url = run_prepare(request, values={"v": value}).request.url
    parts = parse(url)
    assert parts.fragment is None
    assert len(parts.query or []) == 2
    assert [i.key for i in parts.query or []] == ["k", "z"]
    assert (parts.query or [])[1].value == "1"


@pytest.mark.parametrize("key", NASTY)
def test_query_key_cannot_inject_parameters_or_fragment(
    make_request: Make, run_prepare: Run, key: str
) -> None:
    request = make_request("https://x.io/", query=rows("{{v}}", "c"))
    url = run_prepare(request, values={"v": key}).request.url
    parts = parse(url)
    assert parts.fragment is None
    assert len(parts.query or []) == 2
    first = (parts.query or [])[0]
    assert first.value == "c"
    assert "=" not in first.key and "&" not in first.key


@pytest.mark.parametrize("value", NASTY)
def test_path_variable_value_stays_one_segment(
    make_request: Make, run_prepare: Run, value: str
) -> None:
    request = make_request("https://x.io/u/:id/end", path_variables=[("id", "{{v}}")])
    url = run_prepare(request, values={"v": value}).request.url
    parts = parse(url)
    assert parts.query is None
    assert parts.fragment is None
    assert len(parts.path_segments) == 3
    assert parts.path_segments[0] == "u"
    assert parts.path_segments[2] == "end"


@pytest.mark.parametrize(
    ("value", "query", "path"),
    [
        ("x#y", "x%23y", "x%23y"),
        ("a&b=c", "a%26b=c", "a&b=c"),
        ("a?b=1#c", "a?b=1%23c", "a%3Fb=1%23c"),
        ("a/b", "a/b", "a%2Fb"),
        ("100% sure", "100%25%20sure", "100%25%20sure"),
        ("é+ ", "%C3%A9+%20", "%C3%A9+%20"),
    ],
)
def test_encoded_forms_with_encoding_on(
    make_request: Make, run_prepare: Run, value: str, query: str, path: str
) -> None:
    request = make_request(
        "https://x.io/u/:id",
        query=[QueryParam(key="k", value="{{v}}")],
        path_variables=[("id", "{{v}}")],
    )
    url = run_prepare(request, values={"v": value}).request.url
    assert url == f"https://x.io/u/{path}?k={query}"


def test_encoding_off_leaves_values_as_they_are(make_request: Make, run_prepare: Run) -> None:
    request = make_request(
        "https://x.io/u/:id",
        query=[QueryParam(key="k", value="{{v}}"), QueryParam(key="z", value="1")],
        path_variables=[("id", "{{v}}")],
        settings=RequestSettings(encode_url=False),
    )
    url = run_prepare(request, values={"v": "a b&c/d"}).request.url
    assert url == "https://x.io/u/a b&c/d?k=a b&c/d&z=1"


def test_user_typed_url_text_is_still_parsed_as_text(make_request: Make, run_prepare: Run) -> None:
    """Without rows the query text of the URL field is typed text: `&` splits it."""
    url = run_prepare(make_request("https://x.io/?k={{v}}&z=1"), values={"v": "a&b=c"}).request.url
    assert url == "https://x.io/?k=a&b=c&z=1"


def test_variable_typed_into_the_base_may_hold_a_path(make_request: Make, run_prepare: Run) -> None:
    url = run_prepare(
        make_request("{{base}}/x"), values={"base": "https://h.io/api/v1"}
    ).request.url
    assert url == "https://h.io/api/v1/x"


def test_many_rows_with_nasty_values(make_request: Make, run_prepare: Run) -> None:
    request = make_request(
        "https://x.io/", query=[QueryParam(key=f"k{i}", value="{{v}}") for i in range(1000)]
    )
    parts = parse(run_prepare(request, values={"v": "a&b#c=d"}).request.url)
    assert parts.fragment is None
    assert len(parts.query or []) == 1000


# ------------------------------------------------------------------ control characters


def test_control_characters_in_final_url_are_rejected_without_encoding(
    make_request: Make, run_prepare: Run
) -> None:
    request = make_request("https://x.io/{{v}}", settings=RequestSettings(encode_url=False))
    with pytest.raises(ValidationError) as info:
        run_prepare(request, values={"v": "a\r\nHost: evil-marker"})
    assert "evil-marker" not in info.value.user_message + str(info.value) + info.value.details


def test_control_characters_are_escaped_with_encoding(make_request: Make, run_prepare: Run) -> None:
    url = run_prepare(make_request("https://x.io/{{v}}"), values={"v": "a\r\nb"}).request.url
    assert url == "https://x.io/a%0D%0Ab"


def test_control_characters_in_cookie_are_rejected(make_request: Make, run_prepare: Run) -> None:
    with pytest.raises(ValidationError) as info:
        run_prepare(make_request(), cookie_provider=lambda url: "a=1\r\nX: evil-marker")
    assert "evil-marker" not in info.value.user_message + str(info.value) + info.value.details


# ----------------------------------------------------------------------- path warnings


def test_path_variable_without_value_warns(make_request: Make, run_prepare: Run) -> None:
    result = run_prepare(make_request("https://x.io/u/:id/:other", path_variables=[("id", "1")]))
    assert [(w.kind, w.message) for w in result.warnings] == [
        ("url", "Path variable 'other' has no value; ':other' is sent as it is")
    ]


def test_path_variable_resolving_to_empty_warns(make_request: Make, run_prepare: Run) -> None:
    result = run_prepare(
        make_request("https://x.io/u/:id", path_variables=[("id", "{{e}}")]), values={"e": ""}
    )
    assert result.request.url == "https://x.io/u/:id"
    assert [w.kind for w in result.warnings] == ["url"]


def test_path_variable_absent_from_url_warns(make_request: Make, run_prepare: Run) -> None:
    result = run_prepare(make_request("https://x.io/u", path_variables=[("gone", "1")]))
    assert [(w.kind, w.message) for w in result.warnings] == [
        ("url", "Path variable 'gone' is not used in the URL")
    ]


def test_complete_path_variables_do_not_warn(make_request: Make, run_prepare: Run) -> None:
    result = run_prepare(make_request("https://x.io/u/:id", path_variables=[("id", "1")]))
    assert result.warnings == []
