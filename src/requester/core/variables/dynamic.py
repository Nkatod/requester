"""Dynamic variables ``{{$name}}`` (docs/DATA_MODEL.md section 4.3).

Every dynamic variable is a function ``(DynamicSource) -> str`` registered together with a
description and an example (used by autocompletion). All randomness goes through
``DynamicSource.rng`` and all time through ``DynamicSource.clock``, so tests can make the output
deterministic (``random.Random(1)``, a fake clock).

The generators are *not* cryptographically secure (``$randomPassword`` included): they produce
test data, nothing more.
"""

import random
import string
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from ..errors import ValidationError
from ._dictionaries import pairs, strings

__all__ = [
    "DynamicSource",
    "DynamicVariable",
    "all_dynamic",
    "generate",
    "get_dynamic",
]

_ALNUM = string.ascii_letters + string.digits
_HEX = "0123456789abcdef"


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(slots=True)
class DynamicSource:
    """Sources of randomness and time for dynamic variables.

    ``rng`` defaults to a freshly seeded ``random.Random``; ``clock`` returns an aware
    datetime (UTC by default). Both can be replaced for deterministic tests.
    """

    rng: random.Random = field(default_factory=random.Random)
    clock: Callable[[], datetime] = _utc_now

    def now(self) -> datetime:
        """Current time as an aware UTC datetime."""
        return self.clock().astimezone(UTC)

    def pick[T](self, items: Sequence[T]) -> T:
        """Pick a random item of a non-empty sequence."""
        return self.rng.choice(items)


type Generator = Callable[[DynamicSource], str]


@dataclass(slots=True, frozen=True)
class DynamicVariable:
    """A registered dynamic variable: name (with ``$``), description, example and generator."""

    name: str
    description: str
    example: str
    generate: Generator
    required: bool = True


_REGISTRY: dict[str, DynamicVariable] = {}


def _register(
    name: str, description: str, example: str, *, required: bool = True
) -> Callable[[Generator], Generator]:
    def decorator(func: Generator) -> Generator:
        if name in _REGISTRY:
            raise ValueError(f"duplicate dynamic variable {name}")
        _REGISTRY[name] = DynamicVariable(name, description, example, func, required)
        return func

    return decorator


def _alias(name: str, target: str, *, required: bool = True) -> None:
    base = _REGISTRY[target]
    _REGISTRY[name] = DynamicVariable(name, base.description, base.example, base.generate, required)


def get_dynamic(name: str) -> DynamicVariable | None:
    """Return the dynamic variable registered under ``name`` (with the leading ``$``)."""
    return _REGISTRY.get(name)


def all_dynamic() -> list[DynamicVariable]:
    """All dynamic variables sorted by name."""
    return sorted(_REGISTRY.values(), key=lambda v: v.name)


def generate(name: str, source: DynamicSource | None = None) -> str:
    """Generate a new value of the dynamic variable ``name``.

    Raises ``ValidationError`` for an unknown name.
    """
    variable = _REGISTRY.get(name)
    if variable is None:
        raise ValidationError(f"Unknown dynamic variable: {name}")
    return variable.generate(source or DynamicSource())


# ------------------------------------------------------------------------------ helpers


def _word(src: DynamicSource) -> str:
    return src.pick(strings("words.json", "words"))


def _first_name(src: DynamicSource) -> str:
    return src.pick(strings("names.json", "first_names"))


def _last_name(src: DynamicSource) -> str:
    return src.pick(strings("names.json", "last_names"))


def _tld(src: DynamicSource) -> str:
    return src.pick(strings("tech.json", "tlds"))


def _lorem_words(src: DynamicSource, count: int) -> list[str]:
    words = strings("lorem.json", "words")
    return [src.pick(words) for _ in range(count)]


def _sentence(src: DynamicSource) -> str:
    text = " ".join(_lorem_words(src, src.rng.randint(6, 12)))
    return text[0].upper() + text[1:] + "."


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def _random_offset(src: DynamicSource, *, min_seconds: int, max_seconds: int) -> timedelta:
    return timedelta(seconds=src.rng.randint(min_seconds, max_seconds))


# ------------------------------------------------------------------------------ required


@_register("$guid", "A random UUID v4", "611c2e81-2ccb-42d8-9ddc-2d0bfa65c1b4")
def _guid(src: DynamicSource) -> str:
    return str(uuid.UUID(int=src.rng.getrandbits(128), version=4))


_alias("$randomUUID", "$guid")


@_register("$timestamp", "The current Unix timestamp in seconds", "1735689600")
def _timestamp(src: DynamicSource) -> str:
    return str(int(src.now().timestamp()))


@_register(
    "$isoTimestamp", "The current time in ISO 8601 (UTC, milliseconds)", "2026-01-01T12:30:45.123Z"
)
def _iso_timestamp(src: DynamicSource) -> str:
    return _iso(src.now())


@_register("$randomInt", "A random integer from 0 to 1000", "427")
def _random_int(src: DynamicSource) -> str:
    return str(src.rng.randint(0, 1000))


@_register("$randomBoolean", "A random boolean: true or false", "true")
def _random_boolean(src: DynamicSource) -> str:
    return "true" if src.rng.random() < 0.5 else "false"


@_register("$randomAlphaNumeric", "A random letter or digit (one character)", "k")
def _random_alnum(src: DynamicSource) -> str:
    return src.pick(_ALNUM)


@_register("$randomHexadecimal", "A random hexadecimal digit (one character)", "c")
def _random_hex(src: DynamicSource) -> str:
    return src.pick(_HEX)


@_register("$randomIP", "A random IPv4 address", "192.0.2.146")
def _random_ip(src: DynamicSource) -> str:
    return ".".join(str(src.rng.randint(0, 255)) for _ in range(4))


@_register("$randomIPV6", "A random IPv6 address", "7e86:8f6e:3a11:90d4:5b2c:1f08:ad34:c217")
def _random_ipv6(src: DynamicSource) -> str:
    return ":".join(f"{src.rng.getrandbits(16):04x}" for _ in range(8))


@_register("$randomEmail", "A random e-mail address", "jane.smith42@gmail.com")
def _random_email(src: DynamicSource) -> str:
    provider = src.pick(strings("tech.json", "email_providers"))
    local = f"{_first_name(src)}.{_last_name(src)}{src.rng.randint(1, 99)}".lower()
    return f"{local}@{provider}"


@_register("$randomFirstName", "A random first name", "Eleanor")
def _random_first_name(src: DynamicSource) -> str:
    return _first_name(src)


@_register("$randomLastName", "A random last name", "Hughes")
def _random_last_name(src: DynamicSource) -> str:
    return _last_name(src)


@_register("$randomFullName", "A random full name", "Eleanor Hughes")
def _random_full_name(src: DynamicSource) -> str:
    return f"{_first_name(src)} {_last_name(src)}"


@_register("$randomUserName", "A random user name", "Eleanor.Hughes37")
def _random_user_name(src: DynamicSource) -> str:
    separator = src.pick((".", "_"))
    return f"{_first_name(src)}{separator}{_last_name(src)}{src.rng.randint(1, 99)}"


@_register("$randomPhoneNumber", "A random phone number (###-###-####)", "946-807-6552")
def _random_phone(src: DynamicSource) -> str:
    def digits(count: int) -> str:
        return "".join(src.pick(string.digits) for _ in range(count))

    return f"{digits(3)}-{digits(3)}-{digits(4)}"


@_register("$randomUrl", "A random URL", "https://amber-falcon.io")
def _random_url(src: DynamicSource) -> str:
    return f"{src.pick(strings('words.json', 'protocols'))}://{_word(src)}-{_word(src)}.{_tld(src)}"


@_register("$randomWord", "A random word", "harbor")
def _random_word(src: DynamicSource) -> str:
    return _word(src)


@_register(
    "$randomLoremSentence", "A random sentence of lorem ipsum", "Lorem ipsum dolor sit amet elit."
)
def _random_lorem_sentence(src: DynamicSource) -> str:
    return _sentence(src)


@_register("$randomColor", "A random color name", "azure")
def _random_color(src: DynamicSource) -> str:
    return src.pick(strings("words.json", "colors"))


# ----------------------------------------------------------------------------- desirable


@_register("$randomMACAddress", "A random MAC address", "3a:7f:09:c2:5e:b1", required=False)
def _random_mac(src: DynamicSource) -> str:
    return ":".join(f"{src.rng.getrandbits(8):02x}" for _ in range(6))


@_register("$randomPassword", "A random 15-character password", "x9Kq2mBvT7rLw4c", required=False)
def _random_password(src: DynamicSource) -> str:
    return "".join(src.pick(_ALNUM) for _ in range(15))


@_register("$randomLocale", "A random locale code", "en-GB", required=False)
def _random_locale(src: DynamicSource) -> str:
    return src.pick(strings("tech.json", "locales"))


@_register(
    "$randomUserAgent",
    "A random browser User-Agent",
    "Mozilla/5.0 (X11; Linux x86_64)",
    required=False,
)
def _random_user_agent(src: DynamicSource) -> str:
    return src.pick(strings("tech.json", "user_agents"))


@_register("$randomSemver", "A random semantic version", "3.14.2", required=False)
def _random_semver(src: DynamicSource) -> str:
    return f"{src.rng.randint(0, 9)}.{src.rng.randint(0, 20)}.{src.rng.randint(0, 20)}"


@_register("$randomNamePrefix", "A random name prefix", "Dr.", required=False)
def _random_name_prefix(src: DynamicSource) -> str:
    return src.pick(strings("names.json", "name_prefixes"))


@_register("$randomNameSuffix", "A random name suffix", "Jr.", required=False)
def _random_name_suffix(src: DynamicSource) -> str:
    return src.pick(strings("names.json", "name_suffixes"))


@_register(
    "$randomExampleEmail",
    "A random e-mail address on an example domain",
    "jane.smith@example.org",
    required=False,
)
def _random_example_email(src: DynamicSource) -> str:
    domain = src.pick(strings("tech.json", "example_domains"))
    return f"{_first_name(src)}.{_last_name(src)}@{domain}".lower()


@_register("$randomCity", "A random city name", "Lisbon", required=False)
def _random_city(src: DynamicSource) -> str:
    return src.pick(strings("places.json", "cities"))


@_register("$randomStreetName", "A random street name", "Maple Avenue", required=False)
def _random_street_name(src: DynamicSource) -> str:
    name = src.pick(strings("places.json", "street_names"))
    return f"{name} {src.pick(strings('places.json', 'street_suffixes'))}"


@_register("$randomStreetAddress", "A random street address", "742 Maple Avenue", required=False)
def _random_street_address(src: DynamicSource) -> str:
    return f"{src.rng.randint(1, 9999)} {_random_street_name(src)}"


@_register("$randomCountry", "A random country name", "Norway", required=False)
def _random_country(src: DynamicSource) -> str:
    return src.pick(pairs("places.json", "countries"))[0]


@_register("$randomCountryCode", "A random ISO 3166-1 alpha-2 country code", "NO", required=False)
def _random_country_code(src: DynamicSource) -> str:
    return src.pick(pairs("places.json", "countries"))[1]


@_register("$randomLatitude", "A random latitude (-90 to 90)", "-43.2871", required=False)
def _random_latitude(src: DynamicSource) -> str:
    return f"{src.rng.uniform(-90, 90):.4f}"


@_register("$randomLongitude", "A random longitude (-180 to 180)", "121.0534", required=False)
def _random_longitude(src: DynamicSource) -> str:
    return f"{src.rng.uniform(-180, 180):.4f}"


@_register("$randomHexColor", "A random color in #rrggbb form", "#4a90d9", required=False)
def _random_hex_color(src: DynamicSource) -> str:
    return "#" + "".join(src.pick(_HEX) for _ in range(6))


@_register("$randomDomainWord", "A random domain label", "amber-falcon", required=False)
def _random_domain_word(src: DynamicSource) -> str:
    return f"{_word(src)}-{_word(src)}"


@_register("$randomDomainName", "A random domain name", "amber-falcon.io", required=False)
def _random_domain_name(src: DynamicSource) -> str:
    return f"{_random_domain_word(src)}.{_tld(src)}"


@_register("$randomWords", "Two to four random words", "harbor silver comet", required=False)
def _random_words(src: DynamicSource) -> str:
    return " ".join(_word(src) for _ in range(src.rng.randint(2, 4)))


@_register("$randomLoremWord", "A random lorem ipsum word", "dolore", required=False)
def _random_lorem_word(src: DynamicSource) -> str:
    return _lorem_words(src, 1)[0]


@_register(
    "$randomLoremParagraph",
    "A random paragraph of lorem ipsum (3 to 6 sentences)",
    "Lorem ipsum dolor sit amet elit. Sed do eiusmod tempor.",
    required=False,
)
def _random_lorem_paragraph(src: DynamicSource) -> str:
    return " ".join(_sentence(src) for _ in range(src.rng.randint(3, 6)))


_DAY = 86_400


@_register(
    "$randomDateFuture",
    "A random date within the next year (ISO 8601, UTC)",
    "2027-03-14T08:21:05.417Z",
    required=False,
)
def _random_date_future(src: DynamicSource) -> str:
    return _iso(src.now() + _random_offset(src, min_seconds=1, max_seconds=365 * _DAY))


@_register(
    "$randomDatePast",
    "A random date within the past year (ISO 8601, UTC)",
    "2026-03-14T08:21:05.417Z",
    required=False,
)
def _random_date_past(src: DynamicSource) -> str:
    return _iso(src.now() - _random_offset(src, min_seconds=1, max_seconds=365 * _DAY))


@_register(
    "$randomDateRecent",
    "A random date within the past day (ISO 8601, UTC)",
    "2026-12-13T21:05:44.902Z",
    required=False,
)
def _random_date_recent(src: DynamicSource) -> str:
    return _iso(src.now() - _random_offset(src, min_seconds=0, max_seconds=_DAY))


@_register("$randomPrice", "A random price from 0.00 to 1000.00", "649.30", required=False)
def _random_price(src: DynamicSource) -> str:
    return f"{src.rng.randint(0, 100_000) / 100:.2f}"


@_register("$randomCurrencyCode", "A random ISO 4217 currency code", "EUR", required=False)
def _random_currency_code(src: DynamicSource) -> str:
    return src.pick(strings("tech.json", "currency_codes"))


@_register("$randomJobTitle", "A random job title", "Data Engineer", required=False)
def _random_job_title(src: DynamicSource) -> str:
    return src.pick(strings("names.json", "job_titles"))


@_register("$randomCompanyName", "A random company name", "Hughes and Sons", required=False)
def _random_company_name(src: DynamicSource) -> str:
    suffix = src.pick(strings("names.json", "company_suffixes"))
    if suffix == "and Sons":
        return f"{_last_name(src)} and Sons"
    return f"{_last_name(src)} {suffix}"


@_register("$randomFileName", "A random file name with an extension", "harbor.json", required=False)
def _random_file_name(src: DynamicSource) -> str:
    return f"{_word(src)}.{src.pick(pairs('tech.json', 'file_types'))[0]}"


@_register("$randomFileExt", "A random file extension (without the dot)", "json", required=False)
def _random_file_ext(src: DynamicSource) -> str:
    return src.pick(pairs("tech.json", "file_types"))[0]


@_register("$randomMimeType", "A random MIME type", "application/json", required=False)
def _random_mime_type(src: DynamicSource) -> str:
    return src.pick(pairs("tech.json", "file_types"))[1]


@_register("$randomProtocol", "A random URL protocol: http or https", "https", required=False)
def _random_protocol(src: DynamicSource) -> str:
    return src.pick(strings("words.json", "protocols"))


@_register("$randomAbbreviation", "A random technical abbreviation", "API", required=False)
def _random_abbreviation(src: DynamicSource) -> str:
    return src.pick(strings("words.json", "abbreviations"))
