"""Regression tests for Wave 5A-3 R7 over-gate removals and 6 blocking bug fixes."""

from __future__ import annotations

import inspect
from types import SimpleNamespace

import pytest

from company_wiki.automation.narrative_http_model import (
    NarrativeHTTPModel,
    model_options_from_config,
)
from company_wiki.document_normalization.limits import NormalizationLimits
from company_wiki.parser_adapters.native_pdf import extract_native_pdf_rich_pages
from company_wiki.source_catalog.acquisition_journal import AcquisitionJournal
from company_wiki.source_catalog.financial_statements.contracts import StatementsRequest
from company_wiki.source_catalog.incremental_read import _read_result_work_key
from company_wiki.source_catalog.narrative_contracts import SourceRefValue
from company_wiki.source_catalog.public_canonical_browser import (
    VERIFIED_ISSUER_PROOF_SCHEMA,
    _parse_verified_issuer_proof,
)
from company_wiki.source_catalog.transcript_projection_scope import TranscriptListing
from company_wiki.source_catalog.transcript_text_extract import (
    MAX_TRANSCRIPT_LINES,
    MAX_TRANSCRIPT_ORIGINAL_BYTES,
)
from company_wiki.source_catalog.transcript_tool_contract import (
    MAX_PROVIDER_PAYLOAD_BYTES,
    MAX_TOOL_RESULT_BYTES,
)


def test_bug1_financial_statements_allows_continuation_with_reuse_only():
    req = StatementsRequest.from_payload(
        {
            "schema_version": "financial-statements-request/1",
            "company_query": "600519",
            "market": "CN",
            "as_of_date": "2026-10-30",
            "intent": "reuse_only",
            "continuation": "ver-1:20000",
        }
    )
    assert req.intent == "reuse_only"
    assert req.continuation == "ver-1:20000"


def test_bug2_native_pdf_limits_raised_for_large_filings():
    sig = inspect.signature(extract_native_pdf_rich_pages)
    assert sig.parameters["max_pages"].default >= 5000
    assert sig.parameters["max_text_characters"].default >= 50_000_000


def test_bug3_normalization_limits_raised_for_large_filings():
    limits = NormalizationLimits()
    assert limits.max_units >= 200_000
    assert limits.max_text_output_bytes >= 64 * 1024 * 1024


def test_bug4_transcript_supports_non_us_exchanges_and_large_transcripts():
    for market, exchange, ticker in (
        ("HK", "HKEX", "00700"),
        ("CN", "SSE", "600519"),
        ("CN", "SZSE", "000858"),
        ("US", "NASDAQ", "AAPL"),
    ):
        listing = TranscriptListing(
            entity="Test Co",
            market=market,
            security_id=ticker,
            exchange=exchange,
            provider="fmp",
        )
        assert listing.exchange == exchange
    assert MAX_TRANSCRIPT_LINES >= 200_000
    assert MAX_TRANSCRIPT_ORIGINAL_BYTES >= 64 * 1024 * 1024
    assert MAX_TOOL_RESULT_BYTES >= 100 * 1024 * 1024
    assert MAX_PROVIDER_PAYLOAD_BYTES >= 64 * 1024 * 1024


def test_bug6_narrative_http_model_accepts_localhost_and_4mib_and_no_model_name_ban():
    client = NarrativeHTTPModel(
        model_id="test-model",
        endpoint="http://localhost:8080/v1/chat/completions",
        api_key_env="TEST_API_KEY",
        allow_local_http=True,
    )
    assert client.max_request_bytes >= 4 * 1024 * 1024
    assert client.max_response_bytes >= 4 * 1024 * 1024

    with pytest.raises(ValueError, match="HTTPS"):
        NarrativeHTTPModel(
            model_id="test-model",
            endpoint="http://localhost:8080/v1/chat/completions",
            api_key_env="TEST_API_KEY",
            allow_local_http=False,
        )

    fake_llm = SimpleNamespace(
        provider="minimax",
        model="MiniMax-M3.1-Flash",
        base_url="https://api.example.invalid/v1",
        api_key_env="MINIMAX_API_KEY",
        max_tokens=4096,
        temperature=0.7,
        reasoning_split=False,
        generation_options=lambda _purpose: {"thinking": {"type": "disabled"}},
    )
    options = model_options_from_config(fake_llm)
    assert options["thinking"] == "disabled"


def test_read_result_work_key_is_independent_of_policy_sha256():
    ref = SourceRefValue(
        schema_version="2.0",
        document_id="urn:company-wiki:document:sha256:" + "a" * 64,
        source_id="urn:company-wiki:source:sha256:" + "a" * 64,
        content_sha256="a" * 64,
        byte_size=128,
        mime_type="text/html",
    )
    k1 = _read_result_work_key(ref, "1" * 64, ("parser", "1.0"), "sel-1")
    k2 = _read_result_work_key(ref, "2" * 64, ("parser", "1.0"), "sel-1")
    assert k1 == k2


def test_canonical_browser_accepts_non_magic_library_revision_and_additive_proof_fields():
    ent = "ENT_3f2a9c81-1111-4c01-9a01-00000000ac01"
    as_of = "2026-10-30T00:00:00Z"
    proof, err = _parse_verified_issuer_proof(
        {
            "schema_version": VERIFIED_ISSUER_PROOF_SCHEMA,
            "entity_id": ent,
            "selected_listing_id": None,
            "as_of": as_of,
            "identity_revision": 2,
            "receipt_sha256": "b" * 64,
            "library_revision": "rev-2026-12-22",
            "cik": "87654321",
            "source_urns": [],
            "future_additive_field": "ignored_cleanly",
        },
        entity=ent,
        listing=None,
        as_of=as_of,
    )
    assert err is None
    assert proof is not None
    assert proof["library_revision"] == "rev-2026-12-22"


def test_acquisition_journal_cached_idempotency(tmp_path):
    journal = AcquisitionJournal(tmp_path)
    first = journal.record(request_id="req-1", outcome="reused_before_download", reason="ok")
    second = journal.record(request_id="req-1", outcome="reused_before_download", reason="ok")
    third = journal.record(request_id="req-2", outcome="missing", reason="not_found")
    assert first.attempt_id == second.attempt_id
    assert third.attempt_id != first.attempt_id
    assert len(journal.read_all()) == 2


def test_remaining_pdf_and_issuer_and_transport_over_gates_removed():
    from company_wiki.automation import narrative_transport_contracts
    from company_wiki.narrative.pdf_parser import parse_pdf_bytes
    from company_wiki.source_catalog import cn_primary_issuer

    sig = inspect.signature(parse_pdf_bytes)
    assert sig.parameters["max_pages"].default >= 5_000
    assert cn_primary_issuer.MAX_PAGES >= 5_000
    assert cn_primary_issuer.MAX_TEXT_CHARACTERS >= 50_000_000
    assert not hasattr(narrative_transport_contracts, "MAX_REQUEST_BYTES")
    assert not hasattr(narrative_transport_contracts, "MAX_RECEIPT_BYTES")
