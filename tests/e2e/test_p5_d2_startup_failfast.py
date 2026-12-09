"""D2: startup validation and bad configuration fail fast, before any write.

The positive case proves an explicit path needs no user profile at all.  The
negative cases prove that a configuration which *does* need the user root, a
malformed YAML document, and a missing required option all fail before the
catalog database is created, record a structured rotating-log event, and never
write into the user home.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from support.p5_e2e_harness import (
    CANONICAL_BROWSER,
    SOURCE_CATALOG,
    SOURCE_QUERY,
    company_root,
    decode,
    json_stdout,
    p5_environment,
    run_module,
    seed_company_documents,
    write_catalog_config,
)

pytestmark = [pytest.mark.e2e]


def _log_text(state_root: Path) -> str:
    logs = state_root / "company-wiki" / "logs"
    if not logs.is_dir():
        return ""
    return "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in sorted(logs.glob("*.log"))
        if path.is_file()
    )


def _home_files(home: Path) -> list[str]:
    return [str(path.relative_to(home)) for path in home.rglob("*") if path.is_file()]


def test_an_explicit_configuration_needs_no_user_profile(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    write_catalog_config(project, company_root(project))
    seed_company_documents(project, "ACME", {"note.md": "# notice\n\nbody\n"})
    config = project / "config" / "source_catalog.yaml"
    environment = p5_environment(tmp_path / "env", blank_user_home=True)

    done = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert done.returncode == 0, decode(done.stderr)
    report = json_stdout(done)
    assert report["files_hashed"] == 1
    assert (project / ".source_catalog" / "catalog.sqlite3").is_file()


def test_a_user_root_token_without_a_profile_fails_before_creating_the_catalog(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    write_catalog_config(
        project,
        [{"root_id": "company_raw", "kind": "company_raw", "path": "${USER_PROFILE}/companies"}],
    )
    seed_company_documents(project, "ACME", {"note.md": "# notice\n\nbody\n"})
    config = project / "config" / "source_catalog.yaml"
    environment = p5_environment(tmp_path / "env", blank_user_home=True)

    done = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert done.returncode == 1, decode(done.stderr)
    assert done.stdout.strip() == b""
    assert not (project / ".source_catalog").exists(), "the catalog database must not exist after a config failure"

    log = _log_text(tmp_path / "env" / "state")
    assert "CatalogConfigError" in log
    assert "ConfigPathTokenError" in log
    assert "user profile directory is unavailable" in log
    assert "Traceback" not in log
    assert _home_files(tmp_path / "env" / "home") == []


def test_malformed_yaml_fails_before_the_first_write_and_is_logged(tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "config").mkdir(parents=True)
    config = write_catalog_config(
        project, [], raw_text="schema_version: [unclosed\nroots: !!workspace\n"
    )
    environment = p5_environment(tmp_path / "env")

    done = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert done.returncode == 1, decode(done.stderr)
    assert done.stdout.strip() == b""
    assert decode(done.stderr) == ""
    assert not (project / ".source_catalog").exists()

    log = _log_text(tmp_path / "env" / "state")
    assert "CatalogConfigError" in log
    assert "invalid catalog YAML" in log
    assert _home_files(tmp_path / "env" / "home") == []


def test_a_configuration_missing_required_keys_is_refused(tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "config").mkdir(parents=True)
    config = write_catalog_config(project, [], raw_text='{"schema_version": "1.0"}')
    environment = p5_environment(tmp_path / "env")

    done = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert done.returncode == 1, decode(done.stderr)
    assert not (project / ".source_catalog").exists()
    log = _log_text(tmp_path / "env" / "state")
    assert "must contain schema_version/catalog_dir/roots fields" in log


def test_a_missing_required_path_option_exits_two(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    environment = p5_environment(tmp_path / "env")

    done = run_module(SOURCE_QUERY, [], cwd=project, environment=environment, stdin=b"{}")
    assert done.returncode == 2, decode(done.stderr)
    refusal = json.loads(decode(done.stdout).strip())
    assert refusal["status"] == "blocked"
    assert refusal["reason"] == "invalid_request"
    assert not (project / ".source_catalog").exists()


def test_a_user_root_requirement_is_a_structured_exit_two_on_a_json_transport(tmp_path: Path) -> None:
    """A JSON transport must answer a user-root failure with exit 2 and one JSON line."""
    project = tmp_path / "project"
    project.mkdir()
    write_catalog_config(
        project,
        [{"root_id": "company_raw", "kind": "company_raw", "path": "${USER_PROFILE}/companies"}],
    )
    config = project / "config" / "source_catalog.yaml"
    environment = p5_environment(tmp_path / "env", blank_user_home=True)

    done = run_module(
        CANONICAL_BROWSER,
        ["--config", str(config)],
        cwd=project,
        environment=environment,
        stdin=json.dumps(
            {
                "schema_version": "company-wiki-canonical-document-browse-request/1",
                "canonical_entity_id": "ENT_00000000-0000-4000-8000-000000000000",
                "as_of": "2026-12-31T00:00:00Z",
            }
        ).encode("utf-8"),
    )
    assert done.returncode == 2, decode(done.stderr)
    assert done.stdout.strip() == b""
    refusal = json.loads(decode(done.stderr).strip().splitlines()[-1])
    assert refusal["state"] == "unavailable"
    assert refusal["schema_version"] == "company-wiki-canonical-document-browse/1"
    assert not (project / ".source_catalog").exists()
    assert _home_files(tmp_path / "env" / "home") == []


def test_a_missing_explicit_config_file_is_reported_not_silently_defaulted(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    environment = p5_environment(tmp_path / "env")
    absent = project / "config" / "source_catalog.yaml"

    done = run_module(SOURCE_CATALOG, ["--config", str(absent), "scan"], cwd=project, environment=environment)
    assert done.returncode == 1, decode(done.stderr)
    assert not (project / ".source_catalog").exists()
    log = _log_text(tmp_path / "env" / "state")
    assert "FileNotFoundError" in log or "No such file" in log or "找不到" in log
    assert _home_files(tmp_path / "env" / "home") == []
