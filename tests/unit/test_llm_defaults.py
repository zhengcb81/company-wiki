"""Provider/default/fallback contracts; no test may contact a real endpoint."""

import json
import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from config import Config, LLMConfig, LLMFallbackConfig
from company_wiki.config import LLMConfig as TypedLLMConfig
from llm_client import LLMClient


@pytest.mark.unit
def test_project_dotenv_managed_keys_preserve_deepseek_environment(
    tmp_path: Path, monkeypatch
) -> None:
    import config as config_module

    (tmp_path / ".env").write_text(
        "MINIMAX_API_KEY=test-file-minimax\n"
        "MIMO_API_KEY=test-file-mimo\n"
        "DEEPSEEK_API_KEY=test-file-deepseek\n"
        "TAVILY_API_KEY=test-file-tavily\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config_module, "WIKI_ROOT", tmp_path)
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED", raising=False)
    monkeypatch.setenv("MINIMAX_API_KEY", "test-stale-minimax")
    monkeypatch.setenv("MIMO_API_KEY", "test-stale-mimo")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-stale-deepseek")
    monkeypatch.setenv("TAVILY_API_KEY", "test-inherited-tavily")

    config_module._load_dotenv()

    assert os.environ["MINIMAX_API_KEY"] == "test-file-minimax"
    assert os.environ["MIMO_API_KEY"] == "test-file-mimo"
    assert os.environ["DEEPSEEK_API_KEY"] == "test-stale-deepseek"
    assert os.environ["TAVILY_API_KEY"] == "test-inherited-tavily"


@pytest.mark.unit
def test_primary_and_secondary_defaults_are_exact() -> None:
    llm = LLMConfig()

    assert llm.provider == "minimax"
    assert llm.model == "MiniMax-M3.1-Flash"
    assert llm.base_url == "https://api.minimaxi.com/v1"
    assert llm.api_key_env == "MINIMAX_API_KEY"
    assert llm.temperature == 1.0

    assert llm.fallback.provider == "glm"
    assert llm.fallback.model == "glm-5.3-flash"
    assert llm.fallback.base_url == "https://api.z.ai/api/coding/paas/v4"
    assert llm.fallback.api_key_env == "ZAI_API_KEY"
    assert llm.fallback.usage_scope == "general"

    assert [entry.provider for entry in (llm.fallbacks or [])] == ["glm", "mimo"]
    assert llm.fallbacks[1].model == "mimo-v2.6-flash"
    assert llm.fallbacks[1].base_url == "https://token-plan-cn.xiaomimimo.com/v1"
    assert llm.fallbacks[1].api_key_env == "MIMO_API_KEY"
    assert llm.fallbacks[1].usage_scope == "general"


@pytest.mark.unit
def test_typed_package_config_uses_same_primary_default() -> None:
    llm = TypedLLMConfig()
    assert llm.provider == "minimax"
    assert llm.model == "MiniMax-M3.1-Flash"
    assert llm.base_url == "https://api.minimaxi.com/v1"
    assert llm.temperature == 1.0
    assert llm.fallback.provider == "glm"
    assert llm.fallback.model == "glm-5.3-flash"
    assert llm.fallback.usage_scope == "general"
    assert [entry.provider for entry in (llm.fallbacks or [])] == ["glm", "mimo"]


@pytest.mark.unit
def test_llm_secrets_are_environment_only(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("MINIMAX_API_KEY", "env-minimax-test")
    monkeypatch.setenv("ZAI_API_KEY", "env-glm-test")
    monkeypatch.setenv("MIMO_API_KEY", "env-mimo-test")
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        """
llm:
  provider: minimax
  api_key: test-must-not-be-loaded
  fallback:
    provider: glm
    api_key: test-must-not-be-loaded-either
  fallbacks:
    - provider: glm
      api_key: test-must-not-be-loaded-glm
    - provider: mimo
      api_key: test-must-not-be-loaded-mimo
""",
        encoding="utf-8",
    )

    config = Config.load(config_path)

    assert config.llm.api_key == "env-minimax-test"
    assert config.llm.fallback.api_key == "env-glm-test"
    assert [entry.api_key for entry in (config.llm.fallbacks or [])] == [
        "env-glm-test",
        "env-mimo-test",
    ]
    serialized = json.dumps(config.to_dict(), ensure_ascii=False)
    assert "env-minimax-test" not in serialized
    assert "env-glm-test" not in serialized
    assert "env-mimo-test" not in serialized
    assert "must-not-be-loaded" not in serialized


@pytest.mark.unit
def test_ordered_fallback_chain_minimax_glm_mimo_for_research(monkeypatch) -> None:
    monkeypatch.setenv("MINIMAX_API_KEY", "primary-test")
    monkeypatch.setenv("ZAI_API_KEY", "secondary-glm-test")
    monkeypatch.setenv("MIMO_API_KEY", "tertiary-mimo-test")
    config = Config._build_config({}, Path.cwd())

    client = LLMClient(config=config, workload="research")

    assert client.provider == "minimax"
    assert client.fallback_client is not None
    assert client.fallback_client.provider == "glm"
    assert client.fallback_client.model == "glm-5.3-flash"
    assert [(c.provider, c.model) for c in client.fallback_clients] == [
        ("glm", "glm-5.3-flash"),
        ("mimo", "mimo-v2.6-flash"),
    ]
    assert client.fallback_status == "ready"


@pytest.mark.unit
def test_coding_only_scope_cannot_be_restored_silently() -> None:
    config = Config(
        llm=LLMConfig(fallback=LLMFallbackConfig(usage_scope="coding_only"))
    )

    with pytest.raises(ValueError, match="usage_scope"):
        config.validate(strict=False)


@pytest.mark.unit
def test_ordered_fallback_chain_works_for_coding_and_skips_missing_key(monkeypatch) -> None:
    monkeypatch.setenv("MINIMAX_API_KEY", "primary-test")
    monkeypatch.delenv("ZAI_API_KEY", raising=False)
    monkeypatch.setenv("MIMO_API_KEY", "tertiary-mimo-test")
    config = Config._build_config({}, Path.cwd())

    client = LLMClient(config=config, workload="coding")

    assert client.fallback_client is not None
    assert client.fallback_client.provider == "mimo"
    assert client.fallback_client.model == "mimo-v2.6-flash"
    assert [c.provider for c in client.fallback_clients] == ["mimo"]


@pytest.mark.unit
def test_chat_with_retry_traverses_three_tier_fallback_chain(monkeypatch) -> None:
    from llm_client import LLMResponse

    monkeypatch.setenv("MINIMAX_API_KEY", "primary-test")
    monkeypatch.setenv("ZAI_API_KEY", "secondary-glm-test")
    monkeypatch.setenv("MIMO_API_KEY", "tertiary-mimo-test")
    config = Config._build_config({}, Path.cwd())
    client = LLMClient(config=config, workload="research")
    calls: list[str] = []

    def fail_primary(*args, **kwargs):
        calls.append("minimax")
        return LLMResponse(provider="minimax", model="MiniMax-M3.1-Flash", success=False, error="p-err")

    def fail_glm(*args, **kwargs):
        calls.append("glm")
        return LLMResponse(provider="glm", model="glm-5.3-flash", success=False, error="g-err")

    def ok_mimo(*args, **kwargs):
        calls.append("mimo")
        return LLMResponse(provider="mimo", model="mimo-v2.6-flash", content="ok-from-mimo", success=True)

    monkeypatch.setattr(client, "chat", fail_primary)
    monkeypatch.setattr(client.fallback_clients[0], "chat", fail_glm)
    monkeypatch.setattr(client.fallback_clients[1], "chat", ok_mimo)

    resp = client.chat_with_retry("hello", max_retries=1)
    assert resp.success is True
    assert resp.provider == "mimo"
    assert resp.content == "ok-from-mimo"
    assert calls == ["minimax", "glm", "mimo"]

    # When GLM (#2) succeeds, MiMo (#3) is never called.
    calls.clear()

    def ok_glm(*args, **kwargs):
        calls.append("glm")
        return LLMResponse(provider="glm", model="glm-5.3-flash", content="ok-from-glm", success=True)

    monkeypatch.setattr(client.fallback_clients[0], "chat", ok_glm)
    resp2 = client.chat_with_retry("hello", max_retries=1)
    assert resp2.success is True
    assert resp2.provider == "glm"
    assert resp2.content == "ok-from-glm"
    assert calls == ["minimax", "glm"]


@pytest.mark.unit
def test_contradictory_fallback_and_fallbacks_list_rejected(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        """
llm:
  provider: minimax
  fallback:
    provider: mimo
  fallbacks:
    - provider: glm
    - provider: mimo
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="llm.fallback.provider must match llm.fallbacks\\[0\\].provider"):
        Config.load(config_path)


@pytest.mark.unit
@pytest.mark.parametrize("provider", ["minimax", "mimo"])
def test_modern_openai_compatible_providers_use_max_completion_tokens(provider: str) -> None:
    client = LLMClient(provider=provider, api_key="test-only")
    sdk = MagicMock()
    choice = MagicMock()
    choice.message.content = "ok"
    choice.message.reasoning_content = ""
    choice.finish_reason = "stop"
    response = MagicMock(choices=[choice], usage=None)
    sdk.chat.completions.create.return_value = response
    client._sdk_client = sdk

    result = client.chat("test", max_tokens=123)

    assert result.success
    kwargs = sdk.chat.completions.create.call_args.kwargs
    assert kwargs["max_completion_tokens"] == 123
    assert "max_tokens" not in kwargs
