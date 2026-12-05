"""Check the real CWP source inventory against the frozen v2.0.0 zero-slack baseline."""

from __future__ import annotations

import functools
import importlib.util
import json
from pathlib import Path

from tools.anti_trick_gate_spec.evidence import (
    baseline,
    changed_inventory,
    compare,
    cycle_metrics_mismatch,
    renamed_waivers,
    slack,
    stale_sources,
    unregistered_sources,
    zero_rule_violations,
)
from tools.anti_trick_gate_spec.static_scan import scan_v2

ROOT = Path(__file__).resolve().parents[2]
SOURCE = (
    "src/company_wiki",
    "tools/feedback_loop",
)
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
    # Feedback loop durable SQLite ledgers.
    "tools/feedback_loop/native_action_ledger.py",
    "tools/feedback_loop/process_history.py",
)
MACHINE_ENTRIES = (
    "src/company_wiki/app/cli.py",
    "src/company_wiki/automation/narrative_batch_command.py",
    "src/company_wiki/automation/narrative_read_command.py",
    "src/company_wiki/source_catalog/canonical_browser_command.py",
    "src/company_wiki/source_catalog/catalog_command.py",
    "src/company_wiki/source_catalog/company_sources_command.py",
    "src/company_wiki/source_catalog/dayu_sdk_cli.py",
    "src/company_wiki/source_catalog/document_browser_command.py",
    "src/company_wiki/source_catalog/legacy_source_link_command.py",
    "src/company_wiki/source_catalog/legacy_source_recovery_command.py",
    "src/company_wiki/source_catalog/official_source_cli.py",
    "src/company_wiki/source_catalog/official_source_command.py",
    "src/company_wiki/source_catalog/processed_document_cli.py",
    "src/company_wiki/source_catalog/processed_document_command.py",
    "src/company_wiki/source_catalog/public_canonical_browser_cli.py",
    "src/company_wiki/source_catalog/public_document_browser_cli.py",
    "src/company_wiki/source_catalog/public_legacy_source_link_cli.py",
    "src/company_wiki/source_catalog/public_legacy_source_recovery_cli.py",
    "src/company_wiki/source_catalog/public_source_citation_cli.py",
    "src/company_wiki/source_catalog/public_source_readiness_cli.py",
    "src/company_wiki/source_catalog/source_citation_command.py",
    "src/company_wiki/source_catalog/source_export_command.py",
    "src/company_wiki/source_catalog/source_readiness_command.py",
    "src/company_wiki/source_catalog/source_stream_cli.py",
    "src/company_wiki/source_catalog/source_stream_command.py",
    "src/company_wiki/source_catalog/t3_workspace_command.py",
    "src/company_wiki/source_catalog/transcript_import_command.py",
)
LOG_SINKS = (
    "log_exception",
    "runtime_feedback.record",
    "runtime_feedback.record_optional_failure",
    "runtime_feedback.refusal",
    "runtime_feedback.retain_local_text",
    "append_diagnostic",
    "append_diagnostic_routes",
)
LOG_WRITER_BOOLS = (
    "append_diagnostic",
    "append_diagnostic_routes",
    "runtime_journal.write_event",
    "runtime_feedback.retain_local_text",
)
BOOTSTRAP_FNS = (
    "runtime_feedback.command",
    "runtime_feedback.entry",
    "runtime_feedback.run_cli",
    "run_background",
    "company_wiki.app.cli.narrative_read",
)
ZERO_RULES = ("AT-11", "AT-13", "AT-14")


@functools.lru_cache(maxsize=1)
def _run_primary_scan():
    return scan_v2(
        ROOT,
        SOURCE,
        STORAGE,
        MACHINE_ENTRIES,
        pyproject=ROOT / "pyproject.toml",
        log_sinks=LOG_SINKS,
        log_writer_bools=LOG_WRITER_BOOLS,
        bootstrap_fns=BOOTSTRAP_FNS,
    )


def test_current_source_matches_zero_slack_v2_baseline():
    before = json.loads((ROOT / "tests/contract/ratchet_baseline.json").read_bytes())
    assert before["schema"] == "s6-static-baseline/2"
    actual = _run_primary_scan()
    assert "src/company_wiki/source_catalog/cli.py" in actual.files
    assert "src/company_wiki/automation/store.py" in actual.files
    assert "tools/feedback_loop/codex_cli.py" in actual.files
    assert actual.internal_import_edges > 0
    assert actual.cycle_metrics["cycle_node_count"] == 0
    assert actual.cycle_metrics["scc_count"] == 0

    recorded = baseline(actual)
    assert not changed_inventory(actual, before, ROOT)
    assert not unregistered_sources(actual, before)
    assert not stale_sources(actual, before)
    assert not compare(recorded, before) + renamed_waivers(recorded, before)
    assert not slack(recorded, before)
    assert cycle_metrics_mismatch(recorded, before) is None
    assert not zero_rule_violations(actual.findings, ZERO_RULES)


def test_native_diagnostic_edges_and_entrypoints_have_zero_at11_at13_at14():
    actual = _run_primary_scan()
    violations = zero_rule_violations(actual.findings, ("AT-00", "AT-01", "AT-08", *ZERO_RULES))
    assert not violations, "\n".join(
        f"{item.rule} {item.path}:{item.line} {item.signal}" for item in violations
    )


def test_scripts_inventory_classifies_active_vs_frozen_without_growth():
    spec = importlib.util.spec_from_file_location("cwp_writer_policy", ROOT / "scripts" / "writer_policy.py")
    assert spec is not None and spec.loader is not None
    policy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(policy)

    manifest = json.loads((ROOT / "tests/contract/frozen_legacy_scripts.json").read_bytes())
    assert manifest["schema"] == "cwp-scripts-inventory/1"

    all_scripts = sorted(
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "scripts").rglob("*.py")
    )
    expected_active = sorted(
        rel
        for rel in all_scripts
        if Path(rel).parent == Path("scripts")
        and (
            Path(rel).name in policy.CONTROL_TOOL_ALLOWLIST
            or Path(rel).name in policy.SOURCE_WORKFLOW_TOOL_ALLOWLIST
            or Path(rel).name in {"sitecustomize.py", "writer_policy.py"}
        )
    )
    expected_frozen = sorted(set(all_scripts) - set(expected_active))

    assert manifest["active_scripts"] == expected_active
    assert set(expected_frozen) <= set(manifest["frozen_legacy_scripts"]), (
        "unregistered frozen legacy scripts detected: "
        + ", ".join(sorted(set(expected_frozen) - set(manifest["frozen_legacy_scripts"])))
    )
    assert len(expected_frozen) <= int(manifest["frozen_count_cap"])

    active_scan = scan_v2(
        ROOT,
        tuple(expected_active),
        storage=("scripts/legacy_observer.py", "scripts/recovery_baseline.py"),
        allow_zero_internal_edges=True,
    )
    active_violations = zero_rule_violations(active_scan.findings, ("AT-08", "AT-11", "AT-13"))
    assert not active_violations, "\n".join(
        f"{item.rule} {item.path}:{item.line} {item.signal}" for item in active_violations
    )
