"""Exercise PR selection and version-bound release reuse without business jobs."""

import json
from pathlib import Path

import pytest

from tools import ci_batch


def write(root, name, content):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return name


def test_only_changed_module_and_its_consumers_run(tmp_path):
    product = write(tmp_path, "src/pkg/owner.py", "result = 10\n")
    unit = write(tmp_path, "tests/unit/test_owner.py", "from pkg.owner import result\n")
    contract = write(tmp_path, "tests/contract/test_port.py", "from pkg.owner import result\n")
    write(tmp_path, "tests/unit/test_other.py", "def test_example(): pass\n")
    assert ci_batch.module_targets(tmp_path, {product}) == sorted([contract, unit])
    assert ci_batch.module_targets(tmp_path, {unit}) == [unit]
    (tmp_path / product).unlink()
    assert ci_batch.module_targets(tmp_path, {product}) == sorted([contract, unit])
    assert ci_batch.module_targets(tmp_path, {"docs/plans/checkpoint/progress.md"}) == []


def test_root_ci_and_contract_changes_select_local_checks(tmp_path):
    assert "tests/unit/test_pre_push_gate.py" in ci_batch.module_targets(tmp_path, {".github/workflows/ci.yml"})
    assert ci_batch.module_targets(tmp_path, {"integration/peer/case.json"}) == [
        "tests/unit/test_source_system_runner_scope.py"]
    assert not (Path(__file__).resolve().parents[2] / ".githooks/pre-push").exists()


def test_native_tests_run_on_windows_as_well(tmp_path):
    native = write(tmp_path, "tests/unit/test_handles.py", "@pytest.mark.windows_native\ndef test_handle(): pass")
    assert ci_batch.module_runners(tmp_path, {native}) == ["ubuntu-latest", "windows-latest"]
    assert ci_batch.module_runners(tmp_path, {"src/company_wiki/parser.py"}) == ["ubuntu-latest"]


def test_release_key_binds_runtime_mode_path_lock_workflow_and_peer_shas():
    base = b"100644 blob 123\tsrc/parser.py\x00"
    pin = "a" * 40
    proof = ci_batch.input_key(base, [pin])
    assert ci_batch.input_key(base + b"100644 blob 124\tdocs/plans/s6/progress.md\x00", [pin]) == proof
    assert ci_batch.input_key(base + b"100644 blob 124\tdocs/plans/s6/probe.py\x00", [pin]) != proof
    for row in (b"100755 blob 123\tsrc/parser.py", b"100644 blob 124\tsrc/parser.py",
                b"100644 blob 123\tsrc/other.py", b"100644 blob 123\tuv.lock",
                b"100644 blob 123\t.github/workflows/ci.yml"):
        assert ci_batch.input_key(row + b"\x00", [pin]) != proof
    assert ci_batch.input_key(base, ["b" * 40]) != proof
    with pytest.raises(ValueError):
        ci_batch.input_key(base, ["main"])


def test_reuse_binds_success_to_the_same_release_input_job(monkeypatch):
    repo = "fixture/owner"
    monkeypatch.setenv("GITHUB_REPOSITORY", repo)
    runs = [
        {"id": number, "event": event, "conclusion": state, "html_url": str(number),
         "head_sha": f"{number:040x}", "head_repository": {"full_name": origin}}
        for number, event, state, origin in [
            (1, "pull_request", "success", repo), (2, "workflow_dispatch", "cancelled", repo),
            (3, "workflow_dispatch", "success", "fork/owner"),
            (4, "workflow_dispatch", "success", repo), (5, "workflow_dispatch", "success", repo),
            (6, "workflow_dispatch", "success", repo), (7, "workflow_dispatch", "success", repo)]
    ]
    jobs = {4: ("Verified release other", "success"), 5: ("Verified release same", "skipped"),
            6: ("Verified release same", "failure"), 7: ("Verified release same", "success")}
    def pages(endpoint, key):
        if endpoint.startswith("workflows/"):
            return iter(runs)
        name, state = jobs[int(endpoint.split("/")[1])]
        return iter([{"name": name, "conclusion": state}])
    assert ci_batch.previous_release("ci.yml", "same", [], pages, lambda *_: True) == "7"
    assert not ci_batch.previous_release("ci.yml", "different", [], pages, lambda *_: True)
    assert not ci_batch.previous_release("ci.yml", "same", [], pages, lambda *_: False)


def test_equivalent_git_tree_from_github_and_old_receipt(monkeypatch):
    sha = "a" * 40
    monkeypatch.setenv("GITHUB_SHA", "b" * 40)
    entries = [{"mode": "100644", "type": "blob", "sha": sha, "path": "src/module.py"},
               {"mode": "040000", "type": "tree", "sha": sha, "path": "src"}]
    monkeypatch.setattr(ci_batch, "github_json", lambda _: {"truncated": False, "tree": entries})
    key = ci_batch.input_key(f"100644 blob {sha}\tsrc/module.py\0".encode(), [sha])
    assert ci_batch.matches_revision(sha, [sha], key)
    entries[0]["sha"] = "c" * 40
    assert not ci_batch.matches_revision(sha, [sha], key)


def test_affected_offline_cases_run_and_all_deferred_are_named(tmp_path, monkeypatch, capsys):
    write(tmp_path, ".github/ci-test-policy.json", json.dumps({
        "platforms": {name: {"markexpr": "not live"} for name in ("linux", "windows")},
        "suites": {"public": "public_owner"}}))
    item = write(tmp_path, "tests/test_small.py",
                 "import pytest\n@pytest.mark.public_owner\ndef test_peer(): assert False\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CWP_TARGETS", json.dumps([item]))
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    assert ci_batch.run_module() == 0
    assert "All 1 selected cases belong to a release fixture" in capsys.readouterr().out
    simple = write(tmp_path, "tests/test_local.py", "def test_local(): assert False\n")
    monkeypatch.setenv("CWP_TARGETS", json.dumps([simple]))
    assert ci_batch.run_module() == 1


def test_run_module_excludes_p4_directory_before_conftest_loads(tmp_path, monkeypatch, capsys):
    write(tmp_path, ".github/ci-test-policy.json", json.dumps({
        "platforms": {name: {"markexpr": "not live"} for name in ("linux", "windows")},
        "suites": {"p4": "p4_fixture"}}))
    write(
        tmp_path,
        "tests/integration/test_p4_contract/conftest.py",
        "def pytest_sessionstart(session):\n    raise RuntimeError('p4 conftest must not load')\n",
    )
    p4_test = write(
        tmp_path,
        "tests/integration/test_p4_contract/test_p4_dummy.py",
        "def test_p4(): assert False\n",
    )
    local = write(tmp_path, "tests/unit/test_plain.py", "def test_plain(): assert True\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.setenv("CWP_TARGETS", json.dumps([p4_test, local]))
    assert ci_batch.run_module() == 0
    monkeypatch.setenv("CWP_TARGETS", json.dumps([p4_test]))
    assert ci_batch.run_module() == 0
    assert "All 1 selected cases belong to a release fixture" in capsys.readouterr().out


def test_p4_lane_excluded_evaluates_real_ci_mark_expressions():
    from types import SimpleNamespace

    from integration.test_p4_contract import conftest as p4_conftest

    policy = json.loads(
        (Path(__file__).resolve().parents[2] / ".github/ci-test-policy.json").read_text(encoding="utf-8")
    )
    special = " or ".join(policy["suites"].values())
    for platform in ("linux", "windows"):
        native = policy["platforms"][platform]["markexpr"]
        ci_p4_expr = f"({native}) and ({policy['suites']['p4']})"
        ci_module_expr = f"({native}) and not ({special})"
        assert p4_conftest._p4_lane_excluded(SimpleNamespace(option=SimpleNamespace(markexpr=ci_p4_expr))) is False
        assert p4_conftest._p4_lane_excluded(SimpleNamespace(option=SimpleNamespace(markexpr=ci_module_expr))) is True
    for keep_expr in ("", "p4_fixture", "p4_fixture and not slow", "not (unclosed"):
        assert p4_conftest._p4_lane_excluded(SimpleNamespace(option=SimpleNamespace(markexpr=keep_expr))) is False
    for drop_expr in ("not p4_fixture", "not (live or p4_fixture)"):
        assert p4_conftest._p4_lane_excluded(SimpleNamespace(option=SimpleNamespace(markexpr=drop_expr))) is True


def test_run_module_pops_cwp_targets_before_pytest_runs(tmp_path, monkeypatch):
    import os

    write(tmp_path, ".github/ci-test-policy.json", json.dumps({
        "platforms": {name: {"markexpr": "not live"} for name in ("linux", "windows")},
        "suites": {"p4": "p4_fixture"}}))
    probe = write(
        tmp_path,
        "tests/unit/test_env_clean.py",
        "import os\ndef test_cwp_targets_removed():\n    assert 'CWP_TARGETS' not in os.environ\n",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.setenv("CWP_TARGETS", json.dumps([probe]))
    assert ci_batch.run_module() == 0
    assert "CWP_TARGETS" not in os.environ


def test_feedback_loop_targets_keep_redaction_and_drop_ratchet(tmp_path):
    write(tmp_path, "tools/feedback_loop/hook.py", "VALUE = 1\n")
    targets = ci_batch.module_targets(tmp_path, {"tools/feedback_loop/hook.py"})
    assert "tests/contract/test_redaction_compliance.py" in targets
    assert "tests/contract/test_s6_observation_boundary.py" in targets
    assert "tests/contract/test_anti_trick_gates.py" not in targets


def test_ci_test_policy_omits_brittle_at12_count_and_skip_locks():
    policy = json.loads(
        (Path(__file__).resolve().parents[2] / ".github/ci-test-policy.json").read_text(encoding="utf-8")
    )
    assert "legacy_marker_caps" not in policy
    assert "excluded_test_dirs" not in policy
    assert "allowed_exclude_markers" not in policy
    for selection in policy["platforms"].values():
        assert "max_runtime_skips" not in selection


def test_release_sharding_partitions_all_files_without_overlap_and_runs(tmp_path, monkeypatch):
    write(tmp_path, ".github/ci-test-policy.json", json.dumps({
        "schema": "s6-test-policy/1",
        "platforms": {name: {"roots": ["tests"], "markexpr": "not live"} for name in ("linux", "windows")},
        "suites": {"p4": "p4_fixture"},
    }))
    created = [
        write(tmp_path, f"tests/unit/test_case_{idx}.py", "def test_ok(): assert True\n")
        for idx in range(6)
    ]
    write(tmp_path, "tests/integration/test_p4_contract/test_p4_only.py", "def test_p4(): assert False\n")

    discovered = ci_batch.discover_release_files(tmp_path, ["tests"], exclude_p4=True)
    assert discovered == sorted(created)
    shard0 = ci_batch.shard_files(discovered, (0, 2))
    shard1 = ci_batch.shard_files(discovered, (1, 2))
    assert set(shard0).isdisjoint(shard1)
    assert sorted(shard0 + shard1) == discovered

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    assert ci_batch.run_release(suite="native", shard=(0, 2)) == 0
    assert ci_batch.run_release(suite="native", shard=(1, 2)) == 0
