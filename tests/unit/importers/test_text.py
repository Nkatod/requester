"""Replacement of lone surrogates in imported JSON."""

from typing import Any

from requester.core.importers import ImportReport
from requester.core.importers._text import replace_surrogates


def test_clean_data_is_returned_as_is() -> None:
    data: Any = {"a": ["b", {"c": 1}], "d": "\U0001f600"}
    report = ImportReport()
    assert replace_surrogates(data, report) is data
    assert report.warning_count == 0


def test_surrogates_are_replaced_in_a_copy_and_located() -> None:
    data: Any = {"a": ["ok", "x\ud800"], "k\udc00": {"deep": "\ud83d"}, "n": 1, "z": None}
    report = ImportReport()
    cleaned = replace_surrogates(data, report)
    assert cleaned == {"a": ["ok", "x�"], "k�": {"deep": "�"}, "n": 1, "z": None}
    assert data["a"][1] == "x\ud800"  # the input is untouched
    assert sorted(i.location for i in report.warnings) == sorted(["<root>", "a[1]", "k\ufffd.deep"])
    assert report.warning_count == 3


def test_deep_structures_do_not_recurse() -> None:
    node: Any = "\ud800"
    for _ in range(5000):
        node = [node]
    report = ImportReport()
    cleaned = replace_surrogates(node, report)
    while isinstance(cleaned, list):
        cleaned = cleaned[0]
    assert cleaned == "�" and report.warning_count == 1


def test_top_level_string() -> None:
    report = ImportReport()
    assert replace_surrogates("a\ud800", report) == "a�"
    assert report.warnings[0].location == "<root>"
