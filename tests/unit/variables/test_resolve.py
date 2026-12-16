"""Scope priorities, enabled/disabled, current vs initial, nesting, cycles (T-011)."""

import gc
import random
import time
from collections.abc import Callable
from itertools import combinations

import pytest

from requester.core.models import Variable
from requester.core.variables import (
    PRIORITY,
    DynamicSource,
    VarEntry,
    VariableContext,
    VarScope,
    resolve,
)

SCOPES = tuple(reversed(PRIORITY))  # widest first: global, collection, environment, data, local


def ctx_of(**scopes: dict[str, str]) -> VariableContext:
    ctx = VariableContext()
    for scope, values in scopes.items():
        ctx.set_values(VarScope(scope.rstrip("_")), values)
    return ctx


@pytest.mark.parametrize(("wide", "narrow"), list(combinations(SCOPES, 2)))
def test_narrower_scope_wins_for_every_pair(wide: VarScope, narrow: VarScope) -> None:
    ctx = ctx_of(**{wide.value: {"x": "wide"}, narrow.value: {"x": "narrow"}})
    result = resolve("{{x}}", ctx)
    assert result.text == "narrow"
    assert [(r.scope, r.value) for r in result.used] == [(narrow, "narrow")]


def test_priority_order_matches_spec() -> None:
    assert SCOPES == (
        VarScope.GLOBAL,
        VarScope.COLLECTION,
        VarScope.ENVIRONMENT,
        VarScope.DATA,
        VarScope.LOCAL,
    )
    ctx = ctx_of(
        **{s.value: {"x": s.value} for s in SCOPES},
    )
    assert resolve("{{x}}", ctx).text == "local"


@pytest.mark.parametrize("scope", SCOPES)
def test_each_scope_resolves_alone(scope: VarScope) -> None:
    assert resolve("a {{x}} b", ctx_of(**{scope.value: {"x": "1"}})).text == "a 1 b"


def test_disabled_variable_counts_as_absent() -> None:
    ctx = VariableContext()
    ctx.set_variables(VarScope.GLOBAL, [Variable(key="x", value="global")])
    ctx.set_variables(VarScope.ENVIRONMENT, [Variable(key="x", value="env", enabled=False)])
    assert resolve("{{x}}", ctx).text == "global"


def test_disabled_only_variable_is_unresolved() -> None:
    ctx = VariableContext().set_variables(
        VarScope.GLOBAL, [Variable(key="x", value="v", enabled=False)]
    )
    result = resolve("{{x}}", ctx)
    assert result.text == "{{x}}"
    assert result.unresolved == ["x"]


def test_disabled_duplicate_does_not_hide_enabled_one() -> None:
    ctx = VariableContext().set_variables(
        VarScope.COLLECTION,
        [Variable(key="x", value="off", enabled=False), Variable(key="x", value="on")],
    )
    assert resolve("{{x}}", ctx).text == "on"


def test_first_enabled_duplicate_wins() -> None:
    ctx = VariableContext().set_variables(
        VarScope.COLLECTION, [Variable(key="x", value="one"), Variable(key="x", value="two")]
    )
    assert resolve("{{x}}", ctx).text == "one"


def test_current_value_beats_initial() -> None:
    ctx = VariableContext().set_variables(
        VarScope.ENVIRONMENT, [Variable(key="x", value="initial")], current={"x": "current"}
    )
    assert resolve("{{x}}", ctx).text == "current"


def test_initial_used_when_no_current() -> None:
    ctx = VariableContext().set_variables(
        VarScope.ENVIRONMENT, [Variable(key="x", value="initial")], current={"other": "y"}
    )
    assert resolve("{{x}}", ctx).text == "initial"


def test_empty_current_value_is_a_value() -> None:
    ctx = VariableContext().set_entries(
        VarScope.GLOBAL, [VarEntry(key="x", initial="initial", current="")]
    )
    assert resolve("[{{x}}]", ctx).text == "[]"


def test_current_does_not_cross_scopes() -> None:
    # A current value belongs to its own scope: the narrower scope still wins by priority.
    ctx = VariableContext()
    ctx.set_variables(VarScope.GLOBAL, [Variable(key="x", value="g")], current={"x": "g-cur"})
    ctx.set_variables(VarScope.ENVIRONMENT, [Variable(key="x", value="e")])
    assert resolve("{{x}}", ctx).text == "e"


def test_unresolved_stay_literal_and_are_listed_once_in_order() -> None:
    ctx = ctx_of(global_={}, **{"local": {"ok": "1"}})
    result = resolve("{{b}} {{ok}} {{a}} {{b}}", ctx)
    assert result.text == "{{b}} 1 {{a}} {{b}}"
    assert result.unresolved == ["b", "a"]
    assert [r.name for r in result.used] == ["ok"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", ""),
        ("no variables", "no variables"),
        ("{{}}", "{{}}"),
        ("{x}", "{x}"),
        ("{{x}", "{{x}"),
        ("{{{x}}}", "{v}"),
        ("{{x}}{{x}}", "vv"),
        ("pre-{{x}}-post", "pre-v-post"),
    ],
)
def test_syntax_edge_cases(text: str, expected: str) -> None:
    assert resolve(text, ctx_of(local={"x": "v"})).text == expected


def test_names_may_contain_spaces_and_are_not_trimmed() -> None:
    ctx = ctx_of(local={"my var": "1", " pad ": "2"})
    assert resolve("{{my var}}", ctx).text == "1"
    assert resolve("{{ pad }}", ctx).text == "2"
    padded = resolve("{{pad}}", ctx)
    assert padded.text == "{{pad}}"
    assert padded.unresolved == ["pad"]


def test_names_are_case_sensitive() -> None:
    result = resolve("{{X}}", ctx_of(local={"x": "1"}))
    assert result.unresolved == ["X"]


def test_nested_references_resolve_recursively() -> None:
    ctx = ctx_of(
        global_={},
        **{"environment": {"base": "https://{{host}}/{{version}}", "host": "h.test"}},
        collection={"version": "v{{major}}"},
        local={"major": "2"},
    )
    result = resolve("{{base}}/users", ctx)
    assert result.text == "https://h.test/v2/users"
    assert {r.name for r in result.used} == {"base", "host", "version", "major"}


def test_nested_unresolved_is_reported() -> None:
    result = resolve("{{a}}", ctx_of(local={"a": "x-{{missing}}"}))
    assert result.text == "x-{{missing}}"
    assert result.unresolved == ["missing"]


def test_nested_reference_resolves_in_value_scope_context_not_by_scope_of_owner() -> None:
    # {{a}} lives in global but refers to {{b}}, which the local scope overrides: the full
    # context is used for every nested lookup (as in Postman).
    ctx = ctx_of(**{"global": {"a": "{{b}}", "b": "global-b"}}, local={"b": "local-b"})
    assert resolve("{{a}}", ctx).text == "local-b"


def test_depth_limit_is_ten() -> None:
    values = {f"v{i}": f"{{{{v{i + 1}}}}}" for i in range(0, 12)}
    values["v12"] = "end"
    ctx = ctx_of(local=values)
    # v0 -> v1 -> ... : expanding v0 is depth 1, ..., v9 is depth 10, v10 would be depth 11.
    result = resolve("{{v0}}", ctx)
    assert result.text == "{{v10}}"
    assert [w.kind for w in result.warnings] == ["depth"]
    assert result.warnings[0].name == "v10"
    assert result.unresolved == []


def test_chain_of_exactly_ten_resolves() -> None:
    values = {f"v{i}": f"{{{{v{i + 1}}}}}" for i in range(0, 9)}
    values["v9"] = "end"
    assert resolve("{{v0}}", ctx_of(local=values)).text == "end"


def test_custom_max_depth() -> None:
    ctx = ctx_of(local={"a": "{{b}}", "b": "{{c}}", "c": "end"})
    assert resolve("{{a}}", ctx, max_depth=2).text == "{{c}}"
    assert resolve("{{a}}", ctx, max_depth=3).text == "end"


def test_self_reference_is_a_cycle() -> None:
    result = resolve("{{a}}", ctx_of(local={"a": "x{{a}}y"}))
    assert result.text == "x{{a}}y"
    assert [(w.kind, w.name) for w in result.warnings] == [("cycle", "a")]
    assert result.unresolved == []


def test_two_variable_cycle_leaves_reference_and_warns() -> None:
    result = resolve("{{a}}", ctx_of(local={"a": "{{b}}", "b": "{{a}}"}))
    assert result.text == "{{a}}"
    assert len(result.warnings) == 1
    warning = result.warnings[0]
    assert warning.kind == "cycle"
    assert warning.chain == ("a", "b")
    assert "a -> b -> a" in warning.message


def test_cycle_does_not_affect_sibling_references() -> None:
    ctx = ctx_of(local={"a": "{{b}}", "b": "{{a}}", "ok": "fine"})
    result = resolve("{{a}} {{ok}}", ctx)
    assert result.text == "{{a}} fine"


def test_repeated_use_is_not_a_cycle() -> None:
    ctx = ctx_of(local={"a": "{{b}}{{b}}", "b": "x"})
    result = resolve("{{a}}", ctx)
    assert result.text == "xx"
    assert result.warnings == []


def test_warnings_are_deduplicated() -> None:
    ctx = ctx_of(local={"a": "{{a}}"})
    assert len(resolve("{{a}} {{a}} {{a}}", ctx).warnings) == 1


def test_resolved_text_is_not_rescanned() -> None:
    # A value that yields literal braces is not expanded a second time.
    ctx = ctx_of(local={"a": "{", "b": "{x}}", "x": "BOOM"})
    assert resolve("{{a}}{{b}}", ctx).text == "{{x}}"


def test_dynamic_in_nested_value_is_generated_per_expansion() -> None:
    ctx = ctx_of(local={"id": "{{$randomInt}}"})
    ctx.dynamic = DynamicSource(rng=random.Random(5))
    result = resolve("{{id}}-{{id}}-{{id}}-{{id}}-{{id}}-{{id}}", ctx)
    assert len(set(result.text.split("-"))) > 1


def test_dynamic_inside_nested_value_is_not_memoised() -> None:
    ctx = ctx_of(local={"outer": "{{inner}}", "inner": "{{$guid}}"})
    ctx.dynamic = DynamicSource(rng=random.Random(1))
    parts = resolve("{{outer}} {{outer}} {{inner}}", ctx).text.split(" ")
    assert len(set(parts)) == 3


def best_of(fn: Callable[[], object], runs: int = 5) -> float:
    """Fastest of ``runs`` timings (seconds) with the GC quiesced (after a warm-up call)."""
    fn()
    gc.collect()
    gc.disable()
    try:
        best = float("inf")
        for _ in range(runs):
            start = time.perf_counter()
            fn()
            best = min(best, time.perf_counter() - start)
        return best
    finally:
        gc.enable()


def test_resolving_1000_variables_is_fast() -> None:
    values = {f"v{i}": f"value-{i}" for i in range(1000)}
    ctx = ctx_of(environment=values)
    text = " ".join(f"{{{{v{i}}}}}" for i in range(1000))
    result = resolve(text, ctx)
    assert result.text.endswith("value-999")
    assert not result.unresolved
    elapsed = best_of(lambda: resolve(text, ctx))
    assert elapsed < 0.010, f"{elapsed * 1000:.1f} ms"


def test_resolving_1000_nested_variables_is_fast() -> None:
    values = {f"v{i}": f"{{{{w{i}}}}}" for i in range(1000)}
    values |= {f"w{i}": f"x{i}" for i in range(1000)}
    ctx = ctx_of(environment=values)
    text = " ".join(f"{{{{v{i}}}}}" for i in range(1000))
    assert resolve(text, ctx).text.endswith("x999")
    elapsed = best_of(lambda: resolve(text, ctx))
    assert elapsed < 0.010, f"{elapsed * 1000:.1f} ms"


# ------------------------------------------------------------- exponential blow-up


def fan_out(n: int, levels: int = 9) -> VariableContext:
    """v0..v{levels-1} = "{{vNext}}" * n; the last one is "x": n**levels leaves without a cache."""
    values = {f"v{i}": f"{{{{v{i + 1}}}}}" * n for i in range(levels)}
    values[f"v{levels}"] = "x"
    return ctx_of(local=values)


@pytest.mark.parametrize("n", range(2, 11))
def test_fan_out_chain_is_memoised_and_stays_fast(n: int) -> None:
    ctx = fan_out(n, levels=7)  # 10**7 leaves if expanded naively; depth 8 <= 10
    start = time.perf_counter()
    result = resolve("{{v0}}", ctx)
    elapsed = time.perf_counter() - start
    assert elapsed < 0.5, f"n={n}: {elapsed:.2f} s"
    if n <= 6:  # 6**7 = 279 936 chars: fits the budget, so the result is the exact expansion
        assert result.text == "x" * n**7
        assert result.warnings == []
    else:  # the size budget is a safety net for the rest
        assert len(result.text) <= 32 * 1024 * 1024


@pytest.mark.parametrize("n", range(4, 11))
def test_fan_out_example_from_review_finishes_quickly(n: int) -> None:
    ctx = fan_out(n, levels=9)
    start = time.perf_counter()
    result = resolve("{{v0}}", ctx)
    assert time.perf_counter() - start < 0.5
    assert len(result.text) <= 32 * 1024 * 1024


def test_memoised_result_is_identical_to_naive_expansion() -> None:
    ctx = fan_out(3, levels=5)
    assert resolve("{{v0}}", ctx).text == "x" * 3**5
    assert resolve("{{v0}}", ctx).used[-1].name == "v0"


def test_memoisation_respects_depth_for_each_use() -> None:
    # chain c0 -> c1 -> ... -> c8 -> "end" has height 8 under c0; "short" reaches c4 at depth 1,
    # so it fits; reusing the cached c4 under deeper parents must not exceed the limit.
    values = {f"c{i}": f"{{{{c{i + 1}}}}}" for i in range(8)}
    values["c8"] = "end"
    values["deep"] = "{{d1}}"
    values |= {f"d{i}": f"{{{{d{i + 1}}}}}" for i in range(1, 6)}
    values["d6"] = "{{c4}}"  # c4 reached at depth 8: c4..c8 need depth 8 + 5 > 10
    ctx = ctx_of(local=values)
    plain = resolve("{{c4}}", ctx)
    assert plain.text == "end"
    result = resolve("{{c4}} {{deep}}", ctx)
    assert result.text.split(" ")[0] == "end"
    assert result.text.split(" ")[1] != "end"
    assert any(w.kind == "depth" for w in result.warnings)


def test_budget_of_expansions_is_a_safety_net_for_cycles() -> None:
    # v9 refers back to v0: nothing is "pure", so memoisation does not help; the budget does.
    values = {f"v{i}": f"{{{{v{i + 1}}}}}" * 6 for i in range(9)}
    values["v9"] = "{{v0}}"
    ctx = ctx_of(local=values)
    start = time.perf_counter()
    result = resolve("{{v0}}", ctx)
    assert time.perf_counter() - start < 1.0
    kinds = {w.kind for w in result.warnings}
    assert "limit" in kinds
    assert "{{" in result.text


def test_small_max_expansions_leaves_references_literal() -> None:
    ctx = ctx_of(local={"a": "{{b}}", "b": "{{c}}", "c": "end"})
    result = resolve("{{a}}", ctx, max_expansions=1)
    assert result.text == "{{b}}"
    assert [w.kind for w in result.warnings] == ["limit"]
    assert result.warnings[0].name == "b"
    assert resolve("{{a}}", ctx, max_expansions=3).text == "end"


def test_max_chars_leaves_reference_literal_and_warns() -> None:
    ctx = ctx_of(local={"big": "x" * 100, "small": "y"})
    result = resolve("{{small}}{{big}}", ctx, max_chars=50)
    assert result.text == "y{{big}}"
    assert [(w.kind, w.name) for w in result.warnings] == [("limit", "big")]
    assert [r.name for r in result.used] == ["small"]


def test_variable_that_was_not_substituted_is_not_reported_as_used() -> None:
    values = {f"v{i}": f"{{{{v{i + 1}}}}}" for i in range(12)}
    values["v12"] = "end"
    result = resolve("{{v0}}", ctx_of(local=values))
    assert result.text == "{{v10}}"
    names = [r.name for r in result.used]
    assert "v10" not in names  # left literal because of the depth limit
    assert set(names) == {f"v{i}" for i in range(10)}


def test_limit_warning_never_contains_values() -> None:
    ctx = ctx_of(local={"a": "{{b}}", "b": "TOP-SECRET-VALUE"})
    result = resolve("{{a}}", ctx, max_expansions=1)
    assert all("TOP-SECRET-VALUE" not in w.message for w in result.warnings)
