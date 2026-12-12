"""One policy owner for daily feedback, CI remainder and explicit full mode.

Optional AST selection is tested separately. Real Git hook E2Es and bounded
process/scratch tests retain their own behavior owners; they do not redefine
which test inventory daily pushes must share with CI.
"""
from io import StringIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pytest
import yaml

from tools import changed_unit_tests
from tools import pre_push_gate as gate


RUNTIME_RANGES = [
    {"src/pkg/core.py"}, {"config/input.json"}, {"tests/unit/test_explicit.py"},
    {f"tests/unit/test_changed_{index}.py" for index in range(379)},
    {"README.md", "src/pkg/core.py"}, {"unknown/runtime.txt"}, {"README.js"}, None,
]
DOCUMENT_RANGES = [
    set(),
    {"docs/usage.md"},
    {"README.md", "docs/plans/run/probe.py", ".planning/run/result.json"},
    {"PLANNING_STATUS.md"},
    {"progress.md"},
    {"findings.md"},
    {"task_plan.md"},
    {"PLANNING_STATUS.md", "progress.md", "findings.md", "task_plan.md"},
]


def _push(monkeypatch, changes):
    monkeypatch.setattr(gate.sys, "stdin", StringIO("fixture push range"))
    monkeypatch.setattr(gate, "changed_paths", lambda *_: changes)


def _targets(command):
    return [part for part in command if part.startswith("tests/")]


def test_daily_and_ci_inventories_have_distinct_responsibilities():
    daily = gate.DAILY_PUSH_CASES
    assert len(daily) == len(set(daily))
    assert all("::" in node for node in daily)
    assert set(daily) < set(gate.FAST_CONTRACT_CASES)
    for name in (
        "test_reuse_final_receipt_has_one_owner_read_per_operation",
        "test_new_operation_rejects_changed_reused_original_before_new_fee",
        "test_resolver_fails_closed_when_raw_source_hash_changes",
        "test_protocol_lookup_does_not_hash_non_string_json",
    ):
        assert sum(node.endswith("::" + name) for node in daily) == 1


def test_streaming_source_owner_contracts_are_in_the_fast_gate():
    required = {
        "tests/contract/test_source_version_reader.py::test_stream_version_is_a_public_source_port_and_shares_one_read_budget",
        "tests/contract/test_source_version_reader.py::test_stream_version_accepts_a_structural_budget_port",
        "tests/contract/test_source_version_reader.py::test_stream_version_sink_failure_is_not_misreported_as_source_read_failure",
        "tests/contract/test_source_version_reader.py::test_stream_version_discards_mismatched_copy_before_same_sha_fallback",
        "tests/contract/test_source_version_reader.py::test_stream_version_cancellation_never_commits_partial_input",
        "tests/contract/test_source_version_reader.py::test_stream_version_uses_request_budget_instead_of_legacy_fixed_file_cap",
        "tests/contract/test_r4b02_candidate_selection.py::test_r4b02_source_resolver_accepts_a_resettable_budget_port",
    }
    assert required <= set(gate.FAST_CONTRACT_CASES)


@pytest.mark.parametrize("changes", RUNTIME_RANGES)
def test_daily_runtime_config_or_unknown_runs_only_fixed_scope_once(monkeypatch, capsys, changes):
    _push(monkeypatch, changes)
    def no_graph(*_args, **_kwargs):
        pytest.fail("daily policy must not scan or build an AST impact graph")
    monkeypatch.setattr(changed_unit_tests, "select_unit_tests", no_graph)
    monkeypatch.setattr(Path, "rglob", no_graph)
    observed = []
    monkeypatch.setattr(gate, "_run_pytest_gate", lambda cmd, label: observed.append((cmd, label)) or 0)
    assert gate.main(["--push-checks"]) == 0
    assert len(observed) == 1
    command, label = observed[0]
    assert _targets(command) == list(gate.DAILY_PUSH_CASES)
    assert len(_targets(command)) == len(set(_targets(command)))
    assert "tests/unit" not in command
    assert label.startswith(gate.DAILY_PUSH_LABEL_PREFIX)
    output = capsys.readouterr().out
    assert "local_fast_pass for fixed smoke only" in output
    assert "change-specific tests are the author's responsibility" in output
    assert "full_validation_pending" in output and "safe to push" not in output
    if changes is None:
        assert "unknown push range" in output
    else:
        assert "not positively classified as documentation" in output
        assert "runtime or configuration changes" not in output


@pytest.mark.parametrize("changes", DOCUMENT_RANGES)
def test_proven_documentation_range_starts_zero_tests(monkeypatch, capsys, changes):
    _push(monkeypatch, changes)
    monkeypatch.setattr(gate, "_run_pytest_gate", lambda *_: pytest.fail("documentation must not collect tests"))
    assert gate.main(["--push-checks"]) == 0
    output = capsys.readouterr().out
    assert "tests_not_run" in output and "planned 0" in output
    assert "local_fast_pass" not in output


@pytest.mark.parametrize("returncode", [0, 1, 7, 124, 125])
def test_daily_reports_pass_only_after_its_single_child_succeeds(monkeypatch, capsys, returncode):
    _push(monkeypatch, {"config/runtime.yaml"})
    calls = []
    def execute(command, label):
        before = capsys.readouterr().out
        assert "planned" in before and "local_fast_pass" not in before
        calls.append(command)
        assert _targets(command) == list(gate.DAILY_PUSH_CASES)
        return returncode
    monkeypatch.setattr(gate, "_run_pytest_gate", execute)
    assert gate.main(["--push-checks"]) == returncode
    assert len(calls) == 1
    output = capsys.readouterr().out
    assert ("local_fast_pass" in output) is (returncode == 0)
    assert ("PUSH CHECKS RED" in output) is (returncode != 0)


def test_failed_child_launch_is_not_a_green_push(monkeypatch, capsys):
    _push(monkeypatch, None)
    def broken(*_args):
        raise OSError("synthetic spawn failure")
    monkeypatch.setattr(gate, "_run_pytest_gate", broken)
    assert gate.main(["--push-checks"]) == 1
    output = capsys.readouterr().out
    assert "synthetic spawn failure" in output and "local_fast_pass" not in output


@pytest.mark.parametrize("junit", [None, "fixture-results.xml"])
def test_explicit_local_contract_smoke_runs_once(monkeypatch, junit):
    observed = []
    monkeypatch.setattr(gate, "_dispatch_gate", lambda cmd, *_args: observed.append(cmd) or 0)
    argv = ["--fast-contracts-only"] + (["--junitxml", junit] if junit else [])
    assert gate.main(argv) == 0
    assert len(observed) == 1
    assert _targets(observed[0]) == [case for case in gate.FAST_CONTRACT_CASES if not case.startswith("tests/unit/")]
    assert "tests/unit" not in observed[0]
    if junit:
        assert observed[0].count("--junitxml=" + junit) == 1


def test_explicit_full_mode_runs_all_stages_and_only_one_unit_collection(monkeypatch, capsys):
    observed = []
    monkeypatch.setattr(gate, "_dispatch_gate", lambda cmd, label, *_args: observed.append((cmd, label)) or 0)
    assert gate.main([]) == 0
    assert [label for _, label in observed] == [
        "ruff (CI WU-1.2 full scope)", "compileall", "config_doctor (CI WU-7.1)",
        "secret preflight",
        "unit tests (CI Unit tests)",
        "focused contracts, recent CI regressions, and gate regression tests",
    ]
    commands = [cmd for cmd, _ in observed if "pytest" in cmd]
    assert len(commands) == 2 and sum("tests/unit" in cmd for cmd in commands) == 1
    assert not any(node.startswith("tests/unit/") for node in commands[-1])
    assert "tests/contract/test_b10_read_chain.py" in commands[-1]
    assert "tests/contract/test_redaction_compliance.py" in commands[-1]
    output = capsys.readouterr().out
    assert "full local gate GREEN" in output and "local_fast_pass" not in output
    assert "safe to push" not in output


@pytest.mark.parametrize("daily", [True, False])
def test_total_deadline_worker_scope_and_owned_scratch_remain_real(monkeypatch, daily):
    # pytest's platform temp path can already exceed our path budget. Create
    # this fixture beside the checkout so the test remains executable on
    # Windows even when %TEMP% is deeply nested.
    repo_root = Path(__file__).resolve().parents[2]
    with TemporaryDirectory(prefix="t", dir=repo_root) as short_root:
        short_root_path = Path(short_root)
        monkeypatch.setattr(gate, "PROJECT_ROOT", short_root_path)
        for name in ("TEMP", "TMP", "TMPDIR"):
            monkeypatch.delenv(name, raising=False)
        # Observe the actual freshly owned short scratch selected by its owner.
        owned = []
        open_scratch = gate._open_scratch

        def capture_scratch(candidates):
            scratch = open_scratch(candidates)
            owned.append(Path(scratch.name))
            assert owned[-1].is_dir()
            return scratch

        monkeypatch.setattr(gate, "_open_scratch", capture_scratch)
        observed = []
        monkeypatch.setattr(
            gate, "_run", lambda cmd, label, **kwargs: observed.append((cmd, kwargs)) or 0,
        )
        targets = list(gate.DAILY_PUSH_CASES) if daily else ["tests/unit"]
        label = gate.DAILY_PUSH_LABEL_PREFIX + " fixture" if daily else "unit tests"
        assert gate._run_pytest_gate([sys.executable, "-m", "pytest", *targets], label) == 0
        command, options = observed[0]
        assert options["timeout"] == (gate.DAILY_PUSH_TIMEOUT_SECONDS if daily else 600)
        assert "-vv" in command and "--durations=15" in command
        assert all(target in command for target in targets)
        assert ("-n" in command) is (not daily)
        if not daily:
            assert command[command.index("-n") + 1] == "2"
        assert len(owned) == 1 and not owned[0].exists()
        assert not list(short_root_path.iterdir())


def test_real_ci_runs_the_owner_inventory_on_both_operating_systems():
    root = Path(__file__).resolve().parents[2]
    workflow_text = (root / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    workflow = yaml.load(workflow_text, Loader=yaml.BaseLoader)
    assert set(workflow["on"]) == {"pull_request", "workflow_dispatch"}
    jobs = workflow["jobs"]
    assert jobs["module-plan"]["if"] == "github.event_name == 'pull_request'"
    assert jobs["pr-checks"]["if"] == "github.event_name == 'pull_request'"
    assert jobs["module-tests"]["needs"] == "module-plan"
    assert jobs["module-tests"]["if"] == "needs.module-plan.outputs.run == 'true'"
    pr_commands = "\n".join(step.get("run", "") for step in jobs["pr-checks"]["steps"])
    assert "ruff check" in pr_commands
    assert "scripts/config_doctor.py" in pr_commands
    assert "sk-[0-9a-f]" in pr_commands

    assert jobs["release-plan"]["if"] == "github.event_name == 'workflow_dispatch'"
    assert jobs["release-checks"]["needs"] == "release-plan"
    assert jobs["release-checks"]["if"] == "needs.release-plan.outputs.run == 'true'"
    assert jobs["release-tests"]["needs"] == "release-plan"
    assert jobs["release-tests"]["if"] == "needs.release-plan.outputs.run == 'true'"
    assert set(jobs["release-tests"]["strategy"]["matrix"]["os"]) == {"ubuntu-latest", "windows-latest"}
    assert len(jobs["release-tests"]["strategy"]["matrix"]["shard"]) <= 4

    commands = [step.get("run", "") for job in jobs.values() for step in job["steps"]]
    all_runs = "\n".join(commands)
    assert "tools.ci_batch run-release" in all_runs
    assert "tools.anti_trick_gate_spec" not in workflow_text
    assert "verify-manifest" not in workflow_text
    assert "--no-slack" not in workflow_text
    assert "ratchet_baseline.json" not in workflow_text
    assert "ci_contract.json" not in workflow_text
    assert "CWP_CI_FF_REVISION" not in workflow["env"]
    assert "CWP_CI_RF_REVISION" not in workflow["env"]
    assert "github.event.pull_request.head.sha || github.sha" in workflow["env"]["CWP_CI_REVISION"]
    assert all(jobs[name]["steps"][0]["with"]["ref"] == "${{ env.CWP_CI_REVISION }}"
               for name in ("release-checks", "release-tests"))
    assert jobs["verified-release"]["needs"] == ["release-plan", "release-checks", "release-tests"]
    assert not any("pytest tests/unit" in command or "--fast-contracts-only" in command for command in commands)
    source_workflow = yaml.load((root / ".github/workflows/source-system.yml").read_text(encoding="utf-8"),
                                Loader=yaml.BaseLoader)
    assert set(source_workflow["on"]) == {"workflow_dispatch"}
    inputs = source_workflow["on"]["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"rf", "ff", "et"}
    assert all(len(config["default"]) == 40 for config in inputs.values())
    chain = source_workflow["jobs"]["current-public-chain"]
    assert chain["needs"] == "release-plan"
    assert chain["if"] == "needs.release-plan.outputs.run == 'true'"
    assert chain["name"] == jobs["verified-release"]["name"] == "Verified release ${{ needs.release-plan.outputs.key }}"


def test_push_range_git_reads_do_not_request_a_console(monkeypatch, tmp_path):
    import os
    import subprocess

    from tools import changed_unit_tests

    # Inspect the real git dispatch boundary without opening a window on RED.
    invocations = []

    def completed(command, **kwargs):
        invocations.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, "src/company_wiki/module.py\n", "")

    monkeypatch.setattr(changed_unit_tests.subprocess, "run", completed)
    old, new = "a" * 40, "b" * 40
    assert changed_unit_tests.changed_paths(tmp_path, f"local {new} remote {old}") == {
        "src/company_wiki/module.py",
    }
    (command, options), = invocations
    assert command == ["git", "diff", "--no-renames", "--name-only", old, new, "--"]
    assert options["stdin"] == subprocess.DEVNULL
    assert options["creationflags"] == (subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
