"""Tests for s6-spec-manifest/1 generation, LF-normalized SHA-256 and drift rejection."""
from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tools.anti_trick_gate_spec import SPEC_VERSION
from tools.anti_trick_gate_spec.__main__ import main


def _run_cli(*argv: str) -> tuple[int, dict, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    payload = json.loads(out.getvalue()) if out.getvalue().strip() else {}
    return code, payload, err.getvalue()


class SpecManifestTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="s6man-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.spec_dir = self.root / "anti_trick_gate_spec"
        shutil.copytree(
            Path(__file__).resolve().parents[1],
            self.spec_dir,
            ignore=shutil.ignore_patterns("tests", "__pycache__", "spec_manifest.json"),
        )

    def test_generate_and_verify_manifest_roundtrip_and_crlf_parity(self):
        code, gen, _ = _run_cli("generate-manifest", "--spec-dir", str(self.spec_dir))
        self.assertEqual(code, 0)
        self.assertTrue(gen["generated"])
        manifest_path = self.spec_dir / "spec_manifest.json"
        self.assertTrue(manifest_path.is_file())

        doc = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(doc["schema"], "s6-spec-manifest/1")
        self.assertEqual(doc["spec_version"], SPEC_VERSION)
        self.assertEqual(doc["canonical_source"], "company-wiki/tools/anti_trick_gate_spec")
        self.assertIn("static_scan.py", doc["files"])
        self.assertIn("ci_contract.py", doc["files"])
        self.assertIn("compliance_redaction.py", doc["files"])
        self.assertIn("compliance_rollover.py", doc["files"])
        self.assertIn("runtime_gate_evidence.py", doc["files"])

        code, res, _ = _run_cli(
            "verify-manifest", "--spec-dir", str(self.spec_dir), "--expected-version", SPEC_VERSION
        )
        self.assertEqual(code, 0, res)
        self.assertTrue(res["valid"])

        # Converting a file to CRLF must produce the exact same LF-normalized SHA-256
        target = self.spec_dir / "aliases.py"
        lf_bytes = target.read_bytes().replace(b"\r\n", b"\n")
        target.write_bytes(lf_bytes.replace(b"\n", b"\r\n"))
        code, res, _ = _run_cli(
            "verify-manifest", "--spec-dir", str(self.spec_dir), "--expected-version", SPEC_VERSION
        )
        self.assertEqual(code, 0, res)

    def test_verify_manifest_rejects_tamper_extra_missing_and_version_mismatch(self):
        _run_cli("generate-manifest", "--spec-dir", str(self.spec_dir))

        # 1. Version mismatch
        code, res, _ = _run_cli(
            "verify-manifest", "--spec-dir", str(self.spec_dir), "--expected-version", "9.9.9"
        )
        self.assertEqual(code, 1)
        self.assertTrue(any(e.startswith("version-mismatch:") for e in res["errors"]))

        # 2. Single-byte tamper
        aliases = self.spec_dir / "aliases.py"
        orig = aliases.read_bytes()
        aliases.write_bytes(orig + b"\n# tampered\n")
        code, res, _ = _run_cli(
            "verify-manifest", "--spec-dir", str(self.spec_dir), "--expected-version", SPEC_VERSION
        )
        self.assertEqual(code, 1)
        self.assertIn("sha256-mismatch:aliases.py", res["errors"])
        aliases.write_bytes(orig)

        # 3. Extra untracked .py file
        extra = self.spec_dir / "sneaky_override.py"
        extra.write_text("X = 1\n", encoding="utf-8")
        code, res, _ = _run_cli(
            "verify-manifest", "--spec-dir", str(self.spec_dir), "--expected-version", SPEC_VERSION
        )
        self.assertEqual(code, 1)
        self.assertIn("extra-file:sneaky_override.py", res["errors"])
        extra.unlink()

        # 4. Missing declared .py file
        aliases.unlink()
        code, res, _ = _run_cli(
            "verify-manifest", "--spec-dir", str(self.spec_dir), "--expected-version", SPEC_VERSION
        )
        self.assertEqual(code, 1)
        self.assertIn("missing-file:aliases.py", res["errors"])
        aliases.write_bytes(orig)

        # 5. Missing manifest file itself
        (self.spec_dir / "spec_manifest.json").unlink()
        code, res, _ = _run_cli(
            "verify-manifest", "--spec-dir", str(self.spec_dir), "--expected-version", SPEC_VERSION
        )
        self.assertEqual(code, 1)
        self.assertTrue(any(e.startswith("missing-manifest:") for e in res["errors"]))

    def test_canonical_package_manifest_is_valid(self):
        canonical_dir = Path(__file__).resolve().parents[1]
        code, res, _ = _run_cli(
            "verify-manifest", "--spec-dir", str(canonical_dir), "--expected-version", SPEC_VERSION
        )
        self.assertEqual(code, 0, res)

    def test_discover_spec_files_ignores_only_top_level_tests_dir(self):
        nested = self.spec_dir / "sub" / "tests" / "helper.py"
        nested.parent.mkdir(parents=True, exist_ok=True)
        nested.write_text("VALUE = 1\n", encoding="utf-8")
        top_test = self.spec_dir / "tests" / "test_ignored.py"
        top_test.parent.mkdir(parents=True, exist_ok=True)
        top_test.write_text("def test_x(): pass\n", encoding="utf-8")

        code, _, _ = _run_cli("generate-manifest", "--spec-dir", str(self.spec_dir))
        self.assertEqual(code, 0)
        doc = json.loads((self.spec_dir / "spec_manifest.json").read_text(encoding="utf-8"))
        self.assertIn("sub/tests/helper.py", doc["files"])
        self.assertNotIn("tests/test_ignored.py", doc["files"])


if __name__ == "__main__":
    unittest.main()
