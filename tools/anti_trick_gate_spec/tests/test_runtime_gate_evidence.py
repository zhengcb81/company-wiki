"""Run the G8 evidence contract through the same public CLI used by an owner."""
from __future__ import annotations

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tools.anti_trick_gate_spec.__main__ import main


class GateEvidenceCLI(unittest.TestCase):
    revision = "a" * 40

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.receipt = {
            "schema_version": "anti-trick-review-receipt/1", "card_id": "P3-R09",
            "repo": "owner", "commit_sha": self.revision, "verdict": "ACCEPTED",
            "adversarial_probe_run": "isolated CLI", "blocking_findings": [], "file_sha256": {},
        }
        self.document = {
            "schema": "s6-runtime-gate-evidence/1", "card_id": "P3-R09", "repo": "owner",
            "base_sha": "b" * 40, "source_sha": self.revision,
            "counts": {"removed": 1, "relaxed": 1, "kept": 1, "new_unjustified_runtime_gates": 0},
            "zero_residual_checks": [{"pattern": "obsolete_reason", "scope": "src/", "matches": 0}],
            "gates": [
                {"gate_id": "X-G01", "verdict": "REMOVE", "red_observed_error": "exit 0, final row lost",
                 "green_test_nodeid": "tests/test_reports.py::test_full", "status": "PASS"},
                {"gate_id": "X-G02", "verdict": "RELAX", "red_observed_error": "exit 2 on a valid title",
                 "green_test_nodeid": "tests/test_titles.py::test_title", "status": "PASS"},
                {"gate_id": "X-G03", "verdict": "KEEP", "keep_category": "b_security_integrity",
                 "keep_justification": "The original must stay immutable",
                 "negative_test_nodeid": "tests/test_raw.py::test_preserves_original", "status": "PASS"},
            ],
        }

    def invoke(self, document=None, ledger=None):
        path = self.root / "review.json"
        path.write_text(json.dumps(self.receipt), encoding="utf-8")
        args = ["gate", "review", "--root", str(self.root), "--revision", self.revision, str(path)]
        if document is not None:
            evidence = self.root / "gate.json"
            evidence.write_text(json.dumps(document), encoding="utf-8")
            args.extend(["--gate-evidence", str(evidence)])
        if ledger is not None:
            catalogue = self.root / "audit.md"
            catalogue.write_text(ledger, encoding="utf-8")
            args.extend(["--gate-ledger", str(catalogue)])
        out, err = io.StringIO(), io.StringIO()
        with patch("sys.argv", args), redirect_stdout(out), redirect_stderr(err):
            code = main()
        return code, json.loads(out.getvalue())

    def test_independent_owner_evidence_and_legacy_review(self):
        self.assertEqual(self.invoke(self.document), (0, {"valid": True, "errors": []}))
        self.assertEqual(self.invoke(), (0, {"valid": True, "errors": []}))

    def test_evidence_cannot_be_borrowed_or_silently_dropped(self):
        for key, value in (("schema", "unknown"), ("source_sha", "c" * 40), ("base_sha", "yesterday"),
                           ("repo", "different"), ("card_id", "different"), ("gates", [])):
            with self.subTest(key=key):
                code, details = self.invoke(dict(self.document, **{key: value}))
                self.assertEqual(code, 1)
                self.assertTrue(details["errors"])

    def test_missing_or_duplicate_observations_and_invalid_verdicts(self):
        edits = [(0, "red_observed_error", " "), (1, "green_test_nodeid", ""), (1, "gate_id", "X-G01"),
                 (1, "verdict", "IGNORE"), (2, "status", "TODO"), (2, "keep_category", "convenience"),
                 (2, "keep_justification", ""), (2, "negative_test_nodeid", "")]
        for idx, key, value in edits:
            with self.subTest(idx=idx, key=key):
                doc = copy.deepcopy(self.document)
                doc["gates"][idx][key] = value
                self.assertEqual(self.invoke(doc)[0], 1)

    def test_counts_and_residuals_must_describe_observed_work(self):
        for target, key, val in (("counts", "removed", True), ("counts", "kept", 2),
                                 ("counts", "new_unjustified_runtime_gates", 1),
                                 ("check", "matches", False), ("check", "matches", 1),
                                 ("check", "pattern", ""), ("check", "scope", " ")):
            with self.subTest(target=target, key=key):
                doc = copy.deepcopy(self.document)
                obj = doc["counts"] if target == "counts" else doc["zero_residual_checks"][0]
                obj[key] = val
                self.assertEqual(self.invoke(doc)[0], 1)
        for field, replacement in (("counts", None), ("gates", [None]), ("zero_residual_checks", [])):
            with self.subTest(field=field):
                self.assertEqual(self.invoke(dict(self.document, **{field: replacement}))[0], 1)

    def test_full_card_is_compared_with_the_independent_gate_ledger(self):
        ledger = ("### M01 `owner`（reviewed）\n"
                  "| `X-G01` | **REMOVE** | example |\n"
                  "| `X-G02` | **RELAX** | example |\n"
                  "| `X-G03..G04` | **KEEP (2)** | example |\n"
                  "### M02 `unrelated`（reviewed）\n| `Z-G01` | **REMOVE** | example |\n")
        self.assertEqual(self.invoke(self.document, ledger)[0], 1)
        doc = copy.deepcopy(self.document)
        doc["gates"].append(dict(doc["gates"][-1], gate_id="X-G04"))
        doc["counts"]["kept"] = 2
        self.assertEqual(self.invoke(doc, ledger)[0], 0)
        for invalid in (ledger.replace("**RELAX**", "**KEEP**"), ledger.replace("`owner`", "`elsewhere`"),
                        ledger.replace("`X-G01`", "`X-G02`"), ledger.replace("`X-G03..G04`", "`X-G04..G03`")):
            with self.subTest(ledger=invalid):
                self.assertEqual(self.invoke(doc, invalid)[0], 1)
        self.assertEqual(self.invoke(None, ledger)[0], 1)

    def test_a_valid_rejection_is_not_successful_gate_acceptance(self):
        self.receipt.update(verdict="REJECTED", blocking_findings=["still refuses valid input"])
        self.assertEqual(self.invoke(self.document)[0], 1)
        self.assertEqual(self.invoke()[0], 0)

if __name__ == "__main__":
    unittest.main()
