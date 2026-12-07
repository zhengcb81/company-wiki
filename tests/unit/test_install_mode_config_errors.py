"""Unit tests for OI-1/OI-2/OI-3 install-mode configuration error paths."""

from __future__ import annotations

from pathlib import Path

import pytest

from company_wiki import model_config, resource_budget, runtime_config


def test_oi1_runtime_config_names_wiki_root_when_models_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    missing_root = tmp_path / "missing-wiki-root"
    missing_repo = tmp_path / "missing-repo" / "config" / "models.yaml"
    monkeypatch.setenv("WIKI_ROOT", str(missing_root))
    monkeypatch.setattr(runtime_config, "repository_models_path", lambda: missing_repo)

    with pytest.raises(ValueError, match="WIKI_ROOT") as exc_info:
        runtime_config._load_model_profiles()

    message = str(exc_info.value)
    assert str(missing_root / "config" / "models.yaml") in message
    assert str(missing_repo) in message


def test_oi1_runtime_config_resolves_wiki_root_and_reports_missing_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    absent_install = tmp_path / "installed-site-packages-root"
    root = tmp_path / "wiki-root"
    root.mkdir()
    missing_config = root / "config.yaml"
    monkeypatch.setattr(runtime_config, "WIKI_ROOT", absent_install)
    monkeypatch.setenv("WIKI_ROOT", str(root))

    assert runtime_config.project_config_path() == missing_config

    with pytest.raises(ValueError, match="WIKI_ROOT") as exc_info:
        runtime_config.Config.load(None)

    assert str(missing_config) in str(exc_info.value)


def test_oi2_model_config_resolves_and_reports_wiki_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    missing_root = tmp_path / "absent-wiki-root"
    missing_repo = tmp_path / "absent-repo" / "config" / "models.yaml"
    monkeypatch.setenv("WIKI_ROOT", str(missing_root))
    monkeypatch.setattr(model_config, "repository_models_path", lambda: missing_repo)

    with pytest.raises(model_config.ModelConfigError, match="WIKI_ROOT") as exc_info:
        model_config.load_model_profiles()

    message = str(exc_info.value)
    assert str(missing_root / "config" / "models.yaml") in message
    assert str(missing_repo) in message

    present_root = tmp_path / "present-wiki-root"
    models_yaml = present_root / "config" / "models.yaml"
    models_yaml.parent.mkdir(parents=True)
    models_yaml.write_text(
        "schema_version: company-wiki-models/1\n"
        "providers:\n"
        "  demo:\n"
        "    api_key_env: DEMO_API_KEY\n"
        "    model: demo-model\n"
        "    base_url: https://example.invalid/v1\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("WIKI_ROOT", str(present_root))

    assert model_config.models_path_for(None) == models_yaml
    profiles = model_config.load_model_profiles()
    assert profiles["demo"].model == "demo-model"


def test_oi3_resource_budget_names_env_var_and_honors_explicit_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing_default = tmp_path / "absent-default" / "config" / "resource_budget.yaml"
    monkeypatch.delenv("COMPANY_WIKI_BUDGET_CONFIG", raising=False)
    monkeypatch.setattr(
        resource_budget,
        "budget_policy_path",
        lambda policy_path=None: Path(policy_path) if policy_path is not None else missing_default,
    )

    with pytest.raises(ValueError, match="COMPANY_WIKI_BUDGET_CONFIG") as exc_info:
        resource_budget.load_budget_policy()

    assert str(missing_default) in str(exc_info.value)

    explicit_missing = tmp_path / "explicit-missing.yaml"
    monkeypatch.setenv("COMPANY_WIKI_BUDGET_CONFIG", str(explicit_missing))
    with pytest.raises(FileNotFoundError, match=r"explicit-missing\.yaml"):
        resource_budget.load_budget_policy(explicit_missing)
