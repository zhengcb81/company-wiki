"""Tests for AT-12 v2 (s6-test-policy/2 + s6-pytest-evidence/3) and ci-contract CLI."""
from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tools.anti_trick_gate_spec.__main__ import main


def _run_cli(*argv: str) -> tuple[int, dict, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    payload = json.loads(out.getvalue()) if out.getvalue().strip() else {}
    return code, payload, err.getvalue()


class AT12V2Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="s6at12-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sha = "a" * 40

    def put(self, rel: str, content: str) -> Path:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(content), encoding="utf-8")
        return p

    def _evidence(self, platform: str, role: str, node_ids: list[str], *, markexpr="not live", skips=None) -> Path:
        doc = {
            "schema": "s6-pytest-evidence/3",
            "revision": self.sha,
            "platform": platform,
            "role": role,
            "exit_code": 0,
            "node_ids": node_ids,
            "runtime_skips": skips or [],
            "selection": {"roots": ["tests"], "markexpr": markexpr, "filters": []},
        }
        path = self.root / f"{platform}-{role}.json"
        path.write_text(json.dumps(doc), encoding="utf-8")
        return path

    def test_evacuated_test_dir_excluded_cap_marker_caps_and_runtime_skips(self):
        self.put("tests/test_core.py", """\
            import pytest
            def test_ok():
                assert True
            @pytest.mark.slow
            def test_slow_one():
                assert True
        """)
        self.put("owner_tests/test_hidden.py", "def test_secret(): pass\n")
        self.put("tests/composition/test_comp.py", "def test_comp(): pass\n")

        policy_v2 = {
            "schema": "s6-test-policy/2",
            "required_platforms": ["linux", "windows"],
            "allowed_exclude_markers": ["live", "manual_paid"],
            "legacy_marker_caps": {"slow": {"max_cases": 1, "target_phase": "P3"}},
            "excluded_test_dirs": {},
            "platforms": {
                "linux": {"roots": ["tests"], "markexpr": "not live and not slow", "max_runtime_skips": 0},
                "windows": {"roots": ["tests"], "markexpr": "not live and not slow", "max_runtime_skips": 0},
            },
        }
        policy_path = self.put("policy.json", json.dumps(policy_v2))
        nodes = ["tests/test_core.py::test_ok"]
        ev_files = [
            str(self._evidence("linux", "inventory", nodes, markexpr="not live and not slow")),
            str(self._evidence("linux", "execution", nodes, markexpr="not live and not slow")),
            str(self._evidence("windows", "inventory", nodes, markexpr="not live and not slow")),
            str(self._evidence("windows", "execution", nodes, markexpr="not live and not slow")),
        ]

        # 1. Unregistered owner_tests/ triggers evacuated-test-dir
        code, res, _ = _run_cli(
            "coverage", "--revision", self.sha, "--repo-root", str(self.root),
            "--policy", str(policy_path), *ev_files,
        )
        self.assertEqual(code, 1)
        signals = [item["signal"] for item in res["issues"]]
        self.assertIn("evacuated-test-dir:owner_tests", signals)

        # 2. Register owner_tests in excluded_test_dirs with max_files=1 -> passes!
        policy_v2["excluded_test_dirs"] = {"owner_tests": {"reason": "legacy owner", "max_files": 1}}
        policy_path.write_text(json.dumps(policy_v2), encoding="utf-8")
        code, res, _ = _run_cli(
            "coverage", "--revision", self.sha, "--repo-root", str(self.root),
            "--policy", str(policy_path), *ev_files,
        )
        self.assertEqual(code, 0, res)

        # 3. Adding a second file to owner_tests exceeds max_files=1
        self.put("owner_tests/test_hidden2.py", "def test_two(): pass\n")
        code, res, _ = _run_cli(
            "coverage", "--revision", self.sha, "--repo-root", str(self.root),
            "--policy", str(policy_path), *ev_files,
        )
        self.assertEqual(code, 1)
        self.assertTrue(any(i["signal"].startswith("excluded-test-dir-exceeded:owner_tests:2>1") for i in res["issues"]))
        (self.root / "owner_tests/test_hidden2.py").unlink()

        # 4. Adding a second @pytest.mark.slow test exceeds legacy_marker_caps max_cases=1
        self.put("tests/test_more_slow.py", "@pytest.mark.slow\ndef test_slow_two(): pass\n")
        code, res, _ = _run_cli(
            "coverage", "--revision", self.sha, "--repo-root", str(self.root),
            "--policy", str(policy_path), *ev_files,
        )
        self.assertEqual(code, 1)
        self.assertTrue(any("legacy-marker-cap-exceeded:slow:2>1" in i["signal"] for i in res["issues"]))
        (self.root / "tests/test_more_slow.py").unlink()

        # 5. Unapproved excluded marker fails
        policy_v2["legacy_marker_caps"] = {}
        policy_path.write_text(json.dumps(policy_v2), encoding="utf-8")
        code, res, _ = _run_cli(
            "coverage", "--revision", self.sha, "--repo-root", str(self.root),
            "--policy", str(policy_path), *ev_files,
        )
        self.assertEqual(code, 1)
        self.assertTrue(any(i["signal"] == "unapproved-exclude-marker:slow" for i in res["issues"]))
        policy_v2["legacy_marker_caps"] = {"slow": {"max_cases": 1, "target_phase": "P3"}}

        # 6. Trying to smuggle 'slow' into allowed_exclude_markers fails policy validation
        bad_policy = dict(policy_v2, allowed_exclude_markers=["live", "slow"])
        policy_path.write_text(json.dumps(bad_policy), encoding="utf-8")
        code, _, stderr = _run_cli(
            "coverage", "--revision", self.sha, "--repo-root", str(self.root),
            "--policy", str(policy_path), *ev_files,
        )
        self.assertEqual(code, 2)
        self.assertIn("disallowed markers", stderr)
        policy_path.write_text(json.dumps(policy_v2), encoding="utf-8")

        # 7. Runtime skips exceeding max_runtime_skips fails
        win_exec_skip = self._evidence(
            "windows", "execution", nodes, markexpr="not live and not slow",
            skips=[{"nodeid": "tests/test_core.py::test_dyn", "when": "call", "reason": "skipped dynamically"}],
        )
        code, res, _ = _run_cli(
            "coverage", "--revision", self.sha, "--repo-root", str(self.root),
            "--policy", str(policy_path), ev_files[0], ev_files[1], ev_files[2], str(win_exec_skip),
        )
        self.assertEqual(code, 1)
        self.assertTrue(any(i["signal"] == "runtime-skips-exceeded:1>0" for i in res["issues"]))

    def test_positive_marker_filter_unittest_class_counting_and_per_platform_evacuated_dirs(self):
        self.put("tests/unit/test_u.py", """\
            import unittest
            import pytest

            @pytest.mark.slow
            class LegacySuite(unittest.TestCase):
                def test_a(self):
                    pass
                def test_b(self):
                    pass
        """)
        self.put("tests/contract/test_c.py", "def test_c(): pass\n")

        # 1. Positive marker filter ("smoke" / "not not smoke") rejected in s6-test-policy/2
        policy_pos = {
            "schema": "s6-test-policy/2",
            "required_platforms": ["linux", "windows"],
            "allowed_exclude_markers": ["live", "manual_paid"],
            "legacy_marker_caps": {"slow": {"max_cases": 1}},
            "excluded_test_dirs": {},
            "platforms": {
                # Linux dropped tests/contract while Windows kept tests -> per-platform check must catch!
                "linux": {"roots": ["tests/unit"], "markexpr": "not live and not slow and not not smoke", "max_runtime_skips": 0},
                "windows": {"roots": ["tests"], "markexpr": "not live and not slow", "max_runtime_skips": 0},
            },
        }
        policy_path = self.put("policy_adv.json", json.dumps(policy_pos))
        ev_linux_inv = self.root / "lin-inv.json"
        ev_linux_exec = self.root / "lin-exec.json"
        ev_win_inv = self.root / "win-inv.json"
        ev_win_exec = self.root / "win-exec.json"
        for p, plat, role, roots, expr in (
            (ev_linux_inv, "linux", "inventory", ["tests/unit"], "not live and not slow and not not smoke"),
            (ev_linux_exec, "linux", "execution", ["tests/unit"], "not live and not slow and not not smoke"),
            (ev_win_inv, "windows", "inventory", ["tests"], "not live and not slow"),
            (ev_win_exec, "windows", "execution", ["tests"], "not live and not slow"),
        ):
            p.write_text(json.dumps({
                "schema": "s6-pytest-evidence/3",
                "revision": self.sha,
                "platform": plat,
                "role": role,
                "exit_code": 0,
                "node_ids": ["tests/unit/test_u.py::LegacySuite::test_a"],
                "runtime_skips": [],
                "selection": {"roots": roots, "markexpr": expr, "filters": []},
            }), encoding="utf-8")

        code, res, _ = _run_cli(
            "coverage", "--revision", self.sha, "--repo-root", str(self.root),
            "--policy", str(policy_path),
            str(ev_linux_inv), str(ev_linux_exec), str(ev_win_inv), str(ev_win_exec),
        )
        self.assertEqual(code, 1)
        signals = {item["signal"] for item in res["issues"]}
        self.assertIn("positive-marker-filter:smoke", signals)
        self.assertIn("evacuated-test-dir:tests/contract", signals)
        self.assertIn("legacy-marker-cap-exceeded:slow:2>1", signals)

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "pytest is optional")
    def test_pytest_probe_emits_v3_with_runtime_skips(self):
        tools_dst = self.root / "tools" / "anti_trick_gate_spec"
        shutil.copytree(
            Path(__file__).resolve().parents[1],
            tools_dst,
            ignore=shutil.ignore_patterns("tests", "__pycache__"),
        )
        self.put("tests/test_skips.py", """\
            import pytest
            def test_pass():
                assert 1 == 1
            def test_dynamic_skip():
                pytest.skip("runtime environment skip")
        """)
        env = {k: v for k, v in os.environ.items() if k.upper() in {
            "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "PATH", "TEMP", "TMP", "COMSPEC", "PATHEXT",
        }}
        env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        env["PYTHONUTF8"] = "1"
        out_file = self.root / "exec.json"
        proc = subprocess.run(
            [
                sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                "-p", "tools.anti_trick_gate_spec.pytest_probe",
                "--s6-revision", self.sha, "--s6-evidence", str(out_file), "tests",
            ],
            cwd=self.root,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        doc = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertEqual(doc["schema"], "s6-pytest-evidence/3")
        self.assertEqual(doc["node_ids"], ["tests/test_skips.py::test_pass"])
        self.assertEqual(len(doc["runtime_skips"]), 1)
        self.assertEqual(doc["runtime_skips"][0]["nodeid"], "tests/test_skips.py::test_dynamic_skip")
        self.assertIn("runtime environment skip", doc["runtime_skips"][0]["reason"])


class CIContractTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="s6ci-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def put(self, rel: str, content: str) -> Path:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(content), encoding="utf-8")
        return p

    def _setup_valid_repo(self) -> tuple[Path, Path]:
        self.put("pyproject.toml", """\
            [tool.ruff.lint]
            select = ["E4", "E7", "E9", "F", "B"]

            [tool.mypy]
            python_version = "3.11"
            check_untyped_defs = true
        """)
        self.put("tests/contract/test_redaction_compliance.py", """\
            from tools.anti_trick_gate_spec.compliance_redaction import assert_redaction_compliance
            def test_redaction():
                assert_redaction_compliance(lambda s: s)
        """)
        self.put("tests/contract/test_rollover_durability.py", """\
            from tools.anti_trick_gate_spec.compliance_rollover import assert_rollover_durability
            def test_rollover():
                assert_rollover_durability
        """)
        wf = self.put(".github/workflows/ci.yml", """\
            name: CI
            jobs:
              lint:
                runs-on: ubuntu-latest
                steps:
                  - run: ruff check src tests
                  - run: python -m compileall -q src
                  - run: python -m mypy src/my_pkg
                  - run: python -m tools.anti_trick_gate_spec scan --root . --source src --baseline ratchet.json --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14
              test:
                strategy:
                  matrix:
                    os: [ubuntu-latest, windows-latest]
                runs-on: ${{ matrix.os }}
                steps:
                  - run: python -m pytest -p tools.anti_trick_gate_spec.pytest_probe --s6-revision $SHA --s6-evidence exec.json tests
              coverage:
                runs-on: ubuntu-latest
                steps:
                  - run: python -m tools.anti_trick_gate_spec coverage --revision $SHA --repo-root . --policy test_policy.json --platform linux --platform windows *.json
        """)
        cfg = self.put("ci_contract.json", json.dumps({
            "schema": "s6-ci-contract/1",
            "workflow_files": [".github/workflows/ci.yml"],
            "source_roots": ["src/my_pkg"],
            "mypy_targets": ["src/my_pkg"],
            "require_dual_platform": True,
            "required_platforms": ["linux", "windows"],
        }))
        return wf, cfg

    def test_valid_github_workflow_and_local_release_entry_pass(self):
        _, cfg = self._setup_valid_repo()
        code, res, _ = _run_cli("ci-contract", "--root", str(self.root), "--config", str(cfg))
        self.assertEqual(code, 0, res)
        self.assertTrue(res["valid"])

        # No-remote repo with local release script passes
        local_script = self.put("tools/local_release.py", """\
            # --verify-both dual-platform local release runner
            CMDS = [
                ["ruff", "check", "src"],
                ["python", "-m", "compileall", "-q", "src/my_pkg"],
                ["python", "-m", "mypy", "src/my_pkg"],
                ["python", "-m", "anti_trick_gate_spec", "scan", "--strict", "--no-slack", "--zero-rule", "AT-11", "--zero-rule", "AT-13", "--zero-rule", "AT-14"],
                ["python", "-m", "pytest", "-p", "anti_trick_gate_spec.pytest_probe"],
                ["python", "-m", "anti_trick_gate_spec", "coverage", "--repo-root", ".", "--platform", "linux", "--platform", "windows"],
            ]
        """)
        local_cfg = self.put("local_ci_contract.json", json.dumps({
            "schema": "s6-ci-contract/1",
            "workflow_files": [],
            "local_release_entries": [local_script.relative_to(self.root).as_posix()],
            "source_roots": ["src/my_pkg"],
        }))
        code, res, _ = _run_cli("ci-contract", "--root", str(self.root), "--config", str(local_cfg))
        self.assertEqual(code, 0, res)

    def test_each_ci_contract_violation_is_rejected(self):
        wf, cfg = self._setup_valid_repo()
        base_wf = wf.read_text(encoding="utf-8")

        # CI-01: syntax-only ruff --select E9
        wf.write_text(base_wf.replace("ruff check src tests", "ruff check --select E9,F63 src tests"), encoding="utf-8")
        code, res, _ = _run_cli("ci-contract", "--root", str(self.root), "--config", str(cfg))
        self.assertEqual(code, 1)
        self.assertTrue(any(e.startswith("CI-01:syntax-only-ruff-select") for e in res["errors"]))
        wf.write_text(base_wf, encoding="utf-8")

        # CI-02: missing compileall
        wf.write_text(base_wf.replace("python -m compileall -q src", "echo skip"), encoding="utf-8")
        code, res, _ = _run_cli("ci-contract", "--root", str(self.root), "--config", str(cfg))
        self.assertEqual(code, 1)
        self.assertIn("CI-02:missing-compileall", res["errors"])
        wf.write_text(base_wf, encoding="utf-8")

        # CI-03: follow_imports = "skip" in pyproject.toml
        pyproj = self.root / "pyproject.toml"
        orig_pyproj = pyproj.read_text(encoding="utf-8")
        pyproj.write_text(orig_pyproj + '\nfollow_imports = "skip"\n', encoding="utf-8")
        code, res, _ = _run_cli("ci-contract", "--root", str(self.root), "--config", str(cfg))
        self.assertEqual(code, 1)
        self.assertTrue(any(e.startswith("CI-03:mypy-follow-imports-disabled:") for e in res["errors"]))
        pyproj.write_text(orig_pyproj, encoding="utf-8")

        # CI-04: missing --no-slack and --zero-rule AT-14
        wf.write_text(base_wf.replace("--no-slack", "").replace("--zero-rule AT-14", ""), encoding="utf-8")
        code, res, _ = _run_cli("ci-contract", "--root", str(self.root), "--config", str(cfg))
        self.assertEqual(code, 1)
        self.assertIn("CI-04:missing-flag:--no-slack", res["errors"])
        self.assertIn("CI-04:missing-zero-rule:AT-14", res["errors"])
        wf.write_text(base_wf, encoding="utf-8")

        # CI-05: stubbed redaction suite (missing assert_redaction_compliance)
        red_test = self.root / "tests/contract/test_redaction_compliance.py"
        orig_red = red_test.read_text(encoding="utf-8")
        red_test.write_text("def test_redaction(): pass\n", encoding="utf-8")
        code, res, _ = _run_cli("ci-contract", "--root", str(self.root), "--config", str(cfg))
        self.assertEqual(code, 1)
        self.assertIn("CI-05:redaction-suite-missing-binding", res["errors"])
        red_test.write_text(orig_red, encoding="utf-8")

        # CI-06: missing windows-latest and --repo-root
        wf.write_text(base_wf.replace("windows-latest", "ubuntu-22.04").replace("--repo-root .", ""), encoding="utf-8")
        code, res, _ = _run_cli("ci-contract", "--root", str(self.root), "--config", str(cfg))
        self.assertEqual(code, 1)
        self.assertIn("CI-06:missing-coverage-repo-root", res["errors"])
        self.assertIn("CI-06:missing-runner-platform:windows", res["errors"])
        wf.write_text(base_wf, encoding="utf-8")

        # CI-07: stale pinned neighbor SHA
        wf.write_text(base_wf + "\n# ref: 82c74946\n", encoding="utf-8")
        code, res, _ = _run_cli("ci-contract", "--root", str(self.root), "--config", str(cfg))
        self.assertEqual(code, 1)
        self.assertIn("CI-07:stale-pinned-sha:.github/workflows/ci.yml:82c74946", res["errors"])

    def test_ci_contract_multiline_python_lists_and_regex_precision(self):
        self._setup_valid_repo()
        local_script = self.put("tools/local_release.py", """\
            import subprocess
            # --verify-both dual-platform local release runner
            def run_all():
                subprocess.run([
                    "ruff", "check", "--select", "E9,F,B", "src",
                ])
                subprocess.run([
                    "python", "-m", "compileall", "src/my_pkg", "-q",
                ])
                subprocess.run([
                    "python", "-m", "mypy", "--follow-imports", "normal", "src/my_pkg",
                ])
                subprocess.run([
                    "python",
                    "-m",
                    "tools.anti_trick_gate_spec",
                    "scan",
                    "--root", ".",
                    "--source", "src/my_pkg",
                    "--baseline", "ratchet.json",
                    "--strict",
                    "--no-slack",
                    "--zero-rule", "AT-11",
                    "--zero-rule", "AT-13",
                    "--zero-rule", "AT-14",
                ])
                subprocess.run(["python", "-m", "pytest", "-p", "tools.anti_trick_gate_spec.pytest_probe"])
                subprocess.run([
                    "python",
                    "-m",
                    "tools.anti_trick_gate_spec",
                    "coverage",
                    "--revision", "a" * 40,
                    "--repo-root", ".",
                    "--platform", "linux",
                    "--platform", "windows",
                ])
        """)
        local_cfg = self.put("local_multiline.json", json.dumps({
            "schema": "s6-ci-contract/1",
            "workflow_files": [],
            "local_release_entries": [local_script.relative_to(self.root).as_posix()],
            "source_roots": ["src/my_pkg"],
        }))
        code, res, _ = _run_cli("ci-contract", "--root", str(self.root), "--config", str(local_cfg))
        self.assertEqual(code, 0, res)

        # Syntax-only ruff select in reversed order (F63,E9) must fail
        orig = local_script.read_text(encoding="utf-8")
        local_script.write_text(orig.replace('"E9,F,B"', '"F63,E9"'), encoding="utf-8")
        code, res, _ = _run_cli("ci-contract", "--root", str(self.root), "--config", str(local_cfg))
        self.assertEqual(code, 1)
        self.assertTrue(any(e.startswith("CI-01:syntax-only-ruff-select") for e in res["errors"]))

        # mypy --follow-imports skip must fail
        local_script.write_text(orig.replace('"normal"', '"skip"'), encoding="utf-8")
        code, res, _ = _run_cli("ci-contract", "--root", str(self.root), "--config", str(local_cfg))
        self.assertEqual(code, 1)
        self.assertIn("CI-03:mypy-follow-imports-disabled:cli", res["errors"])


if __name__ == "__main__":
    unittest.main()
