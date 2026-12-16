"""apply_raw_change / apply_query_change / path variables (T-010, DATA_MODEL.md 2.2)."""

import random

import pytest

from requester.core.models import PathVariable, QueryParam, Url
from requester.core.urlkit import (
    apply_query_change,
    apply_raw_change,
    extract_path_variables,
    fill_path_variables,
    parse,
    sync_query,
)


def qp(
    key: str, value: str | None = "", *, enabled: bool = True, description: str = ""
) -> QueryParam:
    return QueryParam(key=key, value=value, enabled=enabled, description=description)


def pairs(url: Url) -> list[tuple[str, str | None, bool]]:
    return [(p.key, p.value, p.enabled) for p in url.query]


# --- path variables -----------------------------------------------------------------------------

EXTRACT_CASES = [
    ("", []),
    ("http://h/users/:id", ["id"]),
    ("http://h/users/:id/posts/:postId", ["id", "postId"]),
    ("http://h/:a/:b/:a", ["a", "b"]),
    ("http://localhost:8080", []),
    ("http://localhost:8080/", []),
    ("localhost:8080/:id", ["id"]),
    ("http://h:8080/x/:id?y=:z", ["id"]),
    ("http://h/x?y=:z#:f", []),
    ("{{baseUrl}}/:id", ["id"]),
    ("{{baseUrl}}:{{port}}/:id", ["id"]),
    ("http://h/a:b/c", []),
    ("http://h/:", []),
    ("http://h/:/x", []),
    ("http://h/:{{id}}", []),
    ("http://h/x/{{a:b}}", []),
    ("http://h/:id.json", ["id.json"]),
    ("http://h/:8080", ["8080"]),
    ("http://user:pass@h/:id", ["id"]),
    ("http://[::1]:80/:id", ["id"]),
    ("http://h/{{p/:x}}/:y", ["y"]),
]


@pytest.mark.parametrize(("raw", "names"), EXTRACT_CASES)
def test_extract_path_variables(raw: str, names: list[str]) -> None:
    assert extract_path_variables(raw) == names


FILL_CASES = [
    ("http://h/users/:id", {"id": "42"}, "http://h/users/42"),
    ("http://h/:a/:b", {"a": "1", "b": "2"}, "http://h/1/2"),
    ("http://h/:a/:a", {"a": "x"}, "http://h/x/x"),
    ("http://h/users/:id", {}, "http://h/users/:id"),
    ("http://h/users/:id", {"id": ""}, "http://h/users/:id"),
    ("http://h/users/:id", {"other": "1"}, "http://h/users/:id"),
    ("http://h:8080/:id", {"id": "7"}, "http://h:8080/7"),
    ("http://h:8080/x", {"8080": "no"}, "http://h:8080/x"),
    ("http://h/:id?id=:id#:id", {"id": "7"}, "http://h/7?id=:id#:id"),
    ("{{baseUrl}}/:id", {"id": "{{userId}}"}, "{{baseUrl}}/{{userId}}"),
    ("http://h/:id/", {"id": "7"}, "http://h/7/"),
    ("http://h/a/:id", {"id": "x y"}, "http://h/a/x y"),
    ("http://h/a/:id", {"id": "p/q"}, "http://h/a/p/q"),
    ("http://h/a:id", {"id": "7"}, "http://h/a:id"),
]


@pytest.mark.parametrize(("raw", "values", "expected"), FILL_CASES)
def test_fill_path_variables(raw: str, values: dict[str, str], expected: str) -> None:
    assert fill_path_variables(raw, values) == expected


# --- raw edits ----------------------------------------------------------------------------------


def test_raw_change_builds_enabled_query() -> None:
    url = apply_raw_change(Url(raw=""), "http://h/p?a=1&b&c=&=d#f")
    assert url.raw == "http://h/p?a=1&b&c=&=d#f"
    assert pairs(url) == [("a", "1", True), ("b", None, True), ("c", "", True), ("", "d", True)]


def test_raw_change_removing_query_clears_enabled_items() -> None:
    url = apply_raw_change(Url(raw="http://h?a=1", query=[qp("a", "1")]), "http://h")
    assert url.query == []


def test_raw_change_keeps_disabled_params_in_place() -> None:
    old = Url(
        raw="http://h?a=1&c=3",
        query=[qp("a", "1"), qp("b", "2", enabled=False), qp("c", "3")],
    )
    new = apply_raw_change(old, "http://h?a=10&c=3")
    assert pairs(new) == [("a", "10", True), ("b", "2", False), ("c", "3", True)]


def test_raw_change_disabled_first_and_last() -> None:
    old = Url(
        raw="http://h?a=1",
        query=[qp("x", "1", enabled=False), qp("a", "1"), qp("y", "2", enabled=False)],
    )
    new = apply_raw_change(old, "http://h?a=1&b=2")
    assert pairs(new) == [("x", "1", False), ("a", "1", True), ("y", "2", False), ("b", "2", True)]


def test_raw_change_insert_before_disabled_keeps_disabled_after_its_neighbour() -> None:
    old = Url(raw="h?a=1&b=2", query=[qp("a", "1"), qp("d", "x", enabled=False), qp("b", "2")])
    new = apply_raw_change(old, "h?z=0&a=1&b=2")
    assert [p.key for p in new.query] == ["z", "a", "d", "b"]


def test_raw_change_deleting_anchor_moves_disabled_to_previous_neighbour() -> None:
    old = Url(raw="h?a=1&b=2", query=[qp("a", "1"), qp("b", "2"), qp("d", "x", enabled=False)])
    new = apply_raw_change(old, "h?a=1")
    assert [p.key for p in new.query] == ["a", "d"]


def test_raw_change_all_enabled_removed_keeps_disabled() -> None:
    old = Url(raw="h?a=1", query=[qp("d", "x", enabled=False), qp("a", "1")])
    new = apply_raw_change(old, "h")
    assert pairs(new) == [("d", "x", False)]


def test_raw_change_multiple_disabled_keep_relative_order() -> None:
    old = Url(
        raw="h?a=1",
        query=[qp("a", "1"), qp("d1", "1", enabled=False), qp("d2", "2", enabled=False)],
    )
    new = apply_raw_change(old, "h?a=2")
    assert [p.key for p in new.query] == ["a", "d1", "d2"]


def test_raw_change_keeps_descriptions_of_enabled_params() -> None:
    old = Url(
        raw="h?a=1&b=2",
        query=[qp("a", "1", description="first"), qp("b", "2", description="second")],
    )
    changed_value = apply_raw_change(old, "h?a=9&b=2")
    assert [(p.key, p.value, p.description) for p in changed_value.query] == [
        ("a", "9", "first"),
        ("b", "2", "second"),
    ]
    inserted = apply_raw_change(old, "h?z=0&a=1&b=2")
    assert [(p.key, p.description) for p in inserted.query] == [
        ("z", ""),
        ("a", "first"),
        ("b", "second"),
    ]
    renamed = apply_raw_change(old, "h?aa=1&b=2")
    assert [(p.key, p.description) for p in renamed.query] == [("aa", "first"), ("b", "second")]
    removed = apply_raw_change(old, "h?b=2")
    assert [(p.key, p.description) for p in removed.query] == [("b", "second")]


def test_raw_change_duplicate_keys_preserved() -> None:
    url = apply_raw_change(Url(raw=""), "h?a=1&a=2&a")
    assert pairs(url) == [("a", "1", True), ("a", "2", True), ("a", None, True)]


def test_raw_change_empty_value_vs_no_equals() -> None:
    url = apply_raw_change(Url(raw=""), "h?a&b=")
    assert [p.value for p in url.query] == [None, ""]


def test_raw_change_trailing_question_mark_makes_empty_row() -> None:
    url = apply_raw_change(Url(raw="h"), "h?")
    assert pairs(url) == [("", None, True)]


def test_raw_change_variables_with_delimiters() -> None:
    url = apply_raw_change(Url(raw=""), "{{baseUrl}}/x?k={{v?a&b=c}}&n={{n}}")
    assert pairs(url) == [("k", "{{v?a&b=c}}", True), ("n", "{{n}}", True)]


def test_raw_change_stores_raw_as_typed() -> None:
    raw = " http://h/a b?x= 1 "
    assert apply_raw_change(Url(raw=""), raw).raw == raw


def test_raw_change_path_variables_follow_raw_and_keep_values() -> None:
    old = Url(
        raw="h/:a/:b",
        path_variables=[
            PathVariable(key="a", value="1", description="da"),
            PathVariable(key="b", value="2"),
        ],
    )
    new = apply_raw_change(old, "h/:b/:c/:a")
    assert [(v.key, v.value, v.description) for v in new.path_variables] == [
        ("b", "2", ""),
        ("c", "", ""),
        ("a", "1", "da"),
    ]


def test_raw_change_drops_path_variable_when_segment_is_removed() -> None:
    old = Url(raw="h/:a", path_variables=[PathVariable(key="a", value="1")])
    assert apply_raw_change(old, "h/").path_variables == []


def test_raw_change_port_is_not_a_path_variable() -> None:
    assert apply_raw_change(Url(raw=""), "http://localhost:8080").path_variables == []


def test_raw_change_does_not_mutate_input() -> None:
    old = Url(raw="h?a=1", query=[qp("a", "1"), qp("d", "1", enabled=False)])
    snapshot = old.model_copy(deep=True)
    apply_raw_change(old, "h?b=2")
    assert old == snapshot


# --- query edits --------------------------------------------------------------------------------


def test_query_change_rebuilds_raw_from_enabled_items() -> None:
    url = apply_query_change(Url(raw="http://h/p"), [qp("a", "1"), qp("b", None), qp("c", "")])
    assert url.raw == "http://h/p?a=1&b&c="
    assert len(url.query) == 3


def test_query_change_excludes_disabled_from_raw_but_keeps_them() -> None:
    query = [qp("a", "1"), qp("b", "2", enabled=False), qp("c", "3")]
    url = apply_query_change(Url(raw="http://h"), query)
    assert url.raw == "http://h?a=1&c=3"
    assert pairs(url) == [("a", "1", True), ("b", "2", False), ("c", "3", True)]


def test_query_change_no_enabled_items_removes_question_mark() -> None:
    url = apply_query_change(Url(raw="http://h?a=1"), [qp("a", "1", enabled=False)])
    assert url.raw == "http://h"
    assert apply_query_change(Url(raw="http://h?a=1"), []).raw == "http://h"


def test_query_change_keeps_fragment_and_base() -> None:
    url = apply_query_change(Url(raw="{{baseUrl}}/p/:id?old=1#frag"), [qp("n", "2")])
    assert url.raw == "{{baseUrl}}/p/:id?n=2#frag"


def test_query_change_keeps_fragment_without_query() -> None:
    assert apply_query_change(Url(raw="http://h#frag"), [qp("a", "1")]).raw == "http://h?a=1#frag"
    assert apply_query_change(Url(raw="http://h?a=1#frag"), []).raw == "http://h#frag"


def test_query_change_keeps_duplicate_keys_order() -> None:
    url = apply_query_change(Url(raw="h"), [qp("a", "1"), qp("b", "x"), qp("a", "2")])
    assert url.raw == "h?a=1&b=x&a=2"


def test_query_change_with_variables() -> None:
    url = apply_query_change(Url(raw="{{u}}"), [qp("{{k}}", "{{v?x&y}}")])
    assert url.raw == "{{u}}?{{k}}={{v?x&y}}"
    assert apply_raw_change(url, url.raw).query[0].value == "{{v?x&y}}"


def test_query_change_unicode_and_plus_as_typed() -> None:
    url = apply_query_change(Url(raw="h"), [qp("ключ", "знач+ение")])
    assert url.raw == "h?ключ=знач+ение"


def test_query_change_keeps_path_variable_values() -> None:
    old = Url(raw="h/:id", path_variables=[PathVariable(key="id", value="5")])
    new = apply_query_change(old, [qp("a", "1")])
    assert new.path_variables == [PathVariable(key="id", value="5")]
    assert new.raw == "h/:id?a=1"


def test_query_change_copies_params() -> None:
    params = [qp("a", "1")]
    url = apply_query_change(Url(raw="h"), params)
    params[0].value = "changed"
    assert url.query[0].value == "1"


def test_sync_query_repairs_raw_from_query() -> None:
    url = Url(raw="http://h?stale=1#f", query=[qp("a", "1"), qp("b", "2", enabled=False)])
    assert sync_query(url).raw == "http://h?a=1#f"


# --- consistency --------------------------------------------------------------------------------


def test_raw_then_query_is_a_fixed_point() -> None:
    for raw in ["h?a=1&b&c=&=d#f", "h?", "h?&&", "{{b}}/:id?k={{v?&}}", "h#f", "h"]:
        url = apply_raw_change(Url(raw=""), raw)
        assert apply_query_change(url, url.query).raw == raw


def test_random_edit_sequences_keep_invariants() -> None:
    rng = random.Random(1214)
    keys = ["a", "b", "c", "d", "{{k}}", "é"]
    url = Url(raw="http://h/:id")
    for _ in range(300):
        if rng.random() < 0.5:
            enabled = [
                qp(rng.choice(keys), rng.choice([None, "", "1", "x y"]))
                for _ in range(rng.randint(0, 4))
            ]
            query = enabled + [
                qp(rng.choice(keys), "d", enabled=False) for _ in range(rng.randint(0, 2))
            ]
            rng.shuffle(query)
            url = apply_query_change(url, query)
        else:
            raw = "http://h/:id" + rng.choice(["", "?", "?a=1", "?a&b=&c=3&a=4", "?x=1#f"])
            url = apply_raw_change(url, raw)
        enabled_items = [(p.key, p.value) for p in url.query if p.enabled]
        assert enabled_items == (parse(url.raw).query or [])
        assert [v.key for v in url.path_variables] == ["id"]
