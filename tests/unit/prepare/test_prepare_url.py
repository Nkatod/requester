"""URL building in ``prepare``: variables, query, path variables, encoding, unresolved names."""

from collections.abc import Callable

import pytest

from requester.core.errors import ValidationError
from requester.core.models import QueryParam, Request, RequestSettings
from requester.core.prepare import PrepareResult
from requester.core.variables import DynamicSource, VariableContext

type Run = Callable[..., PrepareResult]
type Make = Callable[..., Request]


def test_variables_resolved_in_url_query_and_path_variables(
    make_request: Make, run_prepare: Run
) -> None:
    request = make_request(
        "{{base}}/users/:id?x={{x}}",
        query=[QueryParam(key="{{qk}}", value="{{qv}}")],
        path_variables=[("id", "{{uid}}")],
    )
    result = run_prepare(
        request, values={"base": "https://api.test", "x": "1", "qk": "k", "qv": "v", "uid": "42"}
    )
    assert result.request.url == "https://api.test/users/42?k=v"
    assert result.request.unresolved_variables == []


def test_query_rows_are_the_source_and_disabled_ones_are_dropped(
    make_request: Make, run_prepare: Run
) -> None:
    request = make_request(
        "https://h.test/p?a=1&c=3",
        query=[
            QueryParam(key="a", value="1"),
            QueryParam(key="b", value="2", enabled=False),
            QueryParam(key="c", value="3"),
        ],
    )
    assert run_prepare(request).request.url == "https://h.test/p?a=1&c=3"


def test_stale_raw_query_is_ignored_when_rows_exist(make_request: Make, run_prepare: Run) -> None:
    request = make_request("https://h.test/p?old=1", query=[QueryParam(key="new", value="2")])
    assert run_prepare(request).request.url == "https://h.test/p?new=2"


def test_all_rows_disabled_means_no_query(make_request: Make, run_prepare: Run) -> None:
    request = make_request(
        "https://h.test/p", query=[QueryParam(key="a", value="1", enabled=False)]
    )
    assert run_prepare(request).request.url == "https://h.test/p"


def test_raw_query_is_used_when_there_are_no_rows(make_request: Make, run_prepare: Run) -> None:
    assert (
        run_prepare(make_request("https://h.test/p?a=1&b")).request.url == "https://h.test/p?a=1&b"
    )


def test_flag_without_equals_and_empty_value_are_distinct(
    make_request: Make, run_prepare: Run
) -> None:
    request = make_request(
        "https://h.test/",
        query=[QueryParam(key="flag", value=None), QueryParam(key="empty", value="")],
    )
    assert run_prepare(request).request.url == "https://h.test/?flag&empty="


def test_empty_rows_and_lone_question_mark_are_dropped(
    make_request: Make, run_prepare: Run
) -> None:
    request = make_request(
        "https://h.test/?", query=[QueryParam(key="", value=""), QueryParam(key="", value=None)]
    )
    assert run_prepare(request).request.url == "https://h.test/"
    assert run_prepare(make_request("https://h.test/?")).request.url == "https://h.test/"


def test_base_variable_with_its_own_query_keeps_it(make_request: Make, run_prepare: Run) -> None:
    request = make_request("{{base}}", query=[QueryParam(key="b", value="2")])
    result = run_prepare(request, values={"base": "https://h.test/api?a=1"})
    assert result.request.url == "https://h.test/api?a=1&b=2"


def test_fragment_is_kept_after_the_query(make_request: Make, run_prepare: Run) -> None:
    request = make_request("https://h.test/p#top", query=[QueryParam(key="a", value="1")])
    assert run_prepare(request).request.url == "https://h.test/p?a=1#top"


def test_scheme_defaults_to_http_after_resolution(make_request: Make, run_prepare: Run) -> None:
    assert run_prepare(make_request("localhost:3000/x")).request.url == "http://localhost:3000/x"
    assert (
        run_prepare(make_request("{{base}}/x"), values={"base": "https://s.test"}).request.url
        == "https://s.test/x"
    )


def test_path_variable_without_value_stays(make_request: Make, run_prepare: Run) -> None:
    request = make_request("https://h.test/users/:id/posts/:post", path_variables=[("id", "7")])
    assert run_prepare(request).request.url == "https://h.test/users/7/posts/:post"


def test_port_is_not_a_path_variable(make_request: Make, run_prepare: Run) -> None:
    request = make_request("https://h.test:8443/:id", path_variables=[("id", "1"), ("8443", "x")])
    assert run_prepare(request).request.url == "https://h.test:8443/1"


def test_encode_url_on_encodes_spaces_unicode_and_idn(make_request: Make, run_prepare: Run) -> None:
    request = make_request(
        "https://münchen.de/a b/ü?q=a b&n=%20ok",
        query=[QueryParam(key="q", value="a b"), QueryParam(key="n", value="%20ok")],
    )
    url = run_prepare(request).request.url
    assert url == "https://xn--mnchen-3ya.de/a%20b/%C3%BC?q=a%20b&n=%20ok"


def test_encode_url_off_keeps_the_text(make_request: Make, run_prepare: Run) -> None:
    request = make_request(
        "https://h.test/a b?q=a b",
        query=[QueryParam(key="q", value="a b")],
        settings=RequestSettings(encode_url=False),
    )
    assert run_prepare(request).request.url == "https://h.test/a b?q=a b"


def test_unresolved_variables_stay_and_are_listed_once_in_order(
    make_request: Make, run_prepare: Run
) -> None:
    request = make_request(
        "{{host}}/{{p}}?a={{q}}",
        query=[QueryParam(key="a", value="{{q}}")],
        headers=[("X", "{{h}}")],
    )
    result = run_prepare(request, values={"p": "ok"})
    assert result.request.url == "http://{{host}}/ok?a={{q}}"  # scheme defaulted as in Postman
    assert result.request.unresolved_variables == ["host", "q", "h"]


def test_unresolved_names_do_not_get_encoded(make_request: Make, run_prepare: Run) -> None:
    request = make_request("https://h.test/{{a b}}")
    result = run_prepare(request)
    assert result.request.url == "https://h.test/{{a b}}"
    assert result.request.unresolved_variables == ["a b"]


def test_dynamic_variable_generated_per_occurrence(make_request: Make, run_prepare: Run) -> None:
    import random

    ctx = VariableContext(dynamic=DynamicSource(rng=random.Random(5)))
    request = make_request("https://h.test/{{$guid}}/{{$guid}}")
    result = run_prepare(request, ctx=ctx)
    segments = result.request.url.split("/")[3:]
    assert len(segments) == 2
    assert segments[0] != segments[1]
    assert result.request.unresolved_variables == []


def test_cycle_gives_warning_without_values(make_request: Make, run_prepare: Run) -> None:
    result = run_prepare(make_request("https://h.test/{{a}}"), values={"a": "{{b}}", "b": "{{a}}"})
    assert [w.kind for w in result.warnings] == ["variable"]
    assert "Circular" in result.warnings[0].message


def test_empty_url_raises_validation_error(make_request: Make, run_prepare: Run) -> None:
    with pytest.raises(ValidationError) as info:
        run_prepare(make_request("  "))
    assert "URL is empty" in info.value.user_message


def test_url_resolving_to_nothing_raises(make_request: Make, run_prepare: Run) -> None:
    with pytest.raises(ValidationError):
        run_prepare(make_request("{{empty}}"), values={"empty": ""})


def test_many_query_parameters(make_request: Make, run_prepare: Run) -> None:
    rows = [QueryParam(key=f"k{i}", value=f"{{{{v{i % 3}}}}}") for i in range(1000)]
    request = make_request("https://h.test/", query=rows)
    result = run_prepare(request, values={"v0": "a", "v1": "b", "v2": "c"})
    url = result.request.url
    assert url.count("&") == 999
    assert url.startswith("https://h.test/?k0=a&k1=b&k2=c&k3=a")


def test_unicode_in_variables_and_keys(make_request: Make, run_prepare: Run) -> None:
    request = make_request(
        "https://h.test/{{seg}}", query=[QueryParam(key="ключ", value="значение 😀")]
    )
    result = run_prepare(request, values={"seg": "путь"})
    assert result.request.url == (
        "https://h.test/%D0%BF%D1%83%D1%82%D1%8C"
        "?%D0%BA%D0%BB%D1%8E%D1%87=%D0%B7%D0%BD%D0%B0%D1%87%D0%B5%D0%BD%D0%B8%D0%B5%20%F0%9F%98%80"
    )
