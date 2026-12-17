"""``ImportReport``: counters, issue caps and the summary."""

from requester.core.importers import MAX_REPORT_ISSUES, ImportCode, ImportReport


def test_fresh_report_is_ok_and_empty() -> None:
    report = ImportReport()
    assert report.ok and report.warning_count == 0 and report.codes() == set()
    assert report.summary().splitlines() == ["Nothing was imported", "Warnings: 0, errors: 0"]


def test_warnings_and_errors() -> None:
    report = ImportReport()
    report.warn(ImportCode.GRAPHQL_BODY, "GraphQL body converted", "A / B")
    report.error(ImportCode.OTHER, "Item skipped")
    assert not report.ok
    assert report.codes() == {"graphql_body", "other"}
    assert str(report.warnings[0]) == "GraphQL body converted (A / B)"
    assert str(report.errors[0]) == "Item skipped"


def test_issue_cap() -> None:
    report = ImportReport()
    for _ in range(MAX_REPORT_ISSUES + 3):
        report.warn("w", "m")
        report.error("e", "m")
    assert len(report.warnings) == len(report.errors) == MAX_REPORT_ISSUES
    assert report.warning_count == report.error_count == MAX_REPORT_ISSUES + 3


def test_summary_lists_only_non_zero_counters() -> None:
    report = ImportReport()
    report.counts.environments = 1
    report.counts.variables = 4
    report.counts.secret_variables = 1
    report.warn("w", "m")
    assert report.summary().splitlines() == [
        "Imported 1 environments",
        "Imported 4 variables",
        "Imported 1 secret variables",
        "Warnings: 1, errors: 0",
    ]
