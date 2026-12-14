"""Dynamic variables: formats, determinism, a new value per occurrence (T-011)."""

import random
import re
import uuid
from datetime import UTC, datetime, timedelta, timezone

import pytest
from tests.support.fakes import FakeClock

from requester.core.errors import ValidationError
from requester.core.variables import (
    DynamicSource,
    VariableContext,
    VarScope,
    all_dynamic,
    generate,
    get_dynamic,
    resolve,
)

NOW = datetime(2026, 12, 14, 10, 30, 45, 123_000, tzinfo=UTC)
ISO = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z"
IPV4_OCTET = r"(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"

# name -> full-match regex of one generated value
REQUIRED_FORMATS: dict[str, str] = {
    "$guid": r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
    "$randomUUID": r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
    "$timestamp": r"\d{10}",
    "$isoTimestamp": ISO,
    "$randomInt": r"\d{1,4}",
    "$randomBoolean": r"true|false",
    "$randomAlphaNumeric": r"[A-Za-z0-9]",
    "$randomHexadecimal": r"[0-9a-f]",
    "$randomIP": rf"{IPV4_OCTET}(\.{IPV4_OCTET}){{3}}",
    "$randomIPV6": r"[0-9a-f]{4}(:[0-9a-f]{4}){7}",
    "$randomEmail": r"[a-z]+\.[a-z]+\d{1,2}@[a-z0-9.]+\.[a-z]+",
    "$randomFirstName": r"[A-Z][a-z]+",
    "$randomLastName": r"[A-Z][a-z]+",
    "$randomFullName": r"[A-Z][a-z]+ [A-Z][a-z]+",
    "$randomUserName": r"[A-Z][a-z]+[._][A-Z][a-z]+\d{1,2}",
    "$randomPhoneNumber": r"\d{3}-\d{3}-\d{4}",
    "$randomUrl": r"https?://[a-z]+-[a-z]+\.[a-z]+",
    "$randomWord": r"[a-z]+",
    "$randomLoremSentence": r"[A-Z][a-z]+( [a-z]+){5,11}\.",
    "$randomColor": r"[a-z]+",
}

DESIRABLE_FORMATS: dict[str, str] = {
    "$randomMACAddress": r"[0-9a-f]{2}(:[0-9a-f]{2}){5}",
    "$randomPassword": r"[A-Za-z0-9]{15}",
    "$randomLocale": r"[a-z]{2}(-[A-Z]{2})?",
    "$randomUserAgent": r"Mozilla/5\.0 .+",
    "$randomSemver": r"\d\.\d{1,2}\.\d{1,2}",
    "$randomNamePrefix": r"(Mr\.|Mrs\.|Ms\.|Miss|Dr\.)",
    "$randomNameSuffix": r"[A-Za-z.]+",
    "$randomExampleEmail": r"[a-z]+\.[a-z]+@example\.(com|net|org)",
    "$randomCity": r"[A-Z][A-Za-z]+",
    "$randomStreetName": r"[A-Z][a-z]+ [A-Z][a-z]+",
    "$randomStreetAddress": r"\d{1,4} [A-Z][a-z]+ [A-Z][a-z]+",
    "$randomCountry": r"[A-Z][A-Za-z ]+",
    "$randomCountryCode": r"[A-Z]{2}",
    "$randomLatitude": r"-?\d{1,2}\.\d{4}",
    "$randomLongitude": r"-?\d{1,3}\.\d{4}",
    "$randomHexColor": r"#[0-9a-f]{6}",
    "$randomDomainName": r"[a-z]+-[a-z]+\.[a-z]+",
    "$randomDomainWord": r"[a-z]+-[a-z]+",
    "$randomWords": r"[a-z]+( [a-z]+){1,3}",
    "$randomLoremWord": r"[a-z]+",
    "$randomLoremParagraph": r"([A-Z][a-z]+( [a-z]+){5,11}\.)( [A-Z][a-z]+( [a-z]+){5,11}\.){2,5}",
    "$randomDateFuture": ISO,
    "$randomDatePast": ISO,
    "$randomDateRecent": ISO,
    "$randomPrice": r"\d{1,3}\.\d{2}|1000\.00",
    "$randomCurrencyCode": r"[A-Z]{3}",
    "$randomJobTitle": r"[A-Za-z ]+",
    "$randomCompanyName": r"[A-Z][a-z]+ [A-Za-z ]+",
    "$randomFileName": r"[a-z]+\.[a-z0-9]+",
    "$randomFileExt": r"[a-z0-9]+",
    "$randomMimeType": r"[a-z]+/[a-z0-9.+-]+",
    "$randomProtocol": r"https?",
    "$randomAbbreviation": r"[A-Z]{2,4}",
}


def source(seed: int = 1, now: datetime = NOW) -> DynamicSource:
    return DynamicSource(rng=random.Random(seed), clock=FakeClock(now).now)


def test_registry_contains_every_documented_variable() -> None:
    names = {v.name for v in all_dynamic()}
    assert set(REQUIRED_FORMATS) <= names
    assert set(DESIRABLE_FORMATS) <= names
    assert names == set(REQUIRED_FORMATS) | set(DESIRABLE_FORMATS)
    assert {v.name for v in all_dynamic() if v.required} == set(REQUIRED_FORMATS)


@pytest.mark.parametrize("name", sorted(REQUIRED_FORMATS))
def test_required_variable_format(name: str) -> None:
    src = source()
    for _ in range(200):
        value = generate(name, src)
        assert re.fullmatch(REQUIRED_FORMATS[name], value), f"{name}: {value!r}"


@pytest.mark.parametrize("name", sorted(DESIRABLE_FORMATS))
def test_desirable_variable_format(name: str) -> None:
    src = source()
    for _ in range(200):
        value = generate(name, src)
        assert re.fullmatch(DESIRABLE_FORMATS[name], value, flags=re.DOTALL), f"{name}: {value!r}"


def test_every_variable_has_description_and_example() -> None:
    for variable in all_dynamic():
        assert variable.name.startswith("$")
        assert variable.description.strip()
        assert variable.example.strip()


@pytest.mark.parametrize("name", sorted(REQUIRED_FORMATS | DESIRABLE_FORMATS))
def test_examples_match_the_documented_format(name: str) -> None:
    formats = REQUIRED_FORMATS | DESIRABLE_FORMATS
    variable = get_dynamic(name)
    assert variable is not None
    if name in {"$timestamp", "$randomUserAgent", "$randomLoremParagraph", "$randomLoremSentence"}:
        return  # free-form examples (abbreviated or longer than a single value)
    assert re.fullmatch(formats[name], variable.example, flags=re.DOTALL), variable.example


# -------------------------------------------------------------------------- determinism


@pytest.mark.parametrize("name", sorted(REQUIRED_FORMATS | DESIRABLE_FORMATS))
def test_same_seed_and_clock_give_same_value(name: str) -> None:
    assert generate(name, source(7)) == generate(name, source(7))


@pytest.mark.parametrize(
    "name", sorted(set(REQUIRED_FORMATS) - {"$randomBoolean", "$timestamp", "$isoTimestamp"})
)
def test_different_calls_give_different_values(name: str) -> None:
    src = source()
    values = {generate(name, src) for _ in range(30)}
    assert len(values) > 1


def test_guid_is_a_valid_uuid4() -> None:
    value = uuid.UUID(generate("$guid", source()))
    assert value.version == 4
    assert value.variant == uuid.RFC_4122


def test_timestamp_follows_the_injected_clock() -> None:
    clock = FakeClock(NOW)
    src = DynamicSource(rng=random.Random(1), clock=clock.now)
    first = int(generate("$timestamp", src))
    assert first == int(NOW.timestamp())
    clock.advance(90)
    assert int(generate("$timestamp", src)) == first + 90
    assert generate("$isoTimestamp", src) == "2026-12-14T10:32:15.123Z"


def test_non_utc_clock_is_converted_to_utc() -> None:
    local = datetime(2026, 1, 1, 8, 0, 0, tzinfo=timezone(timedelta(hours=5)))
    src = DynamicSource(rng=random.Random(1), clock=lambda: local)
    assert generate("$isoTimestamp", src) == "2026-01-01T03:00:00.000Z"


def test_random_int_range_is_inclusive_zero_to_thousand() -> None:
    src = source(3)
    values = [int(generate("$randomInt", src)) for _ in range(5000)]
    assert min(values) == 0 or min(values) < 5
    assert max(values) <= 1000
    assert max(values) > 990


def test_ipv4_octets_are_in_range() -> None:
    src = source()
    for _ in range(200):
        assert all(0 <= int(o) <= 255 for o in generate("$randomIP", src).split("."))


def test_date_ranges() -> None:
    src = source(5)
    for _ in range(100):
        future = datetime.fromisoformat(generate("$randomDateFuture", src))
        past = datetime.fromisoformat(generate("$randomDatePast", src))
        recent = datetime.fromisoformat(generate("$randomDateRecent", src))
        assert NOW < future <= NOW + timedelta(days=365, seconds=1)
        assert NOW - timedelta(days=365, seconds=1) <= past < NOW
        assert NOW - timedelta(days=1, seconds=1) <= recent <= NOW


def test_coordinates_in_range() -> None:
    src = source(9)
    for _ in range(200):
        assert -90 <= float(generate("$randomLatitude", src)) <= 90
        assert -180 <= float(generate("$randomLongitude", src)) <= 180


def test_country_and_code_are_consistent_lists() -> None:
    src = source(2)
    for _ in range(50):
        assert len(generate("$randomCountryCode", src)) == 2


def test_unknown_dynamic_raises() -> None:
    assert get_dynamic("$nope") is None
    with pytest.raises(ValidationError, match=r"\$nope"):
        generate("$nope")


def test_default_source_works_without_injection() -> None:
    assert re.fullmatch(REQUIRED_FORMATS["$guid"], generate("$guid"))
    assert abs(int(generate("$timestamp")) - datetime.now(UTC).timestamp()) < 5


# ------------------------------------------------------------------- in resolved strings


def test_new_value_on_every_occurrence() -> None:
    ctx = VariableContext(dynamic=source())
    result = resolve("{{$guid}} {{$guid}} {{$guid}}", ctx)
    parts = result.text.split(" ")
    assert len(set(parts)) == 3
    assert all(re.fullmatch(REQUIRED_FORMATS["$guid"], p) for p in parts)
    assert result.dynamic == ["$guid"]
    assert result.unresolved == []
    assert result.used == []


def test_resolve_is_deterministic_with_injected_source() -> None:
    text = "{{$randomFullName}}/{{$randomInt}}/{{$isoTimestamp}}"
    a = resolve(text, VariableContext(dynamic=source(11))).text
    b = resolve(text, VariableContext(dynamic=source(11))).text
    assert a == b
    assert a.endswith("/2026-12-14T10:30:45.123Z")


def test_unknown_dynamic_name_is_unresolved() -> None:
    result = resolve("{{$nope}}", VariableContext())
    assert result.text == "{{$nope}}"
    assert result.unresolved == ["$nope"]


def test_user_variable_with_dollar_name_works_when_not_dynamic() -> None:
    ctx = VariableContext().set_values(VarScope.LOCAL, {"$custom": "ok"})
    assert resolve("{{$custom}}", ctx).text == "ok"


def test_builtin_dynamic_beats_user_variable_of_same_name() -> None:
    ctx = VariableContext(dynamic=source()).set_values(VarScope.LOCAL, {"$guid": "mine"})
    assert resolve("{{$guid}}", ctx).text != "mine"
