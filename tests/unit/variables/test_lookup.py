"""lookup(), list_variables(), secrets stay out of reprs, errors and logs (T-011)."""

import logging

import pytest

from requester.core.errors import ValidationError
from requester.core.models import Variable
from requester.core.variables import (
    MASK,
    VariableContext,
    VarScope,
    generate,
    list_variables,
    lookup,
    resolve,
)

SECRET = "s3cr3t-VALUE-4711"


def make() -> VariableContext:
    ctx = VariableContext()
    ctx.set_variables(VarScope.GLOBAL, [Variable(key="x", value="g"), Variable(key="only_g")])
    ctx.set_variables(
        VarScope.ENVIRONMENT,
        [
            Variable(key="x", value="e", description="env x"),
            Variable(key="token", value=SECRET, type="secret", description="api token"),
        ],
    )
    ctx.set_values(VarScope.LOCAL, {"x": "l"})
    return ctx


def test_lookup_returns_winner() -> None:
    ref = lookup("x", make())
    assert ref is not None
    assert (ref.value, ref.scope, ref.overridden_by, ref.secret) == (
        "l",
        VarScope.LOCAL,
        None,
        False,
    )


def test_lookup_unknown_is_none() -> None:
    assert lookup("nope", make()) is None
    assert lookup("nope", make(), scope=VarScope.GLOBAL) is None


def test_lookup_in_specific_scope_reports_override() -> None:
    ctx = make()
    in_global = lookup("x", ctx, scope=VarScope.GLOBAL)
    in_env = lookup("x", ctx, scope=VarScope.ENVIRONMENT)
    in_local = lookup("x", ctx, scope=VarScope.LOCAL)
    assert in_global is not None
    assert in_env is not None
    assert in_local is not None
    assert (in_global.value, in_global.overridden_by) == ("g", VarScope.LOCAL)
    assert (in_env.value, in_env.overridden_by) == ("e", VarScope.LOCAL)
    assert (in_local.value, in_local.overridden_by) == ("l", None)


def test_lookup_not_overridden_when_alone() -> None:
    ref = lookup("only_g", make(), scope=VarScope.GLOBAL)
    assert ref is not None
    assert ref.overridden_by is None
    assert lookup("only_g", make(), scope=VarScope.LOCAL) is None


def test_lookup_ignores_disabled() -> None:
    ctx = VariableContext().set_variables(
        VarScope.GLOBAL, [Variable(key="x", value="v", enabled=False)]
    )
    assert lookup("x", ctx) is None
    assert lookup("x", ctx, scope=VarScope.GLOBAL) is None


def test_lookup_dynamic() -> None:
    ref = lookup("$guid", VariableContext())
    assert ref is not None
    assert ref.scope is VarScope.DYNAMIC
    assert lookup("$nope", VariableContext()) is None
    assert lookup("$guid", VariableContext(), scope=VarScope.GLOBAL) is None


def test_list_variables_one_row_per_name_with_winning_scope() -> None:
    rows = {r.name: r for r in list_variables(make(), include_dynamic=False)}
    assert set(rows) == {"x", "only_g", "token"}
    assert rows["x"].scope is VarScope.LOCAL
    assert rows["x"].value == "l"
    assert rows["only_g"].scope is VarScope.GLOBAL


def test_list_variables_masks_secrets() -> None:
    rows = {r.name: r for r in list_variables(make())}
    assert rows["token"].value == MASK
    assert rows["token"].secret
    assert rows["token"].description == "api token"
    assert all(SECRET not in repr(r) for r in rows.values())


def test_list_variables_includes_dynamic_with_descriptions_after_variables() -> None:
    rows = list_variables(make())
    kinds = [r.scope is VarScope.DYNAMIC for r in rows]
    assert kinds == sorted(kinds)  # all static first, then dynamic
    dynamic = [r for r in rows if r.scope is VarScope.DYNAMIC]
    assert any(r.name == "$guid" for r in dynamic)
    assert all(r.description and r.value for r in dynamic)


def test_list_variables_skips_disabled() -> None:
    ctx = VariableContext().set_variables(
        VarScope.GLOBAL, [Variable(key="x", value="v", enabled=False)]
    )
    assert list_variables(ctx, include_dynamic=False) == []


# ------------------------------------------------------------------------------ secrets


def test_secret_value_is_substituted_but_masked_in_reprs() -> None:
    result = resolve("Bearer {{token}}", make())
    assert result.text == f"Bearer {SECRET}"
    assert SECRET not in repr(result)
    assert all(SECRET not in repr(r) for r in result.used)
    ref = lookup("token", make())
    assert ref is not None
    assert SECRET not in repr(ref)
    entry = make().entry(VarScope.ENVIRONMENT, "token")
    assert entry is not None
    assert SECRET not in repr(entry)


def test_secret_never_reaches_logs_or_warnings(caplog: pytest.LogCaptureFixture) -> None:
    ctx = VariableContext().set_variables(
        VarScope.ENVIRONMENT,
        [
            Variable(key="a", value=f"{SECRET}-{{{{b}}}}", type="secret"),
            Variable(key="b", value="{{a}}", type="secret"),
        ],
    )
    with caplog.at_level(logging.DEBUG):
        result = resolve("{{a}}", ctx)
    assert result.warnings
    assert SECRET not in caplog.text
    assert all(SECRET not in w.message for w in result.warnings)
    assert caplog.text  # the cycle warning was logged (names only)


def test_unknown_dynamic_error_contains_only_the_name() -> None:
    with pytest.raises(ValidationError, match=r"\$nope"):
        generate("$nope")
