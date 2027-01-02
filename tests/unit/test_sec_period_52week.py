"""Regression tests for SEC 52/53-week fiscal-period inference."""

from __future__ import annotations

import pytest

from company_wiki.source_catalog.dayu_fiscal_metadata import FiscalMetadataError, sec_period


@pytest.mark.parametrize(
    ("report_date", "fiscal_year_end", "form", "expected"),
    [
        # Deere & Co (52/53-week fiscal year ending Sunday nearest Oct 31 -> SEC fiscalYearEnd="1101")
        ("2026-11-01", "1101", "10-K", (2026, "FY")),
        ("2025-11-02", "1101", "10-K", (2025, "FY")),
        ("2024-10-27", "1101", "10-K", (2024, "FY")),
        ("2026-02-01", "1101", "10-Q", (2026, "Q1")),
        ("2026-05-03", "1101", "10-Q", (2026, "Q2")),
        ("2026-08-02", "1101", "10-Q", (2026, "Q3")),
        # NVIDIA / non-month-end 52-week fiscal year ending late January ("0126")
        ("2026-01-25", "0126", "10-K", (2026, "FY")),
        ("2025-01-26", "0126", "10-K", (2025, "FY")),
        ("2025-10-26", "0126", "10-Q", (2026, "Q3")),
        # Standard month-end issuers stay exact (including Feb 28/29 and Sep 30)
        ("2025-12-31", "1231", "10-K", (2025, "FY")),
        ("2026-09-30", "1231", "10-Q", (2026, "Q3")),
        ("2026-09-30", "0930", "10-K", (2026, "FY")),
        ("2026-03-31", "0930", "10-Q", (2026, "Q2")),
        ("2024-02-29", "0228", "10-K", (2024, "FY")),
    ],
)
def test_sec_period_handles_month_end_and_52_week_boundaries(
    report_date: str,
    fiscal_year_end: str,
    form: str,
    expected: tuple[int, str],
) -> None:
    assert sec_period(report_date, fiscal_year_end, form) == expected


def test_sec_period_still_rejects_ambiguous_or_off_calendar_dates() -> None:
    with pytest.raises(FiscalMetadataError):
        sec_period("2026-06-15", "1101", "10-K")
    with pytest.raises(FiscalMetadataError):
        sec_period("2026-11-01", "1101", "10-Q")
