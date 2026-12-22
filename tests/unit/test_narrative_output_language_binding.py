"""R7 diagnostic-only Unicode script observation tests."""

from __future__ import annotations

from company_wiki.automation.narrative_output_language import (
    language_observer_identity,
    observe_summary_language,
)
from company_wiki.source_catalog.narrative_claims import SummaryClaim
from company_wiki.source_contract import EvidenceCoordinates, EvidenceSpan, source_id_for_sha256

EN = (
    "We expanded production capacity and added new customers in overseas markets. "
    "The new facility has begun commercial deliveries and the team is developing additional products."
)
ZH = "公司持续扩充产能并在海外市场新增多家核心客户，新建产线已实现批量交付并持续研发新一代产品。"


def _span(raw_text: str) -> EvidenceSpan:
    return EvidenceSpan.create(
        source_id=source_id_for_sha256("a" * 64),
        coordinates=EvidenceCoordinates(page_number=1, paragraph_index=0, char_start=0, char_end=len(raw_text)),
        raw_text=raw_text,
        structured_value={"source_role": "company_filing"},
        parser_name="test",
        parser_version="1.0.0",
        parse_status="parsed",
        quality_flags=(),
    )


def test_language_observer_reports_compatible_and_different_diagnostically() -> None:
    span = _span(EN)
    en_claim = SummaryClaim(
        claim_id="c1",
        text=EN,
        evidence_ids=(span.span_id,),
        claim_type="company_statement",
        modality="actual",
    )
    zh_claim = SummaryClaim(
        claim_id="c2",
        text=ZH,
        evidence_ids=(span.span_id,),
        claim_type="company_statement",
        modality="actual",
    )
    assert language_observer_identity()["detector"] == "unicode-script/1"
    obs_same = observe_summary_language((en_claim,), evidence_spans=(span,))
    assert obs_same.state == "compatible"
    assert obs_same.output_family == "en"
    obs_diff = observe_summary_language((zh_claim,), evidence_spans=(span,))
    assert obs_diff.state == "different"
    assert obs_diff.output_family == "zh"
    assert obs_diff.source_families == ("en",)
