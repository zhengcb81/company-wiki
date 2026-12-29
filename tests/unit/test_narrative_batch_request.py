"""Explicit, finite requests normalize to one reproducible execution identity."""

from copy import deepcopy

import pytest

from company_wiki.automation.models import canonical_json_hash
from company_wiki.source_contract import source_id_for_sha256


def _fingerprint(req) -> str:
    return canonical_json_hash(req.to_dict())


def _request():
    return {
        "schema_version": "narrative-batch-request/1", "run_id": "sample-run",
        "sources": [{"schema_version": "2.0", "document_id": "doc-1",
            "source_id": source_id_for_sha256("a" * 64), "content_sha256": "a" * 64,
            "byte_size": 100, "mime_type": "text/plain"}],
        "profile": "P2", "max_seconds": 30, "max_tokens": 60000, "max_cost_usd": "0.10",
        "model": {"model_id": "model", "endpoint": "https://example.org/chat/completions", "api_key_env": "MODEL_TEST_KEY"},
        "pricing": {"version": "test-rates/2026-10-03", "input_micro_usd_per_million_tokens": 300000, "output_micro_usd_per_million_tokens": 1200000},
    }


def _parse(value):
    from company_wiki.automation.narrative_batch_request import NarrativeBatchRequest
    return NarrativeBatchRequest.from_dict(value)


def test_exact_sources_are_folded_and_money_is_integer_micro_usd():
    raw = _request()
    expected = _parse(raw)
    raw["sources"].append(deepcopy(raw["sources"][0]))
    actual = _parse(raw)
    assert len(actual.sources) == 1
    assert actual.max_micro_usd == 100000
    assert _fingerprint(actual) == _fingerprint(expected)
    assert actual.model_options["max_output_tokens"] == 2400


@pytest.mark.parametrize("field,value", [("sources", []), ("profile", "P8"), ("max_seconds", 0), ("max_seconds", float("inf")), ("max_tokens", True), ("max_tokens", -1), ("max_cost_usd", "NaN"), ("max_cost_usd", "-1"), ("max_cost_usd", "0.0000009"), ("schema_version", "2"), ("run_id", " ")])
def test_invalid_finite_request_is_refused_before_materializing_jobs(field, value):
    raw = _request()
    raw[field] = value
    with pytest.raises(ValueError):
        _parse(raw)


def test_zero_cost_allows_a_run_that_can_skip_but_will_not_fund_a_paid_attempt():
    raw = _request()
    raw["max_cost_usd"] = "0"
    assert _parse(raw).max_micro_usd == 0


def test_changes_of_prompt_model_pricing_or_limits_do_not_reuse_a_run_hash():
    original = _fingerprint(_parse(_request()))
    for field, value in [("max_tokens", 10), ("profile", "P4")]:
        raw = _request()
        raw[field] = value
        assert _fingerprint(_parse(raw)) != original
    raw = _request()
    raw["model"]["model_id"] = "different-model"
    assert _fingerprint(_parse(raw)) != original
    raw = _request()
    raw["pricing"]["version"] = "different-rates"
    assert _fingerprint(_parse(raw)) != original


def test_secret_values_are_never_accepted_as_runtime_options():
    raw = _request()
    raw["model"]["api_key"] = "synthetic-secret-value"
    with pytest.raises(ValueError) as error:
        _parse(raw)
    assert "synthetic-secret-value" not in str(error.value)


def test_conflicting_ref_for_the_same_document_is_refused():
    raw = _request()
    second = deepcopy(raw["sources"][0])
    second.update(content_sha256="b" * 64, source_id=source_id_for_sha256("b" * 64))
    raw["sources"].append(second)
    with pytest.raises(ValueError):
        _parse(raw)


def test_normalized_request_can_be_serialized_and_resumed_without_hash_drift():
    request = _parse(_request())
    resumed = _parse(request.to_dict())
    assert _fingerprint(resumed) == _fingerprint(request)
    assert resumed.max_micro_usd == request.max_micro_usd


@pytest.mark.parametrize("schema", ("1", "2"))
@pytest.mark.parametrize("seconds", (90, 90.0, 90.25))
def test_programmatic_finite_duration_roundtrip_preserves_normalized_intent(schema, seconds):
    from dataclasses import replace
    import json
    raw = _request()
    if schema == "2":
        raw["schema_version"] = "narrative-batch-request/2"
        raw["items"] = [{"kind": "raw", "source_ref": ref} for ref in raw.pop("sources")]
    request = replace(_parse(raw), max_seconds=seconds)
    resumed = _parse(json.loads(json.dumps(request.to_dict())))
    assert _fingerprint(resumed) == _fingerprint(request)
    assert _fingerprint(_parse({**request.to_dict(), "max_seconds": seconds + 1})) != _fingerprint(request)
