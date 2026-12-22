"""Unit & cross-repo wire contract tests for the Wave 3B slim narrative engine."""

from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
import sys

import pytest

from company_wiki.document_model.narrative import DocumentStructure, NarrativeUnit
from company_wiki.narrative import (
    NarrativeSelectorVersionError,
    bind_table_contexts,
    build_section_tree,
    classify_document_kind,
    classify_section_role,
    filter_running_furniture,
    is_procedural_document,
    order_page_blocks,
    parse_pdf_rich_pages,
    parse_transcript_text,
    resolve_document_profile,
    resolve_narrative_selector_version,
    select_narrative_evidence,
    verify_replayed_units,
    verify_transcript_evidence_spans,
)
from company_wiki.parser_adapters.native_pdf import PdfRichPage, PdfTextBlock
from company_wiki.source_catalog.narrative_business_quotes import (
    project_automatic_business_quotes,
)
from company_wiki.source_catalog.narrative_claims import SourceSummaryDraft, SummaryClaim
from company_wiki.source_catalog.narrative_contracts import (
    BUNDLE_SCHEMA,
    NarrativeBundle,
    parse_reading_context,
    summary_draft_to_dict,
)
from company_wiki.source_contract import EvidenceCoordinates, source_id_for_sha256


def _sid(seed: bytes) -> tuple[str, str]:
    sha = hashlib.sha256(seed).hexdigest()
    return source_id_for_sha256(sha), sha


def _make_block(
    text: str,
    bbox: tuple[float, float, float, float],
    *,
    font_size: float = 10.0,
    is_bold: bool = False,
) -> PdfTextBlock:
    return PdfTextBlock(
        text=text,
        bbox=bbox,
        max_font_size=font_size,
        median_font_size=font_size,
        is_bold=is_bold,
        lines=(),
    )


def test_multimarket_document_routing_and_procedural_guard() -> None:
    assert classify_document_kind("Acme Corp 2025 Form 10-K Annual Report") == "annual_report"
    assert classify_document_kind("某公司2025年半年度报告全文") == "semi_annual_report"
    assert classify_document_kind("某公司2026年第一季度报告") == "quarterly_report"
    assert classify_document_kind("Global Offering Prospectus") == "prospectus"
    assert classify_document_kind("2025 Q4 Earnings Call Transcript") == "investor_call_transcript"
    assert classify_document_kind("2025 Investor Day Presentation") == "investor_presentation"

    us_profile = resolve_document_profile(
        document_kind="annual_report", title="Form 10-K", language="en"
    )
    assert us_profile.market == "US"
    assert "business_overview" in us_profile.priority_section_roles

    cn_profile = resolve_document_profile(
        document_kind="annual_report", title="2025年年度报告", language="zh"
    )
    assert cn_profile.market == "CN"

    # Procedural governance notice without operating substance is skipped.
    assert is_procedural_document(
        document_kind="ir_policy",
        title="关于召开2025年年度股东大会的通知",
        body_sample="会议时间：2026年5月10日。股权登记日：2026年5月1日。审议议案如下。",
    )
    # Substantive operating content is NOT skipped even if title mentions board resolution.
    assert not is_procedural_document(
        document_kind="announcement",
        title="董事会决议公告",
        body_sample=(
            "公司新增产线已通过头部客户验证并实现批量出货，海外基地产能规划提升至50GWh，"
            "新产品毛利率同比提升3个百分点，全年订单交付节奏稳步推进。"
        ),
    )


def test_pdf_rich_pages_font_headings_two_column_order_and_furniture_filter() -> None:
    src_id, src_sha = _sid(b"synthetic-two-column-pdf")

    # 3 pages with repeated running header & footer, plus a 2-column page 2.
    pages = [
        PdfRichPage(
            page_number=1,
            width=600.0,
            height=800.0,
            body_font_size=10.0,
            blocks=(
                _make_block("Acme Holdings 2025 Annual Report", (40, 15, 560, 30), font_size=8.0),
                _make_block("第三节 管理层讨论与分析", (40, 80, 350, 105), font_size=16.0, is_bold=True),
                _make_block(
                    "报告期内公司主营业务稳健增长，新产品在工业自动化客户实现规模交付，海外收入占比提升至38%。",
                    (40, 120, 560, 160),
                    font_size=10.0,
                ),
                _make_block("Page 1 of 3", (260, 770, 340, 785), font_size=8.0),
            ),
        ),
        PdfRichPage(
            page_number=2,
            width=600.0,
            height=800.0,
            body_font_size=10.0,
            blocks=(
                _make_block("Acme Holdings 2025 Annual Report", (40, 15, 560, 30), font_size=8.0),
                # Right column block placed BEFORE left column block in raw PDF stream:
                _make_block(
                    "右侧栏：公司泰国生产基地一期项目已完成设备调试，预计2026年第三季度正式量产。",
                    (320, 120, 560, 200),
                    font_size=10.0,
                ),
                _make_block(
                    "左侧栏：公司持续加大研发投入，年度研发费用达4.2亿元，推出新一代高频模组产品。",
                    (40, 120, 270, 200),
                    font_size=10.0,
                ),
                _make_block("Page 2 of 3", (260, 770, 340, 785), font_size=8.0),
            ),
        ),
        PdfRichPage(
            page_number=3,
            width=600.0,
            height=800.0,
            body_font_size=10.0,
            blocks=(
                _make_block("Acme Holdings 2025 Annual Report", (40, 15, 560, 30), font_size=8.0),
                _make_block(
                    "附注七、分部营业收入按地区拆分",
                    (40, 90, 350, 110),
                    font_size=13.0,
                    is_bold=True,
                ),
                _make_block(
                    "主营业务分产品收入明细（单位：万元）\n产品线    2025年收入    同比增速    毛利率\n工业模组    125,000    24.5%    36.2%\n海外系统     78,000    41.0%    42.8%",
                    (40, 130, 560, 220),
                    font_size=9.5,
                ),
                _make_block("Page 3 of 3", (260, 770, 340, 785), font_size=8.0),
            ),
        ),
    ]

    furniture = filter_running_furniture(pages)
    assert len(furniture) == 3

    parsed = parse_pdf_rich_pages(pages, source_id=src_id, source_sha256=src_sha, language="zh")
    texts = [u.raw_text for u in parsed.units]
    # Repeated running header & footer stripped across all 3 pages.
    assert not any("Acme Holdings 2025 Annual Report" == t for t in texts)
    assert not any(t.startswith("Page ") for t in texts)

    # Page 2 left column MUST precede right column after 2-column reading order!
    left_idx = next(i for i, t in enumerate(texts) if "左侧栏" in t)
    right_idx = next(i for i, t in enumerate(texts) if "右侧栏" in t)
    assert left_idx < right_idx

    # Section tree uses font size + title to classify MD&A and financial notes.
    tree = build_section_tree(parsed.units)
    assert tree[0].heading_level >= 1
    assert tree[1].section_role == "mda"

    # T4 operating note table in financial notes is preserved as operating table.
    table_ctxs = bind_table_contexts(parsed.units, [a.section_role for a in tree])
    assert any(ctx.is_operating_table for ctx in table_ctxs.values())

    # Exact unit replay verifies every selected span.
    pkg = select_narrative_evidence(
        parsed, title="Acme 2025年年度报告", document_kind="annual_report", selector_version="0.9.0"
    )
    assert pkg.status == "selected"
    assert len(pkg.evidence_spans) >= 3
    verified, failed = verify_replayed_units(pkg.evidence_spans, parsed.units)
    assert not failed
    assert len(verified) == len(pkg.evidence_spans)


def test_table_filter_drops_pure_financial_statement_but_keeps_operating_note() -> None:
    src_id, src_sha = _sid(b"table-filter-test")
    u_head_bs = NarrativeUnit(
        unit_id="urn:company-wiki:narrative-unit:sha256:" + "1" * 64,
        source_id=src_id,
        parser_name="selective_narrative_parser",
        parser_version="0.4.0",
        coordinates=EvidenceCoordinates(page_number=10, paragraph_index=0, char_start=0, char_end=10),
        raw_text="合并资产负债表",
        unit_kind="pdf_paragraph",
        source_role="company_filing",
        language="zh",
        metadata={"max_font_size": 15.0, "body_font_size": 10.0, "is_bold": True},
    )
    u_bs_table = NarrativeUnit(
        unit_id="urn:company-wiki:narrative-unit:sha256:" + "2" * 64,
        source_id=src_id,
        parser_name="selective_narrative_parser",
        parser_version="0.4.0",
        coordinates=EvidenceCoordinates(page_number=10, paragraph_index=1, char_start=0, char_end=80),
        raw_text="资产总计    1,200,000    1,050,000\n负债合计    450,000    410,000\n所有者权益合计    750,000    640,000",
        unit_kind="pdf_table_block",
        source_role="company_filing",
        language="zh",
    )
    u_note_head = NarrativeUnit(
        unit_id="urn:company-wiki:narrative-unit:sha256:" + "3" * 64,
        source_id=src_id,
        parser_name="selective_narrative_parser",
        parser_version="0.4.0",
        coordinates=EvidenceCoordinates(page_number=42, paragraph_index=0, char_start=0, char_end=14),
        raw_text="财务报表附注 分部报告",
        unit_kind="pdf_paragraph",
        source_role="company_filing",
        language="zh",
        metadata={"max_font_size": 14.0, "body_font_size": 10.0, "is_bold": True},
    )
    u_note_table = NarrativeUnit(
        unit_id="urn:company-wiki:narrative-unit:sha256:" + "4" * 64,
        source_id=src_id,
        parser_name="selective_narrative_parser",
        parser_version="0.4.0",
        coordinates=EvidenceCoordinates(page_number=42, paragraph_index=1, char_start=0, char_end=90),
        raw_text="按产品拆分销量及收入明细（单位：万元）\n光学镜头    销量 4,200万颗    营业收入 98,000    毛利率 34.5%\n车载模组    销量 1,100万颗    营业收入 64,000    毛利率 29.1%",
        unit_kind="pdf_table_block",
        source_role="company_filing",
        language="zh",
    )
    parsed = DocumentStructure(
        source_id=src_id,
        source_sha256=src_sha,
        language="zh",
        units=(u_head_bs, u_bs_table, u_note_head, u_note_table),
        page_count=50,
        pages_read=50,
    )
    pkg = select_narrative_evidence(
        parsed, title="2025年年度报告", document_kind="annual_report", selector_version="0.9.0"
    )
    assert pkg.dropped_financial_count == 1
    assert any("光学镜头" in s.raw_text for s in pkg.evidence_spans)
    assert not any("所有者权益合计" in s.raw_text for s in pkg.evidence_spans)


def test_transcript_qa_pairing_citation_views_and_rf_wire_compatibility() -> None:
    text = (
        "Full Conference Call Transcript\n"
        "CEO: We launched our next-generation power module and expanded overseas factory capacity by 40%.\n"
        "Questions & Answers\n"
        "Analyst - Morgan Stanley: How is customer qualification progressing for the new overseas plant?\n"
        "CFO: Two tier-1 European customers completed validation and commercial shipments begin in Q3.\n"
    )
    raw = text.encode("utf-8")
    src_id, src_sha = _sid(raw)

    parsed = parse_transcript_text(text, source_id=src_id, source_sha256=src_sha, language="en")
    assert len(parsed.units) == 3

    # 0.9.0 produces RF-compatible du-production-reading/2 reading_context with citation_views.
    pkg = select_narrative_evidence(
        parsed,
        title="Acme Q1 Earnings Call Transcript",
        document_kind="investor_call_transcript",
        selector_version="0.9.0",
    )
    assert pkg.status == "selected"
    assert len(pkg.evidence_spans) == 3  # CEO remarks + CFO answer + paired Analyst question context
    assert pkg.reading_context is not None
    assert pkg.reading_context["schema_version"] == "du-production-reading/2"

    # Must pass CWP's strict parse_reading_context validator!
    validated_rc = parse_reading_context(pkg.reading_context, pkg.evidence_spans)
    assert validated_rc is not None

    # Q&A group must put CFO answer in support_evidence_ids and Analyst question in context_evidence_ids!
    qa_groups = [g for g in validated_rc["groups"] if g["kind"] == "qa_exchange"]
    assert len(qa_groups) == 1
    primary_view = qa_groups[0]["citation_views"][0]
    span_by_id = {s.span_id: s for s in pkg.evidence_spans}
    assert any("validation" in span_by_id[sid].raw_text for sid in primary_view["support_evidence_ids"])
    assert any("qualification" in span_by_id[sid].raw_text for sid in primary_view["context_evidence_ids"])

    # Transcript exact replay succeeds.
    verified, failed = verify_transcript_evidence_spans(
        text, source_id=src_id, source_sha256=src_sha, evidence_spans=pkg.evidence_spans, language="en"
    )
    assert not failed and len(verified) == len(pkg.evidence_spans)

    # Automatic business quote projection works directly from reading_context without old regexes!
    claims = (
        SummaryClaim(
            claim_id="claim-001",
            claim_type="company_statement",
            text="Two tier-1 European customers completed validation.",
            modality="actual",
            evidence_ids=tuple(primary_view["support_evidence_ids"]),
            context_evidence_ids=tuple(primary_view["context_evidence_ids"]),
        ),
    )
    quotes = project_automatic_business_quotes(pkg.evidence_spans, claims, validated_rc)
    assert len(quotes) >= 2
    assert any(q["claim_id"] == "claim-001" and len(q["context"]) == 1 for q in quotes)

    # Selector version validation raises NarrativeSelectorVersionError.
    assert resolve_narrative_selector_version("0.8.0") == "0.8.0"
    assert resolve_narrative_selector_version("0.9.0") == "0.9.0"
    with pytest.raises(NarrativeSelectorVersionError):
        resolve_narrative_selector_version("9.9.9")

    # Build a full canonical narrative-bundle/2.0 and validate it directly against
    # revenue-forecast's real wire validator if the sibling repo is present!
    bundle_dict = {
        "schema_version": BUNDLE_SCHEMA,
        "source_ref": {
            "schema_version": "2.0",
            "document_id": "urn:company-wiki:document:sha256:" + src_sha,
            "source_id": src_id,
            "content_sha256": src_sha,
            "byte_size": len(raw),
            "mime_type": "text/plain",
        },
        "source_metadata": {
            "source_class": "transcript",
            "title": "Acme Q1 Earnings Call Transcript",
            "document_kind": "investor_call_transcript",
            "language": "en",
        },
        "expected_read_policy_sha256": "a" * 64,
        "quality_status": "verified",
        "selection": {
            "status": pkg.status,
            "selected_count": len(pkg.evidence_spans),
            "candidate_count": pkg.candidate_count,
            "dropped_financial_count": pkg.dropped_financial_count,
            "source_units": pkg.source_units,
            "omitted_candidate_count": pkg.omitted_candidate_count,
            "coverage_complete": pkg.coverage_complete,
            "pages_read": 0,
            "pages_total": 0,
            "lines_total": parsed.line_count,
            "tables_scanned": 0,
            "tables_total": 0,
        },
        "evidence_spans": [s.to_dict() for s in pkg.evidence_spans],
        "reading_context": pkg.reading_context,
        "summary": {
            "status": "completed",
            "translate": False,
            "model": {
                "adapter_id": "unit_test",
                "model_id": "test-model",
                "prompt_version": "1.7.0",
                "response_sha256": "b" * 64,
            },
            "draft": summary_draft_to_dict(
                SourceSummaryDraft(
                    source_id=src_id,
                    source_sha256=src_sha,
                    language="en",
                    claims=claims,
                )
            ),
        },
        "prompt_review": {
            "status": "not_reviewed",
            "policy_hash": None,
            "source_sha256": None,
            "evidence_sha256": None,
            "reviewed_at": None,
        },
        "transcript_lineage": None,
        "transcript_byte_bindings": [],
        "versions": {
            "bundle_producer": "1.0.0",
            "material": "transcript-original-text/1.0.0",
            "parser": "0.4.0",
            "selector": "0.9.0",
            "prompt": "1.7.0",
            "model": "test-model",
        },
        "replay": {"required": True, "locator_count": len(pkg.evidence_spans)},
    }
    cwp_bundle = NarrativeBundle.from_dict(bundle_dict)
    assert cwp_bundle.reading_context is not None

    rf_contracts_path = Path(
        r"C:\Projects\revenue-forecast\scripts\rf_forecast\sources\company_wiki_narrative_contracts.py"
    )
    if rf_contracts_path.is_file():
        rf_scripts = str(rf_contracts_path.parents[2])
        if rf_scripts not in sys.path:
            sys.path.insert(0, rf_scripts)
        spec = importlib.util.spec_from_file_location("rf_cw_contracts_check", rf_contracts_path)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        try:
            spec.loader.exec_module(mod)
            rf_spans, rf_spans_by_id = mod._validated_spans(bundle_dict)
            assert len(rf_spans) == len(pkg.evidence_spans)
            mod._reading_context(bundle_dict["reading_context"], rf_spans_by_id)
            for claim in bundle_dict["summary"]["draft"]["claims"]:
                mod.validate_summary_claim_record(claim, rf_spans)
        finally:
            sys.modules.pop(spec.name, None)
