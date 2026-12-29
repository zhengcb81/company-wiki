"""Contract tests for US quarterly_report, non-periodic SEC HTML/XML, and third-party datasets."""

from __future__ import annotations

from dataclasses import replace
import hashlib
import json
from datetime import datetime, timezone

import pytest

from helpers.source_fact_fixture import close, evidence, html, imported, lake
from company_wiki.source_catalog.canonical_scope import (
    ScopeRelation,
    SourceScope,
    scope_relatedness,
)
from company_wiki.source_catalog.canonical_writer import (
    CanonicalSourceWriter,
    ThirdPartyDatasetOriginal,
)
from company_wiki.source_catalog.local_reconcile import prepare_local_source
from company_wiki.source_catalog.resolver import SourceRequest
from company_wiki.source_catalog.security_identity import (
    SecurityMasterStore,
    SecurityRecord,
)
from company_wiki.source_catalog.source_reader import SourceVersionReader


_TODAY = datetime.now(timezone.utc).date().isoformat()


def _us_quarterly_request(**kwargs) -> SourceRequest:
    defaults = dict(
        entity="Acme",
        market="US",
        security_id="ACME",
        document_kind="quarterly_report",
        fiscal_year=2027,
        fiscal_period="Q1",
        as_of_date=_TODAY,
        mode="exact",
    )
    defaults.update(kwargs)
    return SourceRequest(**defaults)


def _schedule_13g_xml(*, cik: str = "0000012345", submission: str = "SCHEDULE 13G") -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<edgarSubmission xmlns="http://www.sec.gov/edgar/schedule13g">'
        f"<headerData><submissionType>{submission}</submissionType></headerData>"
        "<formData><coverPageHeader>"
        f"<issuerInfo><issuerCik>{cik}</issuerCik><issuerName>Acme</issuerName></issuerInfo>"
        "</coverPageHeader></formData>"
        "</edgarSubmission>"
    ).encode("utf-8")


def _schedule_13d_xml(*, cik: str = "0000012345", submission: str = "SCHEDULE 13D/A") -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<edgarSubmission xmlns="http://www.sec.gov/edgar/schedule13D">'
        f"<headerData><submissionType>{submission}</submissionType></headerData>"
        "<formData><coverPageHeader>"
        f"<issuerInfo><issuerCIK>{cik}</issuerCIK><issuerName>Acme</issuerName></issuerInfo>"
        "</coverPageHeader></formData>"
        "</edgarSubmission>"
    ).encode("utf-8")


def _ownership_form4_xml(*, cik: str = "0000012345", doc_type: str = "4") -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<ownershipDocument>"
        f"<documentType>{doc_type}</documentType>"
        f"<issuer><issuerCik>{cik}</issuerCik><issuerName>Acme</issuerName></issuer>"
        "</ownershipDocument>"
    ).encode("utf-8")


def _nonperiodic_html(form: str = "8-K", *, cik: str = "12345") -> bytes:
    return (
        f"<html><head><title>{form}</title></head><body>"
        f'<ix:nonNumeric name="dei:EntityCentralIndexKey">{cik}</ix:nonNumeric>'
        f'<ix:nonNumeric name="dei:DocumentType">{form}</ix:nonNumeric>'
        "<p>Current disclosure.</p></body></html>"
    ).encode("utf-8")


def test_us_quarterly_request_qualifies_reuses_10q_and_excludes_10k_and_nonperiodic(tmp_path):
    cat = lake(tmp_path)
    try:
        folder = cat.config.roots[0].path / "Acme"
        folder.mkdir()
        (folder / "2026-10k.htm").write_bytes(html(year=2026, period="FY", form="10-K", end="2026-06-30"))
        (folder / "2026-q3-10q.htm").write_bytes(html(year=2026, period="Q3", form="10-Q", end="2026-03-31"))
        (folder / "2026-8k.htm").write_bytes(_nonperiodic_html("8-K"))
        (folder / "2026-def14a.htm").write_bytes(_nonperiodic_html("DEF14A"))
        (folder / "2026-13g.xml").write_bytes(_schedule_13g_xml())
        (folder / "2026-13da.xml").write_bytes(_schedule_13d_xml())
        (folder / "2026-form4.xml").write_bytes(_ownership_form4_xml())

        # Missing target FY2027 Q1 must return not_found (download allowed), never local_metadata_incomplete.
        missing = prepare_local_source(cat, _us_quarterly_request())
        assert missing["status"] == "not_found" and not missing["blocks_download"], missing
        assert missing["download_events"] == 0

        # Second call reuses persisted verified assertions for all 7 non-relevant files (0 new assertions).
        before = cat.reader.fetchone("SELECT COUNT(*) FROM source_metadata_assertions")[0]
        retry = prepare_local_source(cat, _us_quarterly_request(entity="Acme Corp"))
        assert retry["status"] == "not_found" and not retry["blocks_download"], retry
        assert cat.reader.fetchone("SELECT COUNT(*) FROM source_metadata_assertions")[0] == before

        # Requesting the existing 2026 Q3 10-Q succeeds as quarterly_report AND as generic regulatory_filing.
        q3 = _us_quarterly_request(fiscal_year=2026, fiscal_period="Q3")
        found_q3 = prepare_local_source(cat, q3)
        assert found_q3["status"] == "ready", found_q3
        ref_q3 = found_q3["source_ref"]
        assert ref_q3["content_sha256"] == hashlib.sha256((folder / "2026-q3-10q.htm").read_bytes()).hexdigest()

        found_generic = prepare_local_source(
            cat, replace(q3, document_kind="regulatory_filing", form_type="10-Q")
        )
        assert found_generic["status"] == "ready", found_generic
        assert found_generic["source_ref"]["content_sha256"] == ref_q3["content_sha256"]
    finally:
        close(cat)


def test_us_10k_mislabeled_as_quarterly_report_is_rejected_and_corrected(tmp_path):
    cat = lake(tmp_path)
    try:
        original = html(year=2026, period="FY", form="10-K", end="2026-06-30")
        ref, path = imported(cat, original, published="2026-07-30", declared_year=2026, document_kind="quarterly_report")
        facts = {"form_type": "10-Q", "fiscal_period": "Q1"}
        cat.record_source_facts(ref=ref, facts=facts, evidence=evidence(ref, facts))
        req = _us_quarterly_request(fiscal_year=2026, fiscal_period="Q1")
        assert SourceVersionReader(cat).query_local(req).status == "found"

        result = prepare_local_source(cat, req)
        assert result["status"] == "not_found" and not result["blocks_download"], result
        actual = SourceVersionReader(cat).describe_version(ref)
        assert (actual["document_kind"], actual["form_type"], actual["fiscal_period"]) == (
            "annual_report", "10-K", "FY",
        )
        assert path.read_bytes() == original
    finally:
        close(cat)


@pytest.mark.parametrize(
    "filename,payload,expected_reason",
    [
        ("wrong-cik-8k.htm", _nonperiodic_html("8-K", cik="99999"), "primary_issuer_conflict"),
        ("wrong-cik-13g.xml", _schedule_13g_xml(cik="0000099999"), "primary_issuer_conflict"),
    ],
)
def test_adversarial_sec_html_and_xml_fail_closed(tmp_path, filename, payload, expected_reason):
    cat = lake(tmp_path)
    try:
        folder = cat.config.roots[0].path / "Acme"
        folder.mkdir()
        (folder / filename).write_bytes(payload)

        result = prepare_local_source(cat, _us_quarterly_request())
        assert result["status"] == "blocked" and result["blocks_download"], result
        assert result["reason"] == expected_reason or any(
            d.get("reason") == expected_reason for d in result["diagnostics"]
        ), result
        assert result["download_events"] == 0
    finally:
        close(cat)


@pytest.mark.parametrize(
    "filename,payload,expected_reason",
    [
        ("broken-10q.htm", _nonperiodic_html("10-Q", cik="12345"), "fiscal_period_unresolved"),
        ("bad-xml.xml", b"<notEdgar><foo>bar</foo></notEdgar>", "fiscal_period_unresolved"),
        ("malformed.xml", b"<edgarSubmission><broken", "fiscal_period_unresolved"),
        ("xml-10k.xml", _schedule_13g_xml(submission="10-K"), "fiscal_period_unresolved"),
    ],
)
def test_unresolvable_sec_html_and_xml_are_non_blocking_diagnostics(
    tmp_path, filename, payload, expected_reason,
):
    """R7: unresolvable metadata noise never manufactures a match or blocks download."""
    cat = lake(tmp_path)
    try:
        folder = cat.config.roots[0].path / "Acme"
        folder.mkdir()
        (folder / filename).write_bytes(payload)

        result = prepare_local_source(cat, _us_quarterly_request())
        assert result["status"] == "not_found" and not result["blocks_download"], result
        assert result["source_ref"] is None
        assert result["download_events"] == 0
        unresolved = [
            d for d in result["diagnostics"]
            if d.get("reason") == "local_candidate_scope_unresolved"
        ]
        assert len(unresolved) == 1, result
        assert unresolved[0]["failure_reason"] == expected_reason, result
        assert unresolved[0]["source_ref"]["content_sha256"] == hashlib.sha256(payload).hexdigest()
    finally:
        close(cat)


def test_third_party_dataset_commit_writes_source_facts_and_never_blocks_filing_prepare(tmp_path):
    cat = lake(tmp_path)
    try:
        SecurityMasterStore(cat.config.catalog_dir / "security_master").write_market(
            "HK",
            (
                SecurityRecord(
                    "楱拌▕鎺ц偂", "HK", "HKEX", "00700", "00700",
                    ("鑵捐鎺ц偂", "Tencent"), True, "hkex",
                    "https://www1.hkexnews.hk/ncms/script/eds/activestock_sehk_c.json",
                    "16943", {"hkex_stock_id": "16943"},
                ),
            ),
            retrieved_at="2026-10-09T00:00:00Z",
            sources=("hkex",),
        )
        writer = CanonicalSourceWriter(cat)
        payload = json.dumps({"result": {"data": [{"SECUCODE": "00700.HK"}]}}).encode("utf-8")
        sha = hashlib.sha256(payload).hexdigest()
        original = ThirdPartyDatasetOriginal(
            entity="楱拌▕鎺ц偂",
            market="HK",
            security_id="00700",
            title="Eastmoney HK balance sheet 00700.HK page 1",
            source_url="https://datacenter.eastmoney.com/securities/api/data/v1/get?sec=00700",
            document_kind="financial_statement_dataset",
            publisher="涓滄柟璐㈠瘜",
            provider="eastmoney_hk",
            provider_document_id="eastmoney_hk:00700.HK:BALANCE:page1",
        )
        committed = writer.import_third_party_dataset_bytes(
            request_id="req-hk-stmt-1",
            original=original,
            data=payload,
            content_sha256=sha,
            mime_type="application/json",
            retrieved_at="2026-12-10T10:00:00Z",
            capture_receipt={"http_status": 200},
        )
        assert committed.status.value == "imported_new"

        # Simplified-Chinese alias entity ("鑵捐鎺ц偂") requesting Q3 2026 must NOT be blocked by the dataset.
        hk_req = SourceRequest(
            entity="鑵捐鎺ц偂",
            market="HK",
            security_id="00700",
            document_kind="quarterly_report",
            fiscal_year=2026,
            fiscal_period="Q3",
            as_of_date=_TODAY,
            mode="exact",
        )
        result = prepare_local_source(cat, hk_req)
        assert result["status"] == "not_found" and not result["blocks_download"], result
        assert result["download_events"] == 0
    finally:
        close(cat)


def test_historical_dataset_in_financial_statement_versions_is_non_relevant_never_match(tmp_path):
    cat = lake(tmp_path)
    try:
        # Simulate a legacy financial_statement_dataset committed before source-facts writing.
        writer = CanonicalSourceWriter(cat)
        payload = json.dumps({"cik": 12345, "facts": {}}).encode("utf-8")
        sha = hashlib.sha256(payload).hexdigest()
        original = ThirdPartyDatasetOriginal(
            entity="Acme",
            market="US",
            security_id="ACME",
            title="SEC EDGAR companyfacts 0000012345 page 1",
            source_url="https://data.sec.gov/api/xbrl/companyfacts/CIK0000012345.json",
            document_kind="financial_statement_dataset",
            publisher="SEC EDGAR",
            provider="sec_edgar_xbrl",
            provider_document_id="sec_edgar_xbrl:0000012345:companyfacts:page1",
        )
        committed = writer.import_third_party_dataset_bytes(
            request_id="req-us-stmt-legacy",
            original=original,
            data=payload,
            content_sha256=sha,
            mime_type="application/json",
            retrieved_at="2026-12-10T10:00:00Z",
            capture_receipt={"http_status": 200},
        )
        # Strip the assertion to emulate pre-fix historical catalog rows, leaving only financial_statement_versions.
        with cat.store.transaction() as conn:
            conn.execute("DELETE FROM source_metadata_assertions WHERE source_id=?", (committed.source_id,))
            conn.execute(
                """
                INSERT INTO financial_statement_versions (
                    statement_version_id, entity, market, security_id, exchange, code,
                    provider, statement_type, period_end, period_kind, consolidation,
                    currency, canonical_report_sha256, normalizer_version, source_id,
                    document_id, source_url, row_count, quality_flags_json,
                    captured_at, first_seen_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "fsv-legacy-1", "Acme", "US", "ACME", "NASDAQ", "ACME",
                    "sec_edgar_xbrl", "income_statement", "2026-06-30", "annual", "consolidated",
                    "USD", "a" * 64, "1.0.0", committed.source_id,
                    committed.source_ref.document_id, original.source_url, 10, "[]",
                    "2026-12-10T10:00:00Z", "2026-12-10T10:00:00Z",
                ),
            )

        # Must NOT block a periodic filing request (even with entity alias "Acme Corp").
        result = prepare_local_source(cat, _us_quarterly_request(entity="Acme Corp"))
        assert result["status"] == "not_found" and not result["blocks_download"], result

        # Must NEVER forge a positive MATCH via historical-third-party-dataset authority.
        dataset_req = SourceRequest(
            entity="Acme",
            market="US",
            security_id="ACME",
            document_kind="financial_statement_dataset",
            as_of_date=_TODAY,
            mode="exact",
        )
        hist_scope = SourceScope(
            {"entity": "Acme", "market": "US", "security_id": "ACME", "document_kind": "financial_statement_dataset"},
            {},
            "historical-third-party-dataset",
        )
        assert scope_relatedness(hist_scope, dataset_req) is ScopeRelation.UNKNOWN

        # And a random unverified JSON NOT in financial_statement_versions never
        # matches and records a non-blocking diagnostic instead of blocking download (R7).
        rogue = cat.config.roots[0].path / "Acme" / "raw" / "unknown.json"
        rogue.parent.mkdir(parents=True, exist_ok=True)
        rogue_bytes = b'{"unverified": true}'
        rogue.write_bytes(rogue_bytes)
        observed = prepare_local_source(cat, _us_quarterly_request())
        assert observed["status"] == "not_found" and not observed["blocks_download"], observed
        assert observed["source_ref"] is None
        assert observed["download_events"] == 0
        unresolved = [
            d for d in observed["diagnostics"]
            if d.get("reason") == "local_candidate_scope_unresolved"
        ]
        assert len(unresolved) == 1, observed
        assert unresolved[0]["failure_reason"] == "local_metadata_incomplete"
        assert unresolved[0]["source_ref"]["content_sha256"] == hashlib.sha256(rogue_bytes).hexdigest()
    finally:
        close(cat)


def test_listing_match_alias_only_proves_non_relevance_never_match():
    scope = SourceScope(
        {
            "entity": "MICROSOFT CORP",
            "market": "US",
            "security_id": "MSFT",
            "document_kind": "annual_report",
            "fiscal_year": 2026,
            "fiscal_period": "FY",
        },
        {},
        "source-facts",
    )
    different_kind = SourceRequest(
        entity="Microsoft",
        market="US",
        security_id="MSFT",
        document_kind="quarterly_report",
        fiscal_year=2027,
        fiscal_period="Q1",
        as_of_date=_TODAY,
    )
    same_period_alias = SourceRequest(
        entity="Microsoft",
        market="US",
        security_id="MSFT",
        document_kind="annual_report",
        fiscal_year=2026,
        fiscal_period="FY",
        as_of_date=_TODAY,
    )
    assert scope_relatedness(scope, different_kind) is ScopeRelation.NOT_RELEVANT
    assert scope_relatedness(scope, same_period_alias) is ScopeRelation.UNKNOWN


@pytest.mark.parametrize("kind", ["investor_relations", "prospectus"])
@pytest.mark.parametrize("mode", ["exact", "latest_as_of"])
def test_us_non_sec_document_kinds_do_not_crash_without_form_type(tmp_path, kind, mode):
    """P1-1: a US request for a non-periodic kind never needs a SEC form_type."""
    cat = lake(tmp_path)
    try:
        original = b"<html><body>Acme investor deck. No SEC DEI.</body></html>"
        ref, path = imported(cat, original, published=None, document_kind=kind)
        request = SourceRequest(
            entity="Acme", market="US", security_id="ACME", document_kind=kind,
            as_of_date="2099-01-15", mode=mode,
        )
        result = prepare_local_source(cat, request)
        assert result["status"] == "ready", result
        assert result["source_ref"]["content_sha256"] == ref.content_sha256
        assert result["download_events"] == 0 and path.read_bytes() == original
    finally:
        close(cat)


@pytest.mark.parametrize("variant", ["Form 10-K", "10K", "10-K405", "10-KSB", "Annual Report"])
@pytest.mark.parametrize("kind,period", [("annual_report", "FY"), ("quarterly_report", "Q1")])
def test_garbled_periodic_form_label_is_not_matched_and_records_diagnostic(tmp_path, variant, kind, period):
    """P1-2 + R7: a periodic-looking DocumentType without fiscal DEI never matches or fabricates verified facts."""
    cat = lake(tmp_path)
    try:
        folder = cat.config.roots[0].path / "Acme"
        folder.mkdir()
        body = (
            "<html><head><title>x</title></head><body>"
            '<ix:nonNumeric name="dei:EntityCentralIndexKey">12345</ix:nonNumeric>'
            f'<ix:nonNumeric name="dei:DocumentType">{variant}</ix:nonNumeric>'
            "</body></html>"
        ).encode("utf-8")
        (folder / "garbled.htm").write_bytes(body)
        request = _us_quarterly_request(document_kind=kind, fiscal_year=2026, fiscal_period=period)
        result = prepare_local_source(cat, request)
        assert result["status"] == "not_found" and not result["blocks_download"], result
        assert result["source_ref"] is None
        assert result["download_events"] == 0
        assert cat.reader.fetchone("SELECT COUNT(*) FROM source_metadata_assertions")[0] == 0
        unresolved = [
            d for d in result["diagnostics"]
            if d.get("reason") == "local_candidate_scope_unresolved"
        ]
        assert len(unresolved) == 1 and unresolved[0]["failure_reason"] == "fiscal_period_unresolved", result
    finally:
        close(cat)


@pytest.mark.parametrize("payload", [
    b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x "y">]><edgarSubmission xmlns="http://www.sec.gov/edgar/schedule13g"/>',
    _schedule_13g_xml(cik="\u0661\u0662\u0663").replace(b"0000012345", "\u0661\u0662\u0663".encode()),
    _schedule_13g_xml(submission="10-K405"),
    _schedule_13g_xml(submission="FORM 10K"),
    _schedule_13g_xml().replace(b"http://www.sec.gov/edgar/schedule13g", b"http://www.sec.gov/edgar/../evil"),
    '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE a [<!ENTITY x "y">]><edgarSubmission xmlns="http://www.sec.gov/edgar/schedule13g"/>'.encode("utf-16"),
    '<!DOCTYPE a [<!ENTITY x "y">]><edgarSubmission xmlns="http://www.sec.gov/edgar/schedule13g"/>'.encode("utf-16-le"),
])
def test_sec_xml_identity_is_hardened(payload):
    from company_wiki.source_catalog.dayu_fiscal_metadata import (
        FiscalMetadataError, extract_sec_xml_submission_identity,
    )

    with pytest.raises(FiscalMetadataError):
        extract_sec_xml_submission_identity(payload)


def test_sec_xml_identity_accepts_genuine_submissions():
    from company_wiki.source_catalog.dayu_fiscal_metadata import extract_sec_xml_submission_identity

    for payload, form in (
        (_schedule_13g_xml(), "SCHEDULE 13G"),
        (_schedule_13d_xml(), "SCHEDULE 13D/A"),
        (_ownership_form4_xml(), "4"),
    ):
        scope = extract_sec_xml_submission_identity(payload)
        assert (scope["cik"], scope["form_type"]) == ("12345", form)


def _cn_pdf(cover_text: str) -> bytes:
    import pymupdf

    document = pymupdf.open()
    try:
        page = document.new_page()
        page.insert_textbox((36, 36, 560, 400), cover_text, fontsize=11, fontname="china-s")
        return document.tobytes()
    finally:
        document.close()


def _record_verified_pdf(
    cat,
    *,
    relative: str,
    data: bytes,
    facts: dict[str, object],
):
    target = cat.config.roots[0].path / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    cat.register_sources(root_id="company_raw", relative_paths={relative})
    sha = hashlib.sha256(data).hexdigest()
    from company_wiki.source_catalog.source_reader import SourceRef

    ref = SourceRef(
        document_id="urn:company-wiki:document:sha256:" + sha,
        source_id="urn:company-wiki:source:sha256:" + sha,
        content_sha256=sha,
        byte_size=len(data),
        mime_type="application/pdf",
        schema_version="2.0",
    )
    cat.record_source_facts(ref=ref, facts=facts, evidence=evidence(ref, facts))
    return ref


def test_fg16_dual_listed_ah_directory_with_cn_summary_does_not_block_missing_hk_or_cn(tmp_path):
    """FG-16: verified CN/HK files and CN summary covers in one A+H folder never block missing periods."""
    cat = lake(tmp_path)
    try:
        master = SecurityMasterStore(cat.config.catalog_dir / "security_master")
        master.write_market(
            "CN",
            (
                SecurityRecord(
                    "福耀玻璃", "CN", "SSE", "600660", "600660",
                    ("福耀玻璃工业集团股份有限公司",), True, "cninfo",
                    "https://www.cninfo.com.cn/", "600660", {},
                ),
            ),
            retrieved_at="2026-10-09T00:00:00Z",
            sources=("cninfo",),
        )
        master.write_market(
            "HK",
            (
                SecurityRecord(
                    "福耀玻璃", "HK", "HKEX", "03606", "03606",
                    ("FUYAO GLASS",), True, "hkex",
                    "https://www1.hkexnews.hk/", "03606", {},
                ),
            ),
            retrieved_at="2026-10-09T00:00:00Z",
            sources=("hkex",),
        )

        cn_annual_bytes = _cn_pdf("证券代码：600660\n福耀玻璃工业集团股份有限公司2025年年度报告")
        cn_annual_ref = _record_verified_pdf(
            cat,
            relative="福耀玻璃/raw/annual/2025_cn_annual.pdf",
            data=cn_annual_bytes,
            facts={
                "entity": "福耀玻璃",
                "market": "CN",
                "security_id": "600660",
                "document_kind": "annual_report",
                "fiscal_year": 2025,
                "fiscal_period": "FY",
                "published_date": "2026-03-18",
                "title": "福耀玻璃 2025年年度报告",
            },
        )
        _record_verified_pdf(
            cat,
            relative="福耀玻璃/raw/other/2015_cn_annual_summary.pdf",
            data=_cn_pdf("证券代码：600660\n福耀玻璃工业集团股份有限公司2015年年度报告摘要"),
            facts={
                "entity": "福耀玻璃",
                "market": "CN",
                "security_id": "600660",
                "document_kind": "regulatory_filing",
                "fiscal_year": None,
                "fiscal_period": None,
                "published_date": "2016-03-20",
                "title": "福耀玻璃 2015年年度报告摘要",
            },
        )
        hk_annual_bytes = _cn_pdf("Stock Code: 03606\nFuyao Glass Industry Group Co., Ltd. 2025 Annual Report")
        hk_annual_ref = _record_verified_pdf(
            cat,
            relative="福耀玻璃/raw/annual/2025_hk_annual.pdf",
            data=hk_annual_bytes,
            facts={
                "entity": "福耀玻璃",
                "market": "HK",
                "security_id": "03606",
                "document_kind": "annual_report",
                "fiscal_year": 2025,
                "fiscal_period": "FY",
                "published_date": "2026-03-18",
                "title": "福耀玻璃 2025 Annual Report",
            },
        )

        # Missing HK 2026 H1 and Q3 must cleanly return not_found (never blocked by CN files).
        for kind, period in (("semi_annual_report", "H1"), ("quarterly_report", "Q3")):
            hk_missing = prepare_local_source(
                cat,
                SourceRequest(
                    entity="福耀玻璃",
                    market="HK",
                    security_id="03606",
                    document_kind=kind,
                    fiscal_year=2026,
                    fiscal_period=period,
                    as_of_date=_TODAY,
                    mode="exact",
                ),
            )
            assert hk_missing["status"] == "not_found" and not hk_missing["blocks_download"], hk_missing
            assert any(
                diag.get("reason") == "other_market_source_facts"
                for diag in hk_missing["diagnostics"]
            ), hk_missing

        # Missing CN 2026 annual_report and generic regulatory_filing must cleanly return not_found
        # (never blocked by HK verified annual or 2015 CN annual summary).
        for kind, period in (("annual_report", "FY"), ("regulatory_filing", None)):
            cn_missing = prepare_local_source(
                cat,
                SourceRequest(
                    entity="福耀玻璃",
                    market="CN",
                    security_id="600660",
                    document_kind=kind,
                    fiscal_year=2026,
                    fiscal_period=period,
                    as_of_date=_TODAY,
                    mode="exact",
                ),
            )
            assert cn_missing["status"] == "not_found" and not cn_missing["blocks_download"], cn_missing

        # Adding an unverified CN periodic summary PDF in raw/other/ is proved via _cn_cover_scope
        # as document_kind="regulatory_filing", fiscal_year=None and does not block CN missing period.
        unverified_summary = (
            cat.config.roots[0].path / "福耀玻璃" / "raw" / "other" / "2014_cn_summary.pdf"
        )
        unverified_summary.write_bytes(
            _cn_pdf("证券代码：600660\n福耀玻璃工业集团股份有限公司2014年年度报告摘要（修订版）")
        )
        cn_h1_missing = prepare_local_source(
            cat,
            SourceRequest(
                entity="福耀玻璃",
                market="CN",
                security_id="600660",
                document_kind="semi_annual_report",
                fiscal_year=2026,
                fiscal_period="H1",
                as_of_date=_TODAY,
                mode="exact",
            ),
        )
        assert cn_h1_missing["status"] == "not_found" and not cn_h1_missing["blocks_download"], cn_h1_missing
        summary_sha = hashlib.sha256(unverified_summary.read_bytes()).hexdigest()
        summary_row = cat.reader.exact_source_version(
            "urn:company-wiki:document:sha256:" + summary_sha
        )
        assert summary_row is not None and summary_row["document_kind"] == "regulatory_filing"

        # Existing verified HK and CN annual reports still resolve cleanly to ready.
        hk_found = prepare_local_source(
            cat,
            SourceRequest(
                entity="福耀玻璃",
                market="HK",
                security_id="03606",
                document_kind="annual_report",
                fiscal_year=2025,
                fiscal_period="FY",
                as_of_date=_TODAY,
                mode="exact",
            ),
        )
        assert hk_found["status"] == "ready"
        assert hk_found["source_ref"]["content_sha256"] == hk_annual_ref.content_sha256

        cn_found = prepare_local_source(
            cat,
            SourceRequest(
                entity="福耀玻璃",
                market="CN",
                security_id="600660",
                document_kind="annual_report",
                fiscal_year=2025,
                fiscal_period="FY",
                as_of_date=_TODAY,
                mode="exact",
            ),
        )
        assert cn_found["status"] == "ready"
        assert cn_found["source_ref"]["content_sha256"] == cn_annual_ref.content_sha256
    finally:
        close(cat)
