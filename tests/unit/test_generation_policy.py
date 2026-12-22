"""Isolated contract probe; no provider calls or production YAML writes."""
import json
from types import SimpleNamespace

import pytest
import yaml

from config import Config
from company_wiki.automation.narrative_http_model import (
    NarrativeHTTPModel,
    model_options_from_config,
)
from company_wiki.automation.narrative_model import NarrativeModelRequest
from support.narrative_model_request_fixture import selection


@pytest.fixture
def configured(tmp_path, monkeypatch):
    for name in ("MINIMAX_API_KEY", "MIMO_API_KEY", "DEEPSEEK_API_KEY"):
        monkeypatch.setenv(name, "local-fixture-key-not-a-credential")
    path = tmp_path / "config.yaml"

    def load(llm, provider=None):
        path.write_text(yaml.safe_dump({"llm": llm}), encoding="utf-8")
        original = path.read_bytes()
        config = Config.load(path, llm_provider=provider)
        assert path.read_bytes() == original
        return config

    return load


@pytest.mark.parametrize("route", ["primary", "fallback", "explicit"])
def test_narrative_policy_reaches_wire_for_each_configured_selection(configured, route):
    llm = {
        "provider": "deepseek" if route == "primary" else "minimax",
        "max_tokens": 8192,
        "generation_policy": {"deepseek": {"narrative": {"thinking": "disabled"}}},
    }
    if route == "fallback":
        llm["fallback"] = {
            "provider": "deepseek", "model": "configured-deepseek-model",
            "base_url": "https://configured.example/v1", "enabled": True,
        }
    config = configured(llm, None if route == "primary" else "deepseek")
    options = model_options_from_config(config.llm)
    assert options["max_output_tokens"] == 8192
    assert options["model_id"] == config.llm.model
    assert options["endpoint"] == config.llm.base_url.rstrip("/") + "/chat/completions"
    assert options.get("thinking") == "disabled"
    body = json.loads(NarrativeHTTPModel(**options).request_bytes(
        NarrativeModelRequest.from_selection(selection())))
    assert body["thinking"] == {"type": "disabled"}
    assert body["max_tokens"] == 8192
    assert "local-fixture-key" not in json.dumps(body)


def test_omitted_policy_preserves_existing_wire(configured):
    config = configured({"provider": "deepseek", "max_tokens": 8192})
    options = model_options_from_config(config.llm)
    body = json.loads(NarrativeHTTPModel(**options).request_bytes(
        NarrativeModelRequest.from_selection(selection())))
    assert "thinking" not in options and "thinking" not in body


def test_deepseek_policy_does_not_change_primary_or_mimo(configured):
    config = configured({
        "provider": "minimax",
        "generation_policy": {"deepseek": {"narrative": {"thinking": "disabled"}}},
    })
    for llm in (config.llm, config.llm_for_provider("mimo")):
        options = model_options_from_config(llm)
        body = json.loads(NarrativeHTTPModel(**options).request_bytes(
            NarrativeModelRequest.from_selection(selection())))
        assert "thinking" not in options and "thinking" not in body


def test_purpose_policy_is_fresh_and_provider_scoped(configured):
    config = configured({
        "provider": "deepseek",
        "generation_policy": {
            "deepseek": {
                "general": {"reasoning_effort": "low"},
                "research": {"thinking": "enabled", "reasoning_effort": "max"},
                "narrative": {"thinking": "disabled"},
            },
        },
    })
    narrative = config.llm.generation_options("narrative")
    assert narrative == {"thinking": {"type": "disabled"}, "reasoning_effort": "low"}
    narrative["thinking"]["type"] = "enabled"
    assert config.llm.generation_options("narrative")["thinking"] == {"type": "disabled"}
    assert config.llm.generation_options("research") == {
        "thinking": {"type": "enabled"}, "reasoning_effort": "max",
    }
    options = model_options_from_config(config.llm, purpose="research")
    assert options["thinking"] == "enabled" and options["reasoning_effort"] == "max"


def test_minimax_m31_rejects_disabled_thinking_before_http(configured):
    config = configured({
        "provider": "minimax",
        "generation_policy": {"minimax": {"narrative": {"thinking": "disabled"}}},
    })

    with pytest.raises(ValueError, match="MINIMAX_M3_1_FLASH_THINKING_CANNOT_BE_DISABLED"):
        model_options_from_config(config.llm)


def test_minimax_m31_narrative_uses_configured_supported_effort(configured):
    config = configured({
        "provider": "minimax",
        "generation_policy": {
            "minimax": {"narrative": {"reasoning_effort": "low"}},
        },
    })

    options = model_options_from_config(config.llm)
    body = json.loads(NarrativeHTTPModel(**options).request_bytes(
        NarrativeModelRequest.from_selection(selection())))
    assert options["reasoning_effort"] == body["reasoning_effort"] == "low"
    assert "thinking" not in options and "thinking" not in body


@pytest.mark.parametrize("policy", [
    [], None, {"deepsek": {}}, {"deepseek": []}, {"deepseek": {"narrative": []}},
    {"deepseek": {"narrative": {"unknown_option": "low"}}},
    {"deepseek": {"narrative": {"thinking": True}}},
    {"deepseek": {"narrative": {"thinking": "adaptive"}}},
    {"deepseek": {"narrative": {"reasoning_effort": "unbounded"}}},
])
def test_invalid_policy_is_named_before_transport(configured, policy):
    with pytest.raises(ValueError, match="generation_policy"):
        configured({"provider": "deepseek", "generation_policy": policy})


def test_narrative_http_model_uses_selected_generation_configuration(configured):
    config = configured({
        "provider": "minimax", "max_tokens": 8192, "temperature": 0.7,
        "fallback": {
            "provider": "deepseek", "model": "configured-deepseek-model",
            "base_url": "https://configured.example/v1", "enabled": True,
        },
        "generation_policy": {"deepseek": {
            "narrative": {"thinking": "disabled", "reasoning_effort": "low"},
        }},
    })
    selected = config.llm_for_provider("deepseek")
    body = json.loads(NarrativeHTTPModel(**model_options_from_config(selected)).request_bytes(
        NarrativeModelRequest.from_selection(selection())))
    assert body["thinking"] == {"type": "disabled"}
    assert body["reasoning_effort"] == "low"
    assert body["max_tokens"] == 8192


def test_batch_identity_tracks_thinking_and_effort_without_changing_source(configured):
    from company_wiki.automation.narrative_batch_request import NarrativeBatchRequest
    llm = {"provider": "deepseek", "max_tokens": 8192}
    original = model_options_from_config(configured(llm).llm)
    request = {
        "schema_version": "narrative-batch-request/1", "run_id": "generation-test",
        "sources": [selection().source_ref.to_dict()], "profile": "P1",
        "max_seconds": 30, "max_tokens": 60000, "max_cost_usd": "0.10",
        "model": original,
        "max_persistent_bytes": 33554432, "max_scratch_bytes": 67108864,
        "pricing": {"version": "fixture", "input_micro_usd_per_million_tokens": 1,
                    "output_micro_usd_per_million_tokens": 1},
    }
    old = NarrativeBatchRequest.from_dict(request)
    llm["generation_policy"] = {"deepseek": {"narrative": {
        "thinking": "enabled", "reasoning_effort": "low",
    }}}
    request["model"] = model_options_from_config(configured(llm).llm)
    changed = NarrativeBatchRequest.from_dict(request)
    assert changed.input_hash != old.input_hash
    assert changed.sources == old.sources
    request["model"]["reasoning_effort"] = "max"
    assert NarrativeBatchRequest.from_dict(request).input_hash != changed.input_hash


@pytest.mark.parametrize("provider,thinking", [
    ("mimo", "disabled"), ("minimax", "adaptive"), ("openai", "enabled"),
])
def test_explicit_adapter_options_are_config_not_verification_permission(configured, provider, thinking):
    config = configured({
        "provider": provider,
        "generation_policy": {provider: {"narrative": {"thinking": thinking}}},
    })
    body = json.loads(NarrativeHTTPModel(**model_options_from_config(config.llm)).request_bytes(
        NarrativeModelRequest.from_selection(selection())))
    assert body["thinking"] == {"type": thinking}
    assert config.llm_for_provider("deepseek").generation_options("narrative") == {}
    assert "local-fixture-key" not in json.dumps(body)
