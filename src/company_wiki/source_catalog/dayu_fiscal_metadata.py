"""Fiscal evidence for CWP's Dayu SDK bridge; no request-derived facts."""

from __future__ import annotations

import calendar
from datetime import date
import re
import unicodedata
from typing import Any

from company_wiki.source_contract import normalize_identity_text

from .document_kinds import SEC_FISCAL_FORMS, SEC_QUARTERLY_FORMS


class FiscalMetadataError(ValueError):
    """Provider metadata cannot prove the requested fiscal identity."""

    error_code = "fiscal_period_unresolved"


def sec_period(report_date: str | None, fiscal_year_end: str | None, form: str) -> tuple[int, str]:
    """Infer a candidate label, subsequently required to match primary DEI.

    SEC submissions' reportDate is a calendar date, not a fiscal year. The
    closest quarterly end within eight days covers month-end and 52-week
    calendars. Annual forms must match Q4. This remains a candidate inference:
    DEI in the downloaded original confirms label/end/CIK before staging.
    """
    normalized = form.upper().removesuffix("/A")
    if normalized not in SEC_FISCAL_FORMS:
        raise FiscalMetadataError("SEC form has no supported fiscal-period evidence")
    try:
        actual = date.fromisoformat(report_date or "")
    except (ValueError, TypeError) as exc:
        raise FiscalMetadataError("SEC report date or fiscal year end is invalid") from exc
    if fiscal_year_end is None or fiscal_year_end == "":
        if normalized not in SEC_QUARTERLY_FORMS:
            # SEC submissions may omit fiscalYearEnd for foreign issuers. For
            # annual forms, reportDate still identifies the candidate FY label;
            # the downloaded primary DEI must confirm year, period, date and CIK
            # before the source is staged.
            return actual.year, "FY"
        raise FiscalMetadataError("SEC fiscal year end is missing or invalid")
    if not isinstance(fiscal_year_end, str) or not re.fullmatch(r"\d{4}", fiscal_year_end):
        raise FiscalMetadataError("SEC fiscal year end is missing or invalid")
    try:
        month, day = int(fiscal_year_end[:2]), int(fiscal_year_end[2:])
        date(2000, month, day)
    except (ValueError, TypeError) as exc:
        raise FiscalMetadataError("SEC report date or fiscal year end is invalid") from exc
    is_month_end = (month == 2 and day in (28, 29)) or (
        day == calendar.monthrange(2001, month)[1]
    )
    matches = []
    for year in range(actual.year - 1, actual.year + 2):
        for quarter in range(1, 5):
            index = year * 12 + month - 1 - (4 - quarter) * 3
            end_year, zero_month = divmod(index, 12)
            end_month = zero_month + 1
            last_day = calendar.monthrange(end_year, end_month)[1]
            expected_day = last_day if is_month_end else min(day, last_day)
            expected = date(end_year, end_month, expected_day)
            if abs((actual - expected).days) <= 8:
                if normalized in SEC_QUARTERLY_FORMS and quarter < 4:
                    matches.append((year, f"Q{quarter}"))
                elif normalized not in SEC_QUARTERLY_FORMS and quarter == 4:
                    matches.append((year, "FY"))
    if len(matches) != 1:
        raise FiscalMetadataError("SEC report date does not identify one fiscal period")
    return matches[0]


_HK_CROSS_YEAR_RE = re.compile(
    r"(?<!\d)(?<!\d[-/])(?P<y1>(?:19|20|21)\d{2})\s*年?\s*"
    r"(?:/|-|–|—|~|至|到|\bto\b)\s*"
    r"(?P<y2>(?:19|20|21)\d{2}|\d{2})(?!\d)(?![-/]\d)",
    re.IGNORECASE,
)


_HK_CJK_DIGITS = "零〇○◯一二三四五六七八九"
_HK_ZERO_LATIN_O_RE = re.compile(
    rf"(?<=[{_HK_CJK_DIGITS}\d])[Oo](?=[{_HK_CJK_DIGITS}\d])"
)
_HK_DIGIT_TRANSLATION = str.maketrans("零〇○◯一二三四五六七八九", "0000123456789")


def hk_title_year(
    title: str, sdk_year: int, *, filing_date: str | None = None,
) -> dict[str, Any]:
    text = unicodedata.normalize("NFKC", title)
    text = _HK_ZERO_LATIN_O_RE.sub("0", text)
    text = text.translate(_HK_DIGIT_TRANSLATION)
    years = {int(value) for value in re.findall(r"(?<!\d)(?:19|20|21)\d{2}(?!\d)", text)}
    spans = list(_HK_CROSS_YEAR_RE.finditer(text))
    if len(spans) == 1:
        y1 = int(spans[0].group("y1"))
        y2_raw = spans[0].group("y2")
        y2 = int(y2_raw) if len(y2_raw) == 4 else (y1 + 1 if int(y2_raw) == (y1 + 1) % 100 else -1)
        if y2 == y1 + 1 and years.issubset({y1, y2}) and sdk_year in {y1, y2}:
            return {
                "kind": "explicit_cross_year_title",
                "title": title,
                "year": y2,
                "span_start_year": y1,
                "span_end_year": y2,
                "sdk_year": sdk_year,
            }
    if years == {sdk_year}:
        return {"kind": "explicit_title_year", "title": title, "year": sdk_year}
    if (
        len(years) == 1
        and isinstance(filing_date, str)
        and len(filing_date) >= 4
        and filing_date[:4].isdigit()
    ):
        title_year = next(iter(years))
        filing_year = int(filing_date[:4])
        # When an HKEX title writes the fiscal year in Chinese numerals (e.g.
        # "二O二五年年報" / "二○二四年年報"), the upstream SDK falls back to
        # filing_date.year. An unambiguous prior-year title filed in sdk_year
        # proves the exact fiscal year without guessing.
        if sdk_year == filing_year and title_year == sdk_year - 1:
            return {
                "kind": "explicit_title_year",
                "title": title,
                "year": title_year,
                "sdk_year": sdk_year,
            }
    raise FiscalMetadataError("HK title does not prove one matching fiscal year")


def _inline_date(text: str, transform: str) -> str:
    """Closed subset of XBRL TR4/5 date transforms; never guess date order.

    https://www.xbrl.org/Specification/inlineXBRL-transformationRegistry/
    REC-2022-02-16/inlineXBRL-transformationRegistry-REC-2022-02-16.html
    Unsupported declared transforms remain an explicit extraction gap.
    """
    try:
        if not transform:
            return date.fromisoformat(text).isoformat()
        name = transform.split(":")[-1]
        months = {value.lower(): number for number in range(1, 13)
                  for value in (calendar.month_name[number], calendar.month_abbr[number])}
        month = "(" + "|".join(sorted(months, key=len, reverse=True)) + ")"
        day, year = r"([0-9]{1,2})", r"([0-9]{4}|[0-9]{1,2})"
        patterns = {
            "date-monthname-day-year-en": month + r"[^0-9]+" + day + r"[^0-9]+" + year,
            "datemonthdayyearen": month + r"[^0-9]+" + day + r"[^0-9]+" + year,
            "date-day-monthname-year-en": day + r"[^0-9]+" + month + r"[^0-9]+" + year,
        }
        match = re.fullmatch(patterns.get(name, r"(?!)"), text, re.IGNORECASE)
        if not match:
            raise ValueError("unsupported or invalid inline date")
        first, second, last = match.groups()
        m, d = (months[first.lower()], int(second)) if name in {"date-monthname-day-year-en", "datemonthdayyearen"} \
            else (months[second.lower()], int(first))
        y = int(last) + (2000 if len(last) < 4 else 0)
        return date(y, m, d).isoformat()
    except (ValueError, TypeError) as exc:
        raise FiscalMetadataError("SEC primary inline date cannot be normalized") from exc


def _sec_raw_observations(data: bytes):
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(data, "html.parser")
    fields = ("documentfiscalyearfocus", "documentfiscalperiodfocus",
              "documentperiodenddate", "entitycentralindexkey", "documenttype")
    observed: dict[str, set[str]] = {key: set() for key in fields}
    dates = []
    for tag in soup.find_all(True):
        if not str(tag.name).lower().startswith("ix:") or not tag.has_attr("name"):
            continue
        field = str(tag.get("name", "")).split(":")[-1].lower()
        if field not in observed:
            continue
        value = tag.get_text(" ", strip=True)
        if field == "documentperiodenddate":
            observation = {"text": value, "format": str(tag.get("format", ""))}
            if observation not in dates:
                dates.append(observation)
        if field == "entitycentralindexkey":
            if not re.fullmatch(r"[0-9]+", value):
                raise FiscalMetadataError("SEC primary has invalid CIK")
            value = str(int(value))
        observed[field].add(value)
    titles = {tag.get_text(" ", strip=True) for tag in soup.select("head title")}
    title = next(iter(titles)) if len(titles) == 1 else None
    if not title or len(title) > 2048:
        title = None
    return observed, dates, title, soup


def _normalize_sec_dates(dates):
    return [{**item, "normalized": _inline_date(item["text"], item["format"])}
            for item in dates]


def _sec_primary_observations(data: bytes):
    """Compatibility for the four-field SEC candidate validator."""
    observed, dates, _title, _soup = _sec_raw_observations(data)
    dates = _normalize_sec_dates(dates)
    observed["documentperiodenddate"] = {item["normalized"] for item in dates}
    return observed, dates


def extract_sec_scope(data: bytes) -> dict[str, Any]:
    """Actual issuer/year/period/form prove relevance before unrelated date parsing.

    Unreadable, missing or conflicting scope never proves absence. Cache year,
    filename, request labels and timestamps do not participate in this proof.
    """
    observed, dates, title, _soup = _sec_raw_observations(data)
    fields = set(observed) - {"documentperiodenddate"}
    if any(len(observed[key]) != 1 for key in fields):
        raise FiscalMetadataError("SEC primary DEI scope is missing or ambiguous")
    values = {key: next(iter(observed[key])) for key in fields}
    year = values["documentfiscalyearfocus"]
    period = values["documentfiscalperiodfocus"]
    form = re.sub(r"\s+", "", values["documenttype"]).upper()
    if not re.fullmatch(r"(?:19|20|21)\d{2}", year) or period not in {"Q1", "Q2", "Q3", "FY"} or form.removesuffix("/A") not in SEC_FISCAL_FORMS:
        raise FiscalMetadataError("SEC primary fiscal identity is unsupported")
    if (form.removesuffix("/A") in SEC_QUARTERLY_FORMS) != (period != "FY"):
        raise FiscalMetadataError("SEC primary form and period conflict")
    return {"kind":"primary_dei", "cik":values["entitycentralindexkey"],
            "fiscal_year":int(year), "fiscal_period":period, "form_type":form,
            "date_observations":dates, "title":title}


_COVER_FORM = re.compile(
    r"FORM\s+(?P<form>[A-Z0-9]+(?:-[A-Z0-9]+)+(?:/A)?)",
    re.IGNORECASE,
)
_REGISTRANT_CAPTIONS = frozenset({
    "exactnameofregistrantasspecifiedinitscharter",
    "translationofregistrantsnameintoenglish",
})
_COVER_BLOCKS = ("p", "div", "td", "center", "h1", "h2", "h3", "h4")
_FILING_SECTION = re.compile(
    r"^\s*(?:ITEM\s+[0-9]+(?:\.[0-9]+)?\b|PART\s+(?:[IVX]+|\d+)\b|EXHIBITS?\b|"
    r"(?:SIGNATURES?|FINANCIAL STATEMENTS|TABLE OF CONTENTS)\s*$)",
    re.IGNORECASE,
)


def _sec_cover_identity(soup, title):
    """Observe a standalone SEC form and the text explicitly labelled registrant."""
    if soup.body is None:
        return None, None
    lines = []
    for tag in soup.body.find_all(_COVER_BLOCKS):
        if tag.find(_COVER_BLOCKS) is None and (text := tag.get_text(" ", strip=True)):
            if _FILING_SECTION.search(text):
                break
            lines.append(text)
    captions = [
        index for index, line in enumerate(lines) if index > 0
        and normalize_identity_text(line) in _REGISTRANT_CAPTIONS
    ]
    if not captions:
        return None, None
    forms = {
        match["form"].upper() for line in lines[:captions[0]]
        if (match := _COVER_FORM.fullmatch(line))
    }
    if len(forms) != 1:
        return None, None
    cover_form = next(iter(forms))
    title_match = _COVER_FORM.fullmatch(title or "")
    if title_match is not None and title_match["form"].upper() != cover_form:
        return None, None
    registrants = {normalize_identity_text(lines[index - 1]) for index in captions}
    return cover_form, next(iter(registrants)) if len(registrants) == 1 else None


_MONTH_MAP = {
    value.lower(): number
    for number in range(1, 13)
    for value in (calendar.month_name[number], calendar.month_abbr[number])
}
_MONTH_PATTERN = "|".join(sorted(_MONTH_MAP, key=len, reverse=True))
_COVER_ANNUAL_END = re.compile(
    rf"for\s+the\s+(?:fiscal\s+year|transition\s+period\s+from\s+.+?\s+to)\s+ended?\s+"
    rf"(?P<month>{_MONTH_PATTERN})\.?\s+(?P<day>[0-9]{{1,2}})\s*,\s*(?P<year>(?:19|20|21)\d{{2}})\b",
    re.IGNORECASE,
)
_COVER_QUARTER_END = re.compile(
    rf"for\s+the\s+quarterly\s+period\s+ended\s+"
    rf"(?P<month>{_MONTH_PATTERN})\.?\s+(?P<day>[0-9]{{1,2}})\s*,\s*(?P<year>(?:19|20|21)\d{{2}})\b",
    re.IGNORECASE,
)


def _sec_cover_fiscal_period(soup, form: str) -> tuple[int | None, str | None, str | None]:
    """Observe explicit period-end statements from a pure-HTML SEC cover page."""
    if soup.body is None:
        return None, None, None
    lines = []
    for tag in soup.body.find_all(_COVER_BLOCKS):
        if tag.find(_COVER_BLOCKS) is None and (text := tag.get_text(" ", strip=True)):
            if _FILING_SECTION.search(text):
                break
            lines.append(text)
    cover_text = " ".join(lines)
    base_form = form.upper().removesuffix("/A")
    pattern = _COVER_QUARTER_END if base_form in SEC_QUARTERLY_FORMS else _COVER_ANNUAL_END
    matches = list(pattern.finditer(cover_text))
    if len(matches) != 1:
        return None, None, None
    match = matches[0]
    month = _MONTH_MAP.get(match.group("month").lower())
    if month is None:
        return None, None, None
    try:
        end_date = date(int(match.group("year")), month, int(match.group("day")))
    except ValueError:
        return None, None, None
    period = "FY" if base_form not in SEC_QUARTERLY_FORMS else f"Q{(month - 1) // 3 + 1}"
    return end_date.year, period, end_date.isoformat()


def extract_sec_filing_identity(
    data: bytes, *, verified_issuer_name: str, registered_archive_cik: str | None,
) -> dict[str, Any]:
    """Observe a source-bound issuer and form without imposing periodic fields."""
    observed, dates, title, soup = _sec_raw_observations(data)
    forms = {re.sub(r"\s+", "", raw).upper() for raw in observed["documenttype"]}
    ciks = observed["entitycentralindexkey"]
    cover_form, registrant = _sec_cover_identity(soup, title)
    if cover_form is not None and forms and cover_form not in forms:
        raise FiscalMetadataError("SEC form conflicts with the original cover")
    form_from_cover = not forms and cover_form is not None
    if form_from_cover and cover_form is not None:
        forms.add(cover_form)
    issuer_from_cover = (
        not ciks and cover_form in forms and registered_archive_cik is not None
        and registrant == normalize_identity_text(verified_issuer_name)
    )
    if issuer_from_cover and registered_archive_cik is not None:
        ciks.add(registered_archive_cik)
    if len(forms) != 1 or len(ciks) != 1:
        raise FiscalMetadataError("SEC form or issuer is missing or ambiguous")
    form = next(iter(forms))
    if not re.fullmatch(r"[A-Z0-9]+(?:[- ][A-Z0-9]+)*(?:/A)?", form):
        raise FiscalMetadataError("SEC form is invalid")
    years = observed["documentfiscalyearfocus"]
    periods = observed["documentfiscalperiodfocus"]
    year = next(iter(years)) if len(years) == 1 else ""
    period = next(iter(periods)) if len(periods) == 1 else None
    fiscal_year = int(year) if re.fullmatch(r"(?:19|20|21)\d{2}", year) else None
    fiscal_period = period if period in {"Q1", "Q2", "Q3", "FY"} else None
    cover_end = None
    if issuer_from_cover and (fiscal_year is None or fiscal_period is None or not dates):
        c_year, c_period, c_end = _sec_cover_fiscal_period(soup, form)
        if fiscal_year is None:
            fiscal_year = c_year
        if fiscal_period is None:
            fiscal_period = c_period
        if c_end is not None and not dates:
            cover_end = c_end
            dates = [{"text": c_end, "format": "", "normalized": c_end}]
    return {
        "kind": "primary_cover" if issuer_from_cover else "primary_dei",
        "cik": next(iter(ciks)),
        "form_type": form,
        "issuer_from_cover": issuer_from_cover,
        "form_from_cover": form_from_cover,
        "fiscal_year": fiscal_year,
        "fiscal_period": fiscal_period,
        "date_observations": dates,
        **({"report_date": cover_end} if cover_end is not None else {}),
        "title": title,
    }


_PERIODIC_FORM_TOKEN = re.compile(r"10[-\s]?[KQ]|20[-\s]?F|40[-\s]?F|ANNUAL|QUARTERLY", re.IGNORECASE)


def looks_periodic_sec_form(*labels: str | None) -> bool:
    """Any periodic-looking form label (garbled, variant or legacy) is never non-periodic."""
    return any(label and _PERIODIC_FORM_TOKEN.search(label) for label in labels)


def extract_sec_xml_submission_identity(data: bytes) -> dict[str, Any]:
    """Observe a non-periodic SEC EDGAR XML submission's issuer CIK and form.

    Accepts only official EDGAR XML submission envelopes (``edgarSubmission``
    under ``http://www.sec.gov/edgar/...`` or ``ownershipDocument`` for Forms
    3/4/5) with unambiguous submission type and numeric issuer CIK. Never
    invents fiscal scope or accepts fiscal forms from XML.
    """
    import xml.etree.ElementTree as ET

    # EDGAR submission XML never needs a DTD; refuse entity-expansion constructs.
    # It is also always ASCII-compatible: UTF-16/32 payloads (NUL-interleaved)
    # could hide a DTD from the byte search below, so they are refused.
    if b"\x00" in data[:256] or data[:2] in (b"\xff\xfe", b"\xfe\xff") or data[:4] in (
        b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff",
    ):
        raise FiscalMetadataError("SEC XML submission must be ASCII-compatible")
    head = data[:65536].upper()
    if b"<!DOCTYPE" in head or b"<!ENTITY" in head or b"<!DOCTYPE" in data.upper():
        raise FiscalMetadataError("SEC XML submission must not declare a DTD")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise FiscalMetadataError("SEC XML submission is unreadable") from exc

    def _local_name(tag: str) -> str:
        return tag.rsplit("}", 1)[-1] if "}" in tag else tag

    def _namespace(tag: str) -> str:
        return tag[1:].split("}", 1)[0] if tag.startswith("{") and "}" in tag else ""

    root_local = _local_name(root.tag)
    root_ns = _namespace(root.tag)

    forms: set[str] = set()
    ciks: set[str] = set()
    if root_local == "edgarSubmission" and re.fullmatch(r"http://www\.sec\.gov/edgar/[A-Za-z0-9_]+", root_ns):
        for header in root:
            if _local_name(header.tag) == "headerData":
                for child in header:
                    if _local_name(child.tag) == "submissionType" and child.text:
                        text = " ".join(child.text.split()).upper()
                        if text:
                            forms.add(text)
        for element in root.iter():
            if _local_name(element.tag) == "issuerInfo":
                for child in element:
                    if _local_name(child.tag).casefold() == "issuercik" and child.text:
                        raw_cik = child.text.strip()
                        if not re.fullmatch(r"[0-9]+", raw_cik):
                            raise FiscalMetadataError("SEC XML submission has invalid issuer CIK")
                        ciks.add(str(int(raw_cik)))
    elif root_local == "ownershipDocument":
        for child in root:
            name = _local_name(child.tag)
            if name == "documentType" and child.text:
                text = " ".join(child.text.split()).upper()
                if text:
                    forms.add(text)
            elif name == "issuer":
                for sub in child:
                    if _local_name(sub.tag).casefold() == "issuercik" and sub.text:
                        raw_cik = sub.text.strip()
                        if not re.fullmatch(r"[0-9]+", raw_cik):
                            raise FiscalMetadataError("SEC XML submission has invalid issuer CIK")
                        ciks.add(str(int(raw_cik)))
    else:
        raise FiscalMetadataError("SEC XML root is not a recognized EDGAR submission")

    if len(forms) != 1 or len(ciks) != 1:
        raise FiscalMetadataError("SEC XML form or issuer is missing or ambiguous")
    form = next(iter(forms))
    if (
        not re.fullmatch(r"[A-Z0-9]+(?:[- ][A-Z0-9]+)*(?:/A)?", form)
        or form.removesuffix("/A") in SEC_FISCAL_FORMS
        or looks_periodic_sec_form(form)
    ):
        raise FiscalMetadataError("SEC XML form is invalid or unexpected")
    return {
        "kind": "primary_xml",
        "cik": next(iter(ciks)),
        "form_type": form,
        "issuer_from_cover": False,
        "form_from_cover": False,
        "fiscal_year": None,
        "fiscal_period": None,
        "date_observations": [],
        "title": None,
    }


def complete_sec_primary(scope: dict[str, Any]) -> dict[str, Any]:
    dates = _normalize_sec_dates(scope["date_observations"])
    ends = {item["normalized"] for item in dates}
    if len(ends) != 1:
        raise FiscalMetadataError("SEC primary period end is missing or ambiguous")
    return {**scope, "report_date":next(iter(ends)), "date_observations":dates}


def extract_sec_primary(data: bytes) -> dict[str, Any]:
    """Extract unambiguous source facts; request labels are never inputs."""
    return complete_sec_primary(extract_sec_scope(data))


def verify_sec_primary(
    data: bytes, *, cik: str, year: int, period: str, report_date: str,
) -> dict[str, Any]:
    """Require unambiguous DEI values in the actual HTML primary document."""
    observed, dates = _sec_primary_observations(data)
    fields = {"documentfiscalyearfocus":str(year), "documentfiscalperiodfocus":period,
              "documentperiodenddate":report_date, "entitycentralindexkey":str(int(cik))}
    if any(observed[key] != {expected} for key, expected in fields.items()):
        raise FiscalMetadataError("SEC primary DEI conflicts with candidate or is missing")
    return {"kind":"primary_dei", "cik":fields["entitycentralindexkey"],
            "fiscal_year":year, "fiscal_period":period, "report_date":report_date,
            "date_observations":dates}
