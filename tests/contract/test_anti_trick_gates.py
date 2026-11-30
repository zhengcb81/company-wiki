"""Check the real CWP source inventory against the reviewed Phase 1 baseline."""

import json
from pathlib import Path

from tools.anti_trick_gate_spec.evidence import baseline, changed_inventory, compare, renamed_waivers
from tools.anti_trick_gate_spec.static_scan import scan

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ("src/company_wiki",)
STORAGE = (
    # Catalog SQLite readers and transactions live in this storage layer.
    "src/company_wiki/catalog_storage",
    "src/company_wiki/source_catalog/store.py",
    "src/company_wiki/automation/attempt_repo.py",
    "src/company_wiki/automation/effect_repo.py",
    "src/company_wiki/automation/event_repo.py",
    "src/company_wiki/automation/idempotency.py",
    "src/company_wiki/automation/job_repo.py",
    "src/company_wiki/automation/narrative_run_repo.py",
    "src/company_wiki/automation/narrative_run_transactions.py",
    "src/company_wiki/automation/unit_of_work.py",
)


def test_current_source_does_not_add_unreviewed_boundary_debt():
    before = json.loads((ROOT / "tests/contract/ratchet_baseline.json").read_bytes())
    actual = scan(ROOT, SOURCE, STORAGE)
    assert "src/company_wiki/source_catalog/cli.py" in actual.files
    assert "src/company_wiki/automation/store.py" in actual.files
    recorded = {**baseline(actual.findings), "source_files": list(actual.files),
                "constant_shapes": actual.constant_shapes}
    assert not changed_inventory(actual, before, ROOT)
    assert not compare(recorded, before) + renamed_waivers(recorded, before)


def test_native_diagnostic_edges_retain_stderr_and_exception_causes():
    actual = scan(ROOT, (*SOURCE, "tools/feedback_loop"))
    lost_edges = [finding for finding in actual.findings if finding.rule == "AT-11"]
    assert not lost_edges
