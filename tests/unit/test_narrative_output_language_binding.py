"""Shared English summary fixtures + R7 diagnostic-only language observation tests."""

from dataclasses import replace
import json

import pytest

from company_wiki.automation import narrative_summarize as summarize
from company_wiki.automation.models import HandlerMetrics, HandlerOutcome
from company_wiki.automation.narrative_contracts import NarrativeSelectResult, NarrativeSummaryResult
from company_wiki.automation.narrative_model import NarrativeModelResponse
from company_wiki.source_catalog.narrative_evidence import NARRATIVE_SELECTOR_NAME
from company_wiki.source_contract import EvidenceSpan
from support.narrative_model_request_fixture import selection
from unit.test_narrative_reading_transport import with_reading
from unit.test_narrative_summarize_handler import _context


V2 = "reading-model-input/2"
EN = "We expanded production capacity and added new customers in overseas markets. The new facility has begun commercial deliveries and the team is developing additional products."
ZH = "公司持续扩充产能并在海外市场新增多家核心客户，新建产线已实现批量交付并持续研发新一代产品。"


def selected_english():
    wire = selection(1).to_dict()
    original = wire["evidence_spans"][0]
    wire["evidence_spans"] = [EvidenceSpan.create(
        source_id=original["source_id"], coordinates=selection(1).evidence_spans[0].coordinates,
        raw_text=EN, structured_value={**original["structured_value"], "language": "en"},
        parser_name=original["parser_name"], parser_version=original["parser_version"],
        parse_status="parsed", quality_flags=(),
    ).to_dict()]
    wire["source_metadata"]["language"] = "en"
    wire["selector"] = {"name": NARRATIVE_SELECTOR_NAME, "version": "0.9.0"}
    return with_reading(NarrativeSelectResult.from_dict(wire))


def run_summary(selected, *, text=EN, projection=V2):
    calls = []
    finals = []
    metrics = HandlerMetrics(tokens=92, cost_usd=0.001, duration_ms=7)

    class Caller:
        def generate(self, context, request):
            calls.append(request)
            draft = {"claims": [{"claim_id": "one", "text": text, "evidence_ids": ["e1"],
                "claim_type": "company_statement", "modality": "actual", "needs_review": False}]}
            if projection != V2:
                draft.update(source_id=selected.source_ref.source_id,
                    source_sha256=selected.source_ref.content_sha256,
                    language=selected.source_metadata.language, status="draft")
            final = json.dumps({"draft": draft}, ensure_ascii=False).encode("utf-8")
            finals.append(final)
            return NarrativeModelResponse("offline", "fixture", request.prompt_version, final), metrics

    result = summarize.NarrativeSummarizeHandler(model=None, model_caller=Caller(),
        reading_model_projection=lambda subject: projection)(_context(selected))
    assert len(calls) == len(finals) == 1
    assert result.metrics == metrics
    return result, finals[0]


def manifests(projection=V2):
    from company_wiki.automation import narrative_batch as batch
    from company_wiki.automation.narrative_contracts import SourceRevisionEventPayload
    from company_wiki.automation.narrative_generation import generation_manifest
    from unit.test_narrative_batch import Reader, _request

    request = replace(_request(), selector_version="0.9.0")
    event = batch.build_batch_events(request, Reader(), now="2026-10-14T00:00:00Z").events[0]
    payload = SourceRevisionEventPayload.from_dict(json.loads(event.payload_json))
    return generation_manifest(request, payload, execution_versions=batch._execution_versions(request),
        reading_model_projection=projection)


def test_actual_original_english_prose_remains_source_bound():
    selected = selected_english()
    result, _ = run_summary(selected)
    assert result.outcome is HandlerOutcome.SUCCEEDED
    canonical = NarrativeSummaryResult.from_dict(result.result)
    canonical.validate_against(selected)
    assert canonical.draft.status == "draft"
    assert not canonical.draft.claims[0].needs_review


def test_language_observation_warns_without_hard_killing_paid_summary(caplog):
    selected = selected_english()
    result, _ = run_summary(selected, text=ZH)
    assert result.outcome is HandlerOutcome.SUCCEEDED
    assert "SUMMARY_LANGUAGE_OBSERVED_DIFFERENT" in caplog.text
