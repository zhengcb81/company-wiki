"""Real CWP CLI -> isolated fake provider; originals and temp baseline preserved."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import pytest


from support.acquisition_cli_fixture import RAW_BODY, fixture_root

def cli(root: Path, mode: str, *, latest=False, v2=False, close_gap=False):
    catalog, acquisition, log = fixture_root(root, mode)
    args = [sys.executable, "-X", "utf8", "-B", "-m", "company_wiki.source_catalog.cli", "--config", str(catalog),
        "close-gap" if close_gap else "ensure", "--entity", "Fixture", "--market", "US", "--security-id", "FIXTURE",
        "--document-kind", "annual_report", "--fiscal-year", "2025", "--as-of-date", "2026-10-09",
        # The fixture adapter times out after 5 seconds on its hanging routes.
        # Leave the operation enough time to reach fetch after discovery.
        "--max-download-bytes", "10000", "--max-download-seconds", "15", "--max-download-cost-usd", "1",
        "--acquisition-config", str(acquisition)]
    if not close_gap:
        args += ["--allow-download"]
    else:
        binding = root / "binding.json"
        binding.write_text(json.dumps({"provider": "sec", "allowed_accessions": ["accession-one"]}), encoding="utf-8")
        args += ["--binding-file", str(binding)]
    if latest:
        args += ["--mode", "latest_as_of"]
    if v2:
        args += ["--source-ref-v2"]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2]/"src")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return args, env, log


@pytest.mark.parametrize("mode,code,started,complete,byte_count", [
    ("discover-fail", "upstream_unavailable", True, True, 17),
    ("missing-security", "acquisition_validation_failed", True, True, 17),
    ("retry-fail", "upstream_unavailable", True, True, 17+9+18+27),
    ("timeout-checkpoint", "adapter_timeout", True, False, 17+19),
    # Discovery already proved target execution, so whole-operation started remains true.
    ("timeout-unknown", "adapter_timeout", True, False, 17),
    ("output", "adapter_output_limit", True, False, 17+19),
    ("bad-receipt", "acquisition_validation_failed", True, True, 17+len(RAW_BODY)),
])
def test_real_cli_failure_proofs_and_cleanup(tmp_path, mode, code, started, complete, byte_count):
    assert not list(tmp_path.iterdir())
    with TemporaryDirectory(prefix="failure-", dir=tmp_path) as temporary:
        root = Path(temporary)
        args, env, log = cli(root, mode)
        result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", env=env, timeout=25, check=False)
        assert result.returncode == 1, (result.stdout, result.stderr)
        value = json.loads(result.stderr)
        dto = value["acquisition_failure"]
        assert dto["code"] == code
        assert dto["provider_started"] is started and dto["usage_complete"] is complete
        assert dto["acquisition_usage"]["response_bytes"] == byte_count
        assert dto["usage_scope"] == "operation"
        assert "secret" not in json.dumps(dto) and "staged_path" not in json.dumps(dto)
        calls = log.read_text().splitlines()
        assert calls.count("fetch") == (3 if mode == "retry-fail" else 0 if mode in {"discover-fail", "missing-security"} else 1)
        assert not list((root/"companies").rglob("*.txt"))
        assert not list((root/"staging").rglob("*.txt"))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("mode,expected_fee", [("ok", "0.01"), ("missing-receipt", None)])
def test_default_zero_limit_preserves_an_overage_or_unknown_provider_fee(tmp_path, mode, expected_fee):
    with TemporaryDirectory(prefix="fee-", dir=tmp_path) as temporary:
        root = Path(temporary)
        args, env, log = cli(root, mode)
        for switch in ("--max-download-bytes", "--max-download-seconds", "--max-download-cost-usd"):
            pos = args.index(switch)
            del args[pos:pos + 2]
        completed = subprocess.run(
            args, capture_output=True, text=True, encoding="utf-8", env=env, timeout=25,
            check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert completed.returncode == 1, (completed.stdout, completed.stderr)
        diagnostic = json.loads(completed.stderr)
        assert diagnostic["acquisition_observation"]["cost_usd"] == expected_fee
        failure = diagnostic["acquisition_failure"]
        assert failure["provider_started"] is True
        if expected_fee is None:
            assert failure["acquisition_usage"] is None
            assert failure["usage_complete"] is not True
        else:
            assert failure["acquisition_usage"]["cost_usd"] == expected_fee
        assert log.read_text().splitlines() == ["discover"]
        assert not list((root / "companies").rglob("*.txt"))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("latest,v2,close_gap", [(True, False, False), (True, True, False), (False, False, True)])
def test_returned_failure_has_same_top_level_dto_and_legacy_status(tmp_path, latest, v2, close_gap):
    with TemporaryDirectory(prefix="returned-", dir=tmp_path) as temporary:
        args, env, _ = cli(Path(temporary), "discover-fail", latest=latest, v2=v2, close_gap=close_gap)
        result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", env=env, timeout=25, check=False)
        assert result.returncode == 0, result.stderr
        value = json.loads(result.stdout)
        assert value["status"] == ("failed" if close_gap else "gap")
        assert value["acquisition_failure"]["code"] == "upstream_unavailable"
        assert value["acquisition_failure"]["acquisition_usage"]["response_bytes"] == 17
        assert value["acquisition_failure"]["usage_complete"] is True
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("seconds_only", [False, True], ids=["all-limits", "seconds-only"])
def test_success_import_then_reuse_preserves_original_and_has_no_failure(tmp_path, seconds_only):
    with TemporaryDirectory(prefix="success-", dir=tmp_path) as temporary:
        root = Path(temporary)
        args, env, log = cli(root, "ok", v2=True)
        if seconds_only:
            # This offline provider accounts for USD 0.01 per call.
            path = Path(args[args.index("--acquisition-config") + 1])
            settings = json.loads(path.read_text(encoding="utf-8"))
            settings["request_limits"] = {"max_cost_usd": "0.02"}
            path.write_text(json.dumps(settings), encoding="utf-8")
            for name in ("--max-download-bytes", "--max-download-cost-usd"):
                index = args.index(name)
                del args[index:index + 2]
        first = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", env=env, timeout=25, check=False)
        assert first.returncode == 0, first.stderr
        before = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in (root/"companies").rglob("*") if p.is_file()}
        assert before
        second = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", env=env, timeout=25, check=False)
        assert second.returncode == 0, second.stderr
        a, b = json.loads(first.stdout), json.loads(second.stdout)
        assert a["source_ref"] == b["source_ref"]
        assert "acquisition_failure" not in a and "acquisition_failure" not in b
        assert log.read_text().splitlines() == ["discover", "fetch"]
        after = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in (root/"companies").rglob("*") if p.is_file()}
        assert after == before
    assert not list(tmp_path.iterdir())



@pytest.mark.parametrize("close_gap,opt_in", [(False, False), (False, True), (True, True)])
def test_late_projection_failure_keeps_bound_usage_outside_optional_diagnostic(tmp_path, close_gap, opt_in):
    from company_wiki.source_catalog.source_request import SourceRequest

    with TemporaryDirectory(prefix="late-projection-", dir=tmp_path) as temporary:
        root = Path(temporary)
        args, env, log = cli(root, "ok", v2=True, close_gap=close_gap)
        launcher = root / "late_projection.py"
        launcher.write_text(
            "from pathlib import Path\n"
            "from company_wiki import runtime_feedback\n"
            "from company_wiki.source_catalog import catalog_command\n"
            "def fail_projection(*args, **kwargs):\n"
            "    raise OSError('fixture late projection error: ' + 'x' * 72000)\n"
            "catalog_command.project_operation_result = fail_projection\n"
            "with runtime_feedback.isolated_state(Path(__file__).parent / 'runtime'):\n"
            "    raise SystemExit(catalog_command.main())\n",
            encoding="utf-8",
        )
        args[4:6] = [str(launcher)]
        if opt_in:
            args.insert(5, "--failure-result-v1")
        result = subprocess.run(
            args, capture_output=True, text=True, encoding="utf-8", env=env,
            timeout=65, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert result.returncode == 1, result.stderr[:300]
        diagnostic = json.loads(result.stderr)
        assert len(result.stderr.encode("utf-8")) > 65536
        assert diagnostic["error_type"] == "fatal"
        assert diagnostic["acquisition_failure"]["acquisition_usage"] == {
            "schema_version": "1.0", "response_bytes": 17 + len(RAW_BODY), "cost_usd": "0.02",
        }
        assert log.read_text(encoding="utf-8").splitlines() == ["discover", "fetch"]
        originals = list((root / "companies").rglob("*.txt"))
        assert len(originals) == 1 and originals[0].read_bytes() == RAW_BODY
        if opt_in:
            request = SourceRequest(
                entity="Fixture", market="US", security_id="FIXTURE", document_kind="annual_report",
                fiscal_year=2025, as_of_date="2026-10-09",
            )
            assert len(result.stdout.splitlines()) == 1
            machine = json.loads(result.stdout)
            assert machine == {
                "schema_version": "source-operation-failure/1",
                "operation": "close-gap" if close_gap else "ensure",
                "request_id": request.request_id,
                "error_type": diagnostic["error_type"],
                "acquisition_failure": diagnostic["acquisition_failure"],
                "acquisition_observation": diagnostic["acquisition_observation"],
            }
            assert machine["acquisition_observation"]["entity_body_bytes"] == 17 + len(RAW_BODY)
            assert "fixture late projection error" not in result.stdout
        else:
            assert result.stdout == ""
    assert not list(tmp_path.iterdir())


def test_failure_result_opt_in_without_bound_request_still_has_empty_stdout(tmp_path):
    with TemporaryDirectory(prefix="unbound-", dir=tmp_path) as temporary:
        args, env, log = cli(Path(temporary), "ok", v2=True)
        args.insert(6, "--failure-result-v1")
        args[args.index("--as-of-date") + 1] = "not-a-date"
        result = subprocess.run(
            args, capture_output=True, text=True, encoding="utf-8", env=env,
            timeout=65, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert result.returncode == 1, result.stderr
        assert "as_of_date" in json.loads(result.stderr)["error"]
        assert result.stdout == ""
        assert not log.exists()
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("v2", [False, True])
def test_bound_failure_without_usage_does_not_invent_a_charge(tmp_path, v2):
    with TemporaryDirectory(prefix="no-usage-", dir=tmp_path) as temporary:
        args, env, log = cli(Path(temporary), "ok", v2=v2)
        args.insert(6, "--failure-result-v1")
        args[args.index("--max-download-cost-usd") + 1] = "-1"
        result = subprocess.run(
            args, capture_output=True, text=True, encoding="utf-8", env=env,
            timeout=65, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert result.returncode == 1
        assert "cost" in json.loads(result.stderr)["error"]
        if v2:
            machine = json.loads(result.stdout)
            assert machine["acquisition_failure"] is None
            assert machine["acquisition_observation"] is None
        else:
            assert result.stdout == ""
        assert not log.exists()
    assert not list(tmp_path.iterdir())
