"""Issuer call transcript layouts retain speaker, QA pairing and exact byte lineage."""

from __future__ import annotations

import hashlib

from company_wiki.source_catalog.narrative_evidence import (
    TRANSCRIPT_PARSER_VERSION,
    parse_transcript_text,
    select_narrative_evidence,
    verify_transcript_evidence_spans,
)
from company_wiki.source_catalog.transcript_text_extract import (
    extract_transcript_material,
)


def parse(html: str):
    original = html.encode("utf-8")
    material = extract_transcript_material(original, mime_type="text/html")
    material.verify(original)
    parsed = parse_transcript_text(
        material.text_utf8,
        source_id=material.original_source_id,
        source_sha256=material.original_sha256,
    )
    return original, material, parsed


def test_issuer_html_transcript_preserves_speakers_qa_pairing_and_byte_lineage():
    original, material, parsed = parse(
        "<html><head><title>Acme Q4 Earnings Call</title></head><body>"
        "<h2>Full Conference Call Transcript</h2>"
        "<p>Jane Doe -- CEO: We launched a new product and expanded overseas capacity.</p>"
        "<h2>Questions and Answers</h2>"
        "<p>Operator: Our first question comes from Alex Smith.</p>"
        "<p>Alex Smith -- Research Analyst: When will the new product complete customer validation?</p>"
        "<p>Jane Doe -- CEO: Customer validation is planned next year, not completed.</p>"
        "<p>Forward-Looking Statements: Actual results may differ materially.</p>"
        "<p>Footer promotional content that must not be parsed.</p>"
        "</body></html>"
    )
    assert not parsed.errors and parsed.coverage_complete
    assert all("Footer promotional" not in u.raw_text for u in parsed.units)
    assert all(u.source_role != "operator" for u in parsed.units)
    analyst_q = next(u for u in parsed.units if u.source_role == "analyst")
    mgmt_a = next(u for u in parsed.units if "not completed" in u.raw_text)
    assert analyst_q.metadata["section"] == "qa"
    assert mgmt_a.source_role == "management" and mgmt_a.metadata["section"] == "qa"
    assert analyst_q.metadata["qa_group_id"] == mgmt_a.metadata["qa_group_id"]
    assert mgmt_a.metadata["qa_parent_id"] == analyst_q.unit_id

    package = select_narrative_evidence(
        parsed, title="Acme earnings call", existing_kind="investor_call_transcript"
    )
    assert package.evidence_spans and any(
        "not completed" in s.raw_text for s in package.evidence_spans
    )
    verified, failed = verify_transcript_evidence_spans(
        material.text_utf8,
        source_id=material.original_source_id,
        source_sha256=material.original_sha256,
        evidence_spans=package.evidence_spans,
    )
    assert len(verified) == len(package.evidence_spans) and not failed
    assert hashlib.sha256(original).hexdigest() == material.original_sha256
    for u in parsed.units:
        assert all(
            0 <= x.source_byte_start < x.source_byte_end <= len(original)
            for x in material.lines[u.metadata["line_start"] - 1 : u.metadata["line_end"]]
        )


def test_chinese_bare_qa_markers_pair_questions_and_answers():
    _, material, parsed = parse(
        "<html><body>"
        "<p>问答环节</p>"
        "<p>问1：公司海外产线认证进展如何？</p>"
        "<p>答1：海外产线已完成客户验证并进入小批量交付阶段。</p>"
        "</body></html>"
    )
    assert not parsed.errors
    q = next(u for u in parsed.units if u.source_role == "analyst")
    a = next(u for u in parsed.units if u.source_role == "management")
    assert q.metadata["qa_group_id"] == a.metadata["qa_group_id"]
    assert a.metadata["qa_parent_id"] == q.unit_id
    package = select_narrative_evidence(
        parsed, title="投资者关系活动记录", existing_kind="investor_relations"
    )
    assert package.evidence_spans
    verified, failed = verify_transcript_evidence_spans(
        material.text_utf8,
        source_id=material.original_source_id,
        source_sha256=material.original_sha256,
        evidence_spans=package.evidence_spans,
    )
    assert len(verified) == len(package.evidence_spans) and not failed


def test_transcript_parser_component_identity_uses_active_version():
    from company_wiki.narrative.pdf_parser import PDF_PARSER_VERSION
    from company_wiki.source_catalog.narrative_formats import parser_component

    assert parser_component("text/html", "transcript") == (
        "selective_narrative_parser",
        TRANSCRIPT_PARSER_VERSION,
    )
    assert parser_component("text/html", "transcript", parser_version="0.4.0") == (
        "selective_narrative_parser",
        "0.4.0",
    )
    assert parser_component("application/pdf") == (
        "selective_narrative_parser",
        PDF_PARSER_VERSION,
    )
