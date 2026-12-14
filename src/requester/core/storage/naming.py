"""File names of workspace entities: ``<slug>--<short id>.json`` (docs/DATA_MODEL.md section 3)."""

import re
import unicodedata
from collections.abc import Iterator

__all__ = ["candidate_names", "slugify"]

_MAX_SLUG = 50
_ID_PREFIX_LENGTHS = (8, 12, 16, 24, 32)
_NON_WORD = re.compile(r"[\W_]+")
_NON_ALNUM = re.compile(r"[^0-9A-Za-z]")


def slugify(name: str) -> str:
    """Lower-case file-system-safe slug of ``name`` (Unicode letters are kept)."""
    text = unicodedata.normalize("NFKC", name).casefold()
    slug = _NON_WORD.sub("-", text).strip("-")[:_MAX_SLUG].strip("-")
    return slug or "untitled"


def candidate_names(name: str, entity_id: str) -> Iterator[str]:
    """File names for an entity, preferred first.

    The short id is the first 8 characters of the id; longer prefixes are offered for the
    (rare) case that two entities with the same slug share the first 8 characters.
    """
    slug = slugify(name)
    clean = _NON_ALNUM.sub("", entity_id) or "0"
    seen: set[str] = set()
    for length in (*_ID_PREFIX_LENGTHS, len(clean)):
        prefix = clean[: max(length, 1)]
        if prefix in seen:
            continue
        seen.add(prefix)
        yield f"{slug}--{prefix}.json"
