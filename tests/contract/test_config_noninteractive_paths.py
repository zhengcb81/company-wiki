"""Explicit configuration paths depend only on their declared location."""
from pathlib import Path

import pytest

from company_wiki.source_catalog.config import expand_config_path


@pytest.mark.parametrize("configured", ["absolute", "relative", "project_token", "profile_token"])
def test_explicit_catalog_path_does_not_resolve_home(tmp_path, monkeypatch, configured):
    target = tmp_path / "catalog"
    monkeypatch.setenv("USERPROFILE", str(tmp_path))

    def unavailable_home():
        raise RuntimeError("host has no default home directory")

    monkeypatch.setattr(Path, "home", unavailable_home)
    values = {
        "absolute": str(target),
        "relative": "catalog",
        "project_token": "${PROJECT_ROOT}/catalog",
        "profile_token": "${USER_PROFILE}/catalog",
    }
    assert expand_config_path(values[configured], project_root=tmp_path) == target.resolve()


def test_acquisition_with_explicit_paths_does_not_resolve_home(tmp_path, monkeypatch):
    import json
    import sys

    from company_wiki.source_catalog.acquisition_config import load_acquisition_config

    monkeypatch.setenv("USERPROFILE", str(tmp_path))

    def unavailable_home():
        raise RuntimeError("host has no default home directory")

    monkeypatch.setattr(Path, "home", unavailable_home)
    config = tmp_path / "acquisition.yaml"
    config.write_text(json.dumps({
        "schema_version": "1.1",
        "staging_root": "staging",
        "timeout_seconds": 30,
        "adapters": {
            market: {
                "name": "fixture", "version": "1.0.0", "interface": "json_command_v1",
                "project_root": "${PROJECT_ROOT}", "config_root": None,
                "command": ["${PYTHON_EXECUTABLE}", "-B", "${USER_PROFILE}/fixture.py"],
            }
            for market in ("cn", "hk", "us")
        },
    }), encoding="utf-8")
    loaded = load_acquisition_config(config, project_root=tmp_path)
    assert loaded.staging_root == (tmp_path / "staging").resolve()
    command = loaded.cn.command
    assert command[0] == str(Path(sys.executable).resolve())
    assert Path(command[2]) == tmp_path / "fixture.py"


def _stripped_home_env(*, extra: dict[str, str] | None = None) -> dict[str, str]:
    import os

    repo_src = str(Path(__file__).resolve().parents[2] / "src")
    stripped = {"USERPROFILE", "HOME", "HOMEDRIVE", "HOMEPATH"}
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in stripped
    }
    env["PYTHONPATH"] = repo_src
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["COMPANY_WIKI_NETWORK"] = "blocked"
    env["COMPANY_WIKI_REAL_LLM"] = "0"
    if extra:
        env.update(extra)
    return env


def _run_no_home_subprocess(code: str, *, cwd: Path, args: list[str], extra_env: dict[str, str] | None = None):
    import subprocess
    import sys

    return subprocess.run(
        [sys.executable, "-X", "utf8", "-B", "-c", code, *args],
        cwd=cwd,
        env=_stripped_home_env(extra=extra_env),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _write_catalog_and_acquisition(
    root: Path,
    *,
    catalog_dir: str,
    root_path: str,
    staging_root: str,
    adapter_project_root: str,
    adapter_script: str,
) -> tuple[Path, Path]:
    import json

    catalog_path = root / "catalog.yaml"
    catalog_path.write_text(
        json.dumps({
            "schema_version": "1.0",
            "catalog_dir": catalog_dir,
            "roots": [
                {
                    "root_id": "company_raw",
                    "path": root_path,
                    "kind": "company_raw",
                    "priority": 100,
                }
            ],
        }),
        encoding="utf-8",
    )
    acquisition_path = root / "acquisition.yaml"
    acquisition_path.write_text(
        json.dumps({
            "schema_version": "1.1",
            "staging_root": staging_root,
            "timeout_seconds": 30,
            "adapters": {
                market: {
                    "name": "fixture",
                    "version": "1.0.0",
                    "interface": "json_command_v1",
                    "project_root": adapter_project_root,
                    "config_root": None,
                    "command": ["${PYTHON_EXECUTABLE}", "-B", adapter_script],
                }
                for market in ("cn", "hk", "us")
            },
        }),
        encoding="utf-8",
    )
    return catalog_path, acquisition_path


def test_subprocess_without_home_loads_explicit_catalog_and_acquisition_configs(tmp_path):
    catalog_path, acquisition_path = _write_catalog_and_acquisition(
        tmp_path,
        catalog_dir="${PROJECT_ROOT}/.source_catalog",
        root_path="companies",
        staging_root="staging",
        adapter_project_root="${PROJECT_ROOT}",
        adapter_script="${PROJECT_ROOT}/fixture.py",
    )
    code = """
import sys
from pathlib import Path
from company_wiki.source_catalog.acquisition_config import load_acquisition_config
from company_wiki.source_catalog.config import load_catalog_config

root = Path(sys.argv[1])
cat = load_catalog_config(Path(sys.argv[2]), project_root=root)
acq = load_acquisition_config(Path(sys.argv[3]), project_root=root)
assert cat.catalog_dir == (root / ".source_catalog").resolve()
assert cat.roots[0].path == (root / "companies").resolve()
assert acq.staging_root == (root / "staging").resolve()
assert Path(acq.cn.command[2]) == (root / "fixture.py").resolve()
"""
    proc = _run_no_home_subprocess(
        code,
        cwd=tmp_path,
        args=[str(tmp_path), str(catalog_path), str(acquisition_path)],
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"


@pytest.mark.parametrize(
    ("token_path", "extra_env"),
    [
        ("${USER_PROFILE}/catalog", None),
        ("${USER_PROFILE}/catalog", {"USERPROFILE": ""}),
        ("~/catalog", None),
        ("~/catalog", {"USERPROFILE": ""}),
    ],
)
def test_subprocess_without_home_raises_structured_errors_when_profile_required(
    tmp_path, token_path, extra_env
):
    catalog_path, acquisition_path = _write_catalog_and_acquisition(
        tmp_path,
        catalog_dir=token_path,
        root_path="companies",
        staging_root=token_path,
        adapter_project_root="${PROJECT_ROOT}",
        adapter_script="${PROJECT_ROOT}/fixture.py",
    )
    code = """
import os, sys
from pathlib import Path

if os.name != "nt":
    import pwd
    def _missing_pwuid(_uid):
        raise KeyError("no passwd entry for test uid")
    pwd.getpwuid = _missing_pwuid

from company_wiki.source_catalog.acquisition_config import (
    AcquisitionConfigError,
    load_acquisition_config,
)
from company_wiki.source_catalog.config import CatalogConfigError, load_catalog_config
from company_wiki.source_catalog.config_paths import (
    ConfigPathTokenError,
    expand_tokens,
    project_path,
)

root = Path(sys.argv[1])
token_path = sys.argv[2]
catalog_path = Path(sys.argv[3])
acquisition_path = Path(sys.argv[4])

for fn, expected in (
    (lambda: project_path(expand_tokens(token_path, project_root=root), project_root=root), ConfigPathTokenError),
    (lambda: load_catalog_config(catalog_path, project_root=root), CatalogConfigError),
    (lambda: load_acquisition_config(acquisition_path, project_root=root), AcquisitionConfigError),
):
    try:
        fn()
    except expected as exc:
        assert "user profile directory is unavailable" in str(exc), str(exc)
    else:
        raise AssertionError(f"expected {expected.__name__} to be raised")
"""
    proc = _run_no_home_subprocess(
        code,
        cwd=tmp_path,
        args=[str(tmp_path), token_path, str(catalog_path), str(acquisition_path)],
        extra_env=extra_env,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"


def test_model_runtime_and_financial_statements_handle_missing_home_lazily(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "models.yaml").write_text(
        "schema_version: company-wiki-models/1\n"
        "providers:\n"
        "  deepseek:\n"
        "    model: test-model\n"
        "    base_url: https://example.invalid\n"
        "    api_key_env: DEEPSEEK_API_KEY\n"
        "  minimax:\n"
        "    model: test-mini\n"
        "    base_url: https://example.invalid\n"
        "    api_key_env: MINIMAX_API_KEY\n"
        "  mimo:\n"
        "    model: test-mimo\n"
        "    base_url: https://example.invalid\n"
        "    api_key_env: MIMO_API_KEY\n",
        encoding="utf-8",
    )
    (tmp_path / "config.yaml").write_text(
        "llm:\n  provider: deepseek\nsearch:\n  engine: tavily\n  tavily_api_key: test\n",
        encoding="utf-8",
    )
    code = """
import io, json, os, sys
from pathlib import Path

if os.name != "nt":
    import pwd
    def _missing_pwuid(_uid):
        raise KeyError("no passwd entry for test uid")
    pwd.getpwuid = _missing_pwuid

from company_wiki.model_config import ModelConfigError, load_model_profiles
from company_wiki.runtime_config import Config
from company_wiki.source_catalog.financial_statements import command as fs_command

root = Path(sys.argv[1])

# Explicit paths succeed with no home directory.
os.environ["WIKI_ROOT"] = str(root)
profiles = load_model_profiles(root / "config.yaml")
assert "deepseek" in profiles
cfg = Config.load(root / "config.yaml", validation_scope="llm")
assert cfg.paths.wiki_root == root

# Leading ~ raises structured ModelConfigError / ValueError / exit 2 envelope.
os.environ["WIKI_ROOT"] = "~/missing-home"
try:
    load_model_profiles(None)
except ModelConfigError as exc:
    assert "user profile directory is unavailable" in str(exc)
else:
    raise AssertionError("expected ModelConfigError")

tilde_cfg = root / "tilde.yaml"
tilde_cfg.write_text("paths:\\n  wiki_root: '~/missing-home'\\n", encoding="utf-8")
os.environ.pop("WIKI_ROOT", None)
try:
    Config.load(tilde_cfg)
except ValueError as exc:
    assert "user profile directory is unavailable" in str(exc)
else:
    raise AssertionError("expected ValueError")

sys.stdin = io.StringIO(json.dumps({
    "schema_version": "financial-statements-request/1",
    "company_query": "600000",
    "market": "CN",
    "statements": ["income_statement"],
    "as_of_date": "2026-08-01",
    "all_history": True,
    "intent": "reuse_only",
}))
out = io.StringIO()
sys.stdout = out
rc = fs_command.execute(["--wiki-root", "~/missing-home"])
assert rc == 2, rc
envelope = json.loads(out.getvalue())
assert envelope["status"] == "config_error"
assert "user profile directory is unavailable" in envelope["error"]
"""
    proc = _run_no_home_subprocess(
        code,
        cwd=tmp_path,
        args=[str(tmp_path)],
        extra_env={"DEEPSEEK_API_KEY": "fixture-key"},
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
