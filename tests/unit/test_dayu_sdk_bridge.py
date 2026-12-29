"""SDK routing and discovery stay metadata-only with fiscal provenance."""

import asyncio
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from company_wiki.source_catalog.resolver import SourceRequest


@pytest.fixture(scope="session")
def sdk_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


class FakeSEC:
    def __init__(self):
        self.original_calls = 0
        self.history_calls = []

    async def resolve_company(self, ticker):
        assert ticker == "FIXTURE"
        return "123", "Provider Company", "0000000123"

    async def fetch_submissions(self, cik):
        return {"cik": 123, "fiscalYearEnd": "0630", "filings": {
            "recent": {"name": "recent"},
            "files": [{"name": "history.json", "filingFrom": "2025-01-01", "filingTo": "2025-12-31"}],
        }}

    async def fetch_json(self, url):
        self.history_calls.append(url)
        return {"name": "history"}

    async def list_filing_files(self, cik, accession, primary, form, **flags):
        assert flags == {"include_xbrl": False, "include_exhibits": False, "include_http_metadata": False}
        return [SimpleNamespace(name=primary, source_url=f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{primary}",
                                remote_size=None, http_etag=None, http_last_modified=None)]

    async def fetch_file_bytes(self, url):
        self.original_calls += 1
        raise AssertionError("Discovery must not download originals")


def _collect(records, table, form_windows, end_date):
    assert form_windows["10-Q"].year <= 2025
    assert end_date.isoformat() == "2026-10-08"
    accession = "0000000123-25-000001" if table["name"] == "recent" else "0000000123-25-000002"
    records[accession] = SimpleNamespace(
        form_type="10-Q", filing_date="2025-10-25", report_date="2025-09-30",
        accession_number=accession, primary_document="original.htm",
    )


def test_sec_discovery_uses_sdk_and_correct_fiscal_year_without_original_download(sdk_loop):
    from company_wiki.source_catalog.dayu_sdk_bridge import discover_sec

    sdk = FakeSEC()
    request = SourceRequest(entity="Consumer Name", market="US", security_id="FIXTURE",
                            document_kind="quarterly_report", fiscal_year=2026, fiscal_period="Q1",
                            as_of_date="2026-10-08", allow_download=True)
    candidates = sdk_loop.run_until_complete(discover_sec(request, sdk, collect=_collect))
    assert len(candidates) == 1
    candidate = candidates[0]
    assert (candidate["fiscal_year"], candidate["fiscal_period"]) == (2026, "Q1")
    assert candidate["security_id"] == request.security_id
    assert candidate["sdk_company_profile"]["company_name"] == "Provider Company"
    assert candidate["sdk_company_profile"]["ticker"] == candidate["security_id"]
    assert candidate["fiscal_year_basis"]["report_date"] == "2025-09-30"
    assert sdk.original_calls == 0
    assert len(sdk.history_calls) == 1


def test_sec_enumeration_keeps_amendments_and_uses_only_submission_metadata(sdk_loop):
    from company_wiki.source_catalog.dayu_sdk_bridge import discover_sec

    class MetadataSEC(FakeSEC):
        async def fetch_submissions(self, cik):
            return {"cik": 123, "fiscalYearEnd": "0630", "filings": {
                "recent": {
                    "form": ["10-Q", "10-Q/A"],
                    "filingDate": ["2025-10-20", "2025-10-25"],
                    "accessionNumber": ["0000000123-25-000001", "0000000123-25-000002"],
                },
                "files": [{"name": "older.json", "filingFrom": "2020-01-01",
                           "filingTo": "2025-10-01"}],
            }}

        async def list_filing_files(self, *args, **kwargs):
            raise AssertionError("metadata enumeration must use the submissions manifest")

    def collect(records, table, form_windows, end_date):
        assert form_windows["10-Q"].isoformat() == "2025-10-15"
        for form, published, accession in zip(table["form"], table["filingDate"], table["accessionNumber"]):
            records[accession] = SimpleNamespace(
                form_type=form, filing_date=published, report_date="2025-09-30",
                accession_number=accession, primary_document="original.htm",
            )

    sdk = MetadataSEC()
    request = SourceRequest(entity="Consumer Name", market="US", security_id="FIXTURE",
                            document_kind="quarterly_report", as_of_date="2025-10-31")
    reasons = []
    values = sdk_loop.run_until_complete(discover_sec(
        request, sdk, collect=collect, since_date="2025-10-15", enumeration_reasons=reasons,
    ))
    assert [value["provider_document_id"] for value in values] == [
        "0000000123-25-000001", "0000000123-25-000002",
    ]
    assert [value["amended"] for value in values] == [False, True]
    assert all(value["fiscal_period"] == "Q1" and value["fiscal_year"] == 2026 for value in values)
    assert reasons == [] and sdk.history_calls == [] and sdk.original_calls == 0


def test_sec_annual_discovery_uses_report_date_year_when_sec_omits_fiscal_year_end(sdk_loop):
    from company_wiki.source_catalog.dayu_sdk_bridge import discover_sec

    class MissingFiscalYearEndSEC(FakeSEC):
        async def fetch_submissions(self, cik):
            return {"cik": 123, "filings": {
                "recent": {"name": "recent"}, "files": [],
            }}

    sdk = MissingFiscalYearEndSEC()
    request = SourceRequest(entity="Provider Company", market="US", security_id="FIXTURE",
                            document_kind="annual_report", form_type="20-F", fiscal_year=2025,
                            fiscal_period="FY", as_of_date="2026-10-08", allow_download=True)

    def collect(records, table, form_windows, end_date):
        assert set(form_windows) == {"20-F"}
        assert end_date.isoformat() == "2026-10-08"
        records["0000000123-25-000003"] = SimpleNamespace(
            form_type="20-F", filing_date="2025-06-26", report_date="2025-03-31",
            accession_number="0000000123-25-000003", primary_document="annual.htm",
        )

    candidates = sdk_loop.run_until_complete(discover_sec(request, sdk, collect=collect))
    assert len(candidates) == 1
    candidate = candidates[0]
    assert (candidate["fiscal_year"], candidate["fiscal_period"]) == (2025, "FY")
    assert candidate["fiscal_year_basis"]["kind"] == "annual_report_date_year_requires_primary_dei"
    assert candidate["fiscal_year_basis"]["fiscal_year_end"] is None
    assert sdk.original_calls == 0


@pytest.mark.parametrize("form", ["8-K", "8-K/A", "6-K"])
def test_unsupported_exhibit_or_ambiguous_period_request_is_explicit_before_sdk(sdk_loop, form):
    from company_wiki.source_catalog.dayu_sdk_bridge import discover_sec, DayuBridgeError

    sdk = FakeSEC()
    request = SourceRequest(entity="Consumer", market="US", security_id="FIXTURE",
                            document_kind="quarterly_report", form_type=form,
                            as_of_date="2026-10-08", allow_download=True)
    with pytest.raises(DayuBridgeError) as error:
        sdk_loop.run_until_complete(discover_sec(request, sdk, collect=_collect))
    assert error.value.error_code == "unsupported_sec_form"
    assert sdk.original_calls == 0


@dataclass
class HKCandidate:
    provider: str = "hkexnews"
    source_id: str = "HK-DOC-2025"
    source_url: str = "https://www1.hkexnews.hk/listedco/listconews/sehk/2026/doc.pdf"
    title: str = "2025年年度報告"
    language: str = "zh"
    filing_date: str = "2026-04-20"
    fiscal_year: int = 2025
    fiscal_period: str = "FY"
    amended: bool = False
    content_length: int | None = None
    etag: str | None = None
    last_modified: str | None = None


class FakeHK:
    def __init__(self, title="2025年年度報告"):
        self.title = title

    def resolve_company(self, query):
        assert query.normalized_ticker == "0700.HK"
        return SimpleNamespace(provider="hkexnews", company_id="HKEX:123", company_name="官方公司",
                               ticker=query.normalized_ticker)

    def list_report_candidates(self, query, profile):
        return (HKCandidate(title=self.title),)


def test_hk_provider_profile_and_title_year_remain_in_candidate():
    from company_wiki.source_catalog.dayu_sdk_bridge import discover_hk
    request = SourceRequest(entity="消费者别名", market="HK", security_id="0700.HK",
                            document_kind="annual_report", fiscal_year=2025,
                            as_of_date="2026-10-08", allow_download=True)
    values = discover_hk(request, FakeHK(), query_type=SimpleNamespace)
    assert values[0]["security_id"] == request.security_id
    assert values[0]["sdk_company_profile"]["company_name"] == "官方公司"
    assert values[0]["sdk_company_profile"]["ticker"] == values[0]["security_id"]
    assert values[0]["sdk_report_candidate"]["source_id"] == "HK-DOC-2025"
    assert values[0]["fiscal_year_basis"]["kind"] == "explicit_title_year"


def test_hk_missing_title_year_is_not_silently_assigned_the_requested_year():
    from company_wiki.source_catalog.dayu_sdk_bridge import discover_hk
    from company_wiki.source_catalog.dayu_fiscal_metadata import FiscalMetadataError
    request = SourceRequest(entity="消费者", market="HK", security_id="0700.HK",
                            document_kind="annual_report", fiscal_year=2025,
                            as_of_date="2026-10-08", allow_download=True)
    with pytest.raises(FiscalMetadataError):
        discover_hk(request, FakeHK(title="年度報告"), query_type=SimpleNamespace)


def test_hk_irrelevant_unresolved_candidate_does_not_block_requested_report():
    from company_wiki.source_catalog.dayu_sdk_bridge import discover_hk
    class MixedHK(FakeHK):
        def list_report_candidates(self, query, profile):
            return (HKCandidate(title="年度報告", fiscal_year=2024), HKCandidate())
    request = SourceRequest(entity="消费者", market="HK", security_id="0700.HK",
        document_kind="annual_report", fiscal_year=2025, as_of_date="2026-10-08", allow_download=True)
    values = discover_hk(request, MixedHK(), query_type=SimpleNamespace)
    assert len(values) == 1
    assert values[0]["fiscal_year"] == 2025


def test_hk_cross_year_annual_report_maps_to_ending_fiscal_year():
    """FG-39: HK 03-31 FY annual reports titled '2025/2026' map to ending FY2026."""
    from company_wiki.source_catalog.dayu_sdk_bridge import discover_hk

    class CrossYearHK(FakeHK):
        def list_report_candidates(self, query, profile):
            return (
                HKCandidate(
                    source_id="HK-DOC-2026",
                    title="二零二五年至二零二六年年度報告",
                    filing_date="2026-07-23",
                    fiscal_year=2025,
                ),
                HKCandidate(
                    source_id="HK-DOC-2025",
                    title="二零二四年至二零二五年年度報告",
                    filing_date="2025-07-24",
                    fiscal_year=2024,
                ),
            )

    req_2026 = SourceRequest(
        entity="津上机床中国", market="HK", security_id="0700.HK",
        document_kind="annual_report", fiscal_year=2026,
        as_of_date="2026-12-29", allow_download=True,
    )
    vals_2026 = discover_hk(req_2026, CrossYearHK(), query_type=SimpleNamespace)
    assert len(vals_2026) == 1
    assert vals_2026[0]["fiscal_year"] == 2026
    assert vals_2026[0]["provider_document_id"] == "HK-DOC-2026"
    assert vals_2026[0]["fiscal_year_basis"]["kind"] == "explicit_cross_year_title"
    assert vals_2026[0]["fiscal_year_basis"]["sdk_year"] == 2025

    req_2025 = SourceRequest(
        entity="津上机床中国", market="HK", security_id="0700.HK",
        document_kind="annual_report", fiscal_year=2025,
        as_of_date="2026-12-29", allow_download=True,
    )
    vals_2025 = discover_hk(req_2025, CrossYearHK(), query_type=SimpleNamespace)
    assert len(vals_2025) == 1
    assert vals_2025[0]["fiscal_year"] == 2025
    assert vals_2025[0]["provider_document_id"] == "HK-DOC-2025"


def test_hk_english_is_not_claimed_when_sdk_filters_english_announcements():
    from company_wiki.source_catalog.dayu_sdk_bridge import discover_hk, DayuBridgeError
    request = SourceRequest(entity="Consumer", market="HK", security_id="0700.HK", language="en",
                            document_kind="annual_report", as_of_date="2026-10-08", allow_download=True)
    with pytest.raises(DayuBridgeError) as error:
        discover_hk(request, FakeHK(), query_type=SimpleNamespace)
    assert error.value.error_code == "unsupported_language"


class _NoopSEC:
    async def resolve_company(self, ticker):
        raise AssertionError("semi_annual_report must return [] before any SEC call")


def test_us_semi_annual_report_is_an_honest_empty_result(sdk_loop):
    from company_wiki.source_catalog.dayu_sdk_bridge import discover_sec

    request = SourceRequest(entity="Consumer", market="US", security_id="FIXTURE",
                            document_kind="semi_annual_report", as_of_date="2026-12-12",
                            allow_download=True)
    reasons = []
    values = sdk_loop.run_until_complete(discover_sec(
        request, _NoopSEC(), collect=_collect, since_date="2026-11-12", enumeration_reasons=reasons))
    assert values == [] and reasons == []


def test_us_semi_annual_with_explicit_foreign_form_is_still_unsupported(sdk_loop):
    from company_wiki.source_catalog.dayu_sdk_bridge import discover_sec, DayuBridgeError

    request = SourceRequest(entity="Consumer", market="US", security_id="FIXTURE",
                            document_kind="semi_annual_report", form_type="6-K",
                            as_of_date="2026-12-12", allow_download=True)
    with pytest.raises(DayuBridgeError) as error:
        sdk_loop.run_until_complete(discover_sec(request, _NoopSEC(), collect=_collect))
    assert error.value.error_code == "unsupported_sec_form"
