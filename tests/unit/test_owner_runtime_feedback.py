"""Ordinary product invocations retain failures independently of their caller."""
import json
import logging
import os
from pathlib import Path
import subprocess
import sys

import pytest


def test_unconfigured_public_source_read_keeps_its_cause_after_exit(tmp_path):
    from support.sr_cwp_fixtures import build_catalog

    seeded = build_catalog(tmp_path)
    ref = seeded.refs["annual-report.txt"].to_dict()
    seeded.catalog.close()
    (tmp_path / "companies/Acme/raw/annual-report.txt").write_bytes(b"damaged fixture")
    env = {k: v for k, v in os.environ.items() if not k.startswith("RESEARCH_FEEDBACK_")}
    env.update(LOCALAPPDATA=str(tmp_path / "state"), XDG_STATE_HOME=str(tmp_path / "state"),
               PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))
    args = ["--config", str(tmp_path / "config/catalog.json"), "--document-id", ref["document_id"],
            "--source-id", ref["source_id"], "--content-sha256", ref["content_sha256"]]
    run = _native_cli("company_wiki.source_catalog.source_reader_cli", args, tmp_path, env)
    assert (run.returncode, run.stdout) == (2, b"")
    reason = json.loads(run.stderr)["reason"]
    ready, = (tmp_path / "state").rglob("feedback-*.ready")
    row = json.loads(ready.with_suffix(".jsonl").read_bytes())
    assert row["owner"] == "company-wiki" and row["disposition"] == "deviation"
    details = json.loads((ready.parent / row["details_ref"]).read_bytes())
    assert details["reason"] == reason and details["exceptions"][0]["type"] == "SourceReadError"
    assert ref["source_id"] == details["source_id"]
    assert "damaged fixture" not in str(details)
    local_log = tmp_path / "state/company-wiki/logs/runtime_errors.log"
    text = local_log.read_text(encoding="utf-8")
    assert row["run_id"] in text and "SourceReadError" in text and reason in text


def test_source_catalog_status_returns_owned_reason_and_logs_original_cause(tmp_path):
    config = tmp_path / "config/catalog.json"
    config.parent.mkdir()
    (tmp_path / "companies").mkdir()
    config.write_text(json.dumps({
        "schema_version": "1.0", "catalog_dir": "catalog", "roots": [{
            "root_id": "company_raw", "path": "companies", "kind": "company_raw",
            "adapter_id": "company_raw_v1", "read_only": True,
        }],
    }), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("RESEARCH_FEEDBACK_")}
    env.update(LOCALAPPDATA=str(tmp_path / "state"), XDG_STATE_HOME=str(tmp_path / "state"),
               PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))
    result = _native_cli("company_wiki.source_catalog.cli", ["--config", str(config), "status"], tmp_path, env)
    assert (result.returncode, result.stdout) == (1, b"")
    assert json.loads(result.stderr)["reason"] == "catalog_missing"
    assert not (tmp_path / "catalog").exists()
    log = (tmp_path / "state/company-wiki/logs/runtime_errors.log").read_text(encoding="utf-8")
    assert "CatalogReaderUnavailable" in log and "FileNotFoundError" in log


def test_missing_profile_for_optional_log_does_not_change_success_or_leak_scope(monkeypatch):
    from company_wiki import runtime_feedback

    for key in ("LOCALAPPDATA", "XDG_STATE_HOME", "RESEARCH_FEEDBACK_DIR", "RESEARCH_FEEDBACK_OUT"):
        monkeypatch.delenv(key, raising=False)

    def missing_home():
        raise RuntimeError("profile not loaded")

    monkeypatch.setattr(Path, "home", missing_home)

    @runtime_feedback.entry("catalog-status")
    def main():
        return 0

    assert main() == 0
    assert runtime_feedback._current.get() is None


def test_native_diagnostic_does_not_propagate_to_a_caller_stdout_logger(tmp_path, monkeypatch, capsys):
    from company_wiki import runtime_feedback

    monkeypatch.setenv("RESEARCH_FEEDBACK_OUT", str(tmp_path / "observations.jsonl"))
    caller_logger = logging.getLogger()
    handler = logging.StreamHandler(sys.stdout)
    caller_logger.addHandler(handler)

    @runtime_feedback.entry("status")
    def main():
        runtime_feedback.record("status", "failed", error=ValueError("native fixture reason"))
        print('{"status":"failed"}')
        return 1

    try:
        assert main() == 1
        assert capsys.readouterr().out == '{"status":"failed"}\n'
    finally:
        caller_logger.removeHandler(handler)
        handler.close()


def test_accounting_and_one_failed_member_survive_successful_outer_command(tmp_path, monkeypatch):
    from company_wiki.runtime_feedback import document_results

    monkeypatch.setenv("RESEARCH_FEEDBACK_DIR", str(tmp_path))
    monkeypatch.delenv("RESEARCH_FEEDBACK_OUT", raising=False)
    data = {"run_id": "run-1", "items": [
        {"state": "uncertain", "reason_codes": ["source_owner_refused"], "source_ref": {"source_id": "source-A"}},
        {"state": "read", "reason_codes": [], "source_ref": {"source_id": "source-B"}},
    ]}
    document_results("read-incremental", data)
    document_results("read-incremental", data)
    saved, = tmp_path.glob("feedback-*.ready")
    row = json.loads(saved.with_suffix(".jsonl").read_bytes())
    assert row["run_id"] == "run-1" and row["actual"] == "uncertain"
    assert row["step_id"].endswith("source-A")

def test_failed_member_does_not_hide_a_separate_uncaught_error(tmp_path, monkeypatch):
    import pytest
    from company_wiki import runtime_feedback

    monkeypatch.delenv("RESEARCH_FEEDBACK_OUT", raising=False)
    monkeypatch.setenv("RESEARCH_FEEDBACK_DIR", str(tmp_path / "not-a-dir"))
    (tmp_path / "not-a-dir").touch()
    for key in ("LOCALAPPDATA", "XDG_STATE_HOME"):
        monkeypatch.setenv(key, str(tmp_path / "state"))

    @runtime_feedback.entry("outer")
    def run():
        runtime_feedback.record("member", "failed", item="customer private value")
        raise RuntimeError("decoder failed: API_KEY=customer-private-value")

    with pytest.raises(RuntimeError):
        run()
    entries = [json.loads(p.with_suffix(".jsonl").read_bytes()) for p in tmp_path.rglob("*.ready")]
    assert len(entries) == 2 and len({entry["run_id"] for entry in entries}) == 1
    assert "outer" in {entry["step_id"] for entry in entries} and "customer private" not in str(entries)
    details = [json.loads(p.read_bytes()) for p in tmp_path.rglob("*.diagnostic.json")]
    assert "decoder failed" in str(details)
    assert "customer-private-value" not in str(details)

def test_torn_sidecar_preserves_prior_bytes_and_next_complete_row(tmp_path, monkeypatch):
    from company_wiki.runtime_feedback import record

    out = tmp_path / "existing.jsonl"
    out.write_bytes(b'{"old":')
    monkeypatch.setenv("RESEARCH_FEEDBACK_OUT", str(out))
    record("probe", "failed", reason="read_timeout")
    previous, complete = out.read_bytes().splitlines()
    assert previous == b'{"old":'
    assert json.loads(complete)["actual"] == "failed"


def test_pending_substep_does_not_explain_separate_exit_failure(tmp_path, monkeypatch):
    from company_wiki.runtime_feedback import entry, record

    monkeypatch.delenv("RESEARCH_FEEDBACK_OUT", raising=False)
    monkeypatch.setenv("RESEARCH_FEEDBACK_DIR", str(tmp_path))

    @entry("outer")
    def run():
        record("publish", "activation_pending", explains_invocation=False)
        return 4

    assert run() == 4
    rows = [json.loads(path.read_bytes()) for path in tmp_path.glob("*.jsonl")]
    assert {(row["step_id"], row["actual"]) for row in rows} == {
        ("publish", "activation_pending"), ("outer", "exit:4"),
    }


def test_faulty_optional_exception_properties_do_not_erase_the_native_cause(tmp_path, monkeypatch):
    from company_wiki.runtime_feedback import entry
    import pytest

    monkeypatch.setenv("RESEARCH_FEEDBACK_DIR", str(tmp_path))
    monkeypatch.delenv("RESEARCH_FEEDBACK_OUT", raising=False)

    class BrokenDisk(OSError):
        @property
        def errno(self):
            raise RuntimeError("optional errno failed")

    class BrokenJSON(json.JSONDecodeError):
        def __getattribute__(self, key):
            if key in {"lineno", "colno"}:
                raise RuntimeError("optional position failed")
            return super().__getattribute__(key)

    for exc in (BrokenDisk(5, "disk unavailable"), BrokenJSON("incomplete JSON", "", 0)):
        @entry("native")
        def fail():
            raise exc
        with pytest.raises(type(exc)) as original:
            fail()
        assert original.value is exc
    details = [json.loads(p.read_bytes())["exceptions"][0] for p in tmp_path.glob("*.diagnostic.json")]
    by_type = {detail["type"]: detail for detail in details}
    assert set(by_type) == {"BrokenDisk", "BrokenJSON"}
    assert by_type["BrokenDisk"]["errno"] == 5 and "disk unavailable" in by_type["BrokenDisk"]["messages"]
    assert by_type["BrokenJSON"]["locations"]
    assert len(list(tmp_path.glob("*.ready"))) == 2


def test_document_failure_preserves_each_original_attempt(tmp_path, monkeypatch):
    from company_wiki.runtime_feedback import document_results, entry

    monkeypatch.setenv("RESEARCH_FEEDBACK_DIR", str(tmp_path))
    monkeypatch.delenv("RESEARCH_FEEDBACK_OUT", raising=False)
    member = {"item_key": "source-a", "state": "failed", "reason_codes": ["disk"]}
    native = {"run_id": "daily", "items": [member]}

    @entry("daily-job")
    def invoke():
        document_results("read", native)
        return 0

    for attempt in ("first", "second"):
        monkeypatch.setenv("RESEARCH_FEEDBACK_ATTEMPT_ID", attempt)
        invoke()
    native["attempt_id"] = "frozen-batch"
    invoke()
    member["attempt_id"] = "frozen-member"
    invoke()
    monkeypatch.setenv("RESEARCH_FEEDBACK_ATTEMPT_ID", "reader-after-restart")
    invoke()
    rows = [json.loads(p.read_bytes()) for p in tmp_path.glob("*.jsonl")]
    assert len(rows) == 4
    assert {(r["run_id"], r["attempt_id"]) for r in rows} == {
        ("daily", k) for k in ("first", "second", "frozen-batch", "frozen-member")}


def test_native_feedback_in_deep_state_root(tmp_path, monkeypatch):
    from company_wiki.file_mutex import win32_filesystem_path
    from company_wiki.runtime_feedback import record
    from shutil import rmtree

    state = tmp_path.joinpath(*(["deep-state-" + "x" * 30] * 8))
    monkeypatch.delenv("RESEARCH_FEEDBACK_OUT", raising=False)
    monkeypatch.delenv("RESEARCH_FEEDBACK_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(state))
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    try:
        record("owner-read", "failed", error=OSError(5, "original read failed"))
        packet, = win32_filesystem_path(state).rglob("*.jsonl")
        assert packet.with_suffix(".ready").exists()
        detail = json.loads((packet.parent / json.loads(packet.read_bytes())["details_ref"]).read_bytes())
        assert detail["exceptions"][0]["errno"] == 5
    finally:
        if win32_filesystem_path(state).is_dir():
            rmtree(win32_filesystem_path(state))
        for parent in state.parents:
            if parent == tmp_path:
                break
            if win32_filesystem_path(parent).is_dir():
                win32_filesystem_path(parent).rmdir()



def _native_cli(module, args, work, env):
    return _native_launch(["-m", module, *args], work, env)


def _native_launch(arguments, work, env):
    return subprocess.run(
        [sys.executable, "-B", *arguments], cwd=work, env=env,
        capture_output=True, stdin=subprocess.DEVNULL, timeout=25, check=False,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )


def _native_cli_env():
    return {key: value for key, value in os.environ.items() if key.upper() in {
        "PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP",
    }}


@pytest.mark.parametrize("delivery", ("inbox", "sidecar"))
def test_original_failure_cold_read_survives_unwritable_timeline(tmp_path, monkeypatch, delivery):
    from company_wiki.runtime_journal import read_trace

    state = tmp_path / "state"
    transfer = tmp_path / "transfer"
    inbox = transfer / "observations"
    sidecar = transfer / "supervised.jsonl"
    for logs in (state / "company-wiki" / "logs", transfer / "logs"):
        logs.parent.mkdir(parents=True)
        logs.write_bytes(b"occupied")

    owner_env = {
        "LOCALAPPDATA": str(state),
        "XDG_STATE_HOME": str(state),
        "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src"),
        "PYTHONUTF8": "1",
        "RESEARCH_FEEDBACK_DIR": str(inbox),
    }
    if delivery == "sidecar":
        owner_env["RESEARCH_FEEDBACK_OUT"] = str(sidecar)
    env = _native_cli_env()
    run_id = "failed-source-read"
    attempt_id = "original-attempt"
    result = _native_cli("company_wiki.source_catalog.source_reader_cli", [
        "--config", str(tmp_path / "missing.json"), "--document-id", "document",
        "--source-id", "source", "--content-sha256", "a" * 64,
    ], tmp_path, {**env, **owner_env, "RESEARCH_FEEDBACK_RUN_ID": run_id,
                  "RESEARCH_FEEDBACK_ATTEMPT_ID": attempt_id})
    assert (result.returncode, result.stdout) == (2, b"")
    assert len(result.stderr.splitlines()) == 1
    assert json.loads(result.stderr)["reason"] == "reader_unavailable"

    marker_path = next(inbox.glob("feedback-*.ready")) if delivery == "inbox" else None
    row_path = marker_path.with_suffix(".jsonl") if marker_path else sidecar
    row = json.loads(row_path.read_bytes())
    detail_path = row_path.parent / row["details_ref"]
    preserved = {path: path.read_bytes() for path in (row_path, detail_path)}
    if marker_path:
        preserved[marker_path] = marker_path.read_bytes()
    assert (row["owner"], row["run_id"], row["attempt_id"]) == ("company-wiki", run_id, attempt_id)

    cold = _native_cli("company_wiki.runtime_trace", [
        "--run-id", run_id, "--attempt-id", attempt_id,
    ], tmp_path, {**env, **owner_env})
    assert (cold.returncode, cold.stderr) == (0, b"")
    trace = json.loads(cold.stdout)
    assert trace["status"] == "available"
    assert trace["events"] == []
    details, = trace["diagnostics"]
    assert details["reason"] == "reader_unavailable"
    assert details["exceptions"][0]["type"] == "FileNotFoundError"
    assert {path: path.read_bytes() for path in preserved} == preserved

    monkeypatch.delenv("RESEARCH_FEEDBACK_OUT", raising=False)
    for key, value in owner_env.items():
        monkeypatch.setenv(key, value)
    assert read_trace(run_id, attempt_id="other-attempt")["diagnostics"] == []
    assert read_trace("other-run", attempt_id=attempt_id)["diagnostics"] == []

    invalid_artifacts = [
        (row_path, preserved[row_path].rstrip(b"\n")),
        (detail_path, json.dumps({**details, "attempt_id": "other-attempt"}).encode()),
        (row_path, b'{"actual":"error","actual":"unavailable"}\n'),
        (row_path, json.dumps({**row, "details_ref": "../../outside.json"}).encode() + b"\n"),
    ]
    if marker_path:
        marker = json.loads(preserved[marker_path])
        invalid_artifacts.append((marker_path, json.dumps({**marker, "run_id": "other-run"}).encode()))
    for path, invalid in invalid_artifacts:
        path.write_bytes(invalid)
        result = read_trace(run_id, attempt_id=attempt_id)
        assert result["status"] in {"not_found", "unavailable"}
        assert result["events"] == result["diagnostics"] == []
        path.write_bytes(preserved[path])

def test_native_source_reader_startup_records_unavailable_dependency(tmp_path):
    substitute = tmp_path / "isolated-imports"
    substitute.mkdir()
    (substitute / "yaml.py").write_text(
        'raise ModuleNotFoundError("fixture yaml dependency is unavailable", name="yaml")\n',
        encoding="utf-8",
    )
    src = Path(__file__).resolve().parents[2] / "src"
    state = tmp_path / "state"
    env = _native_cli_env()
    owner_env = {
        **env, "LOCALAPPDATA": str(state), "XDG_STATE_HOME": str(state), "PYTHONUTF8": "1",
        "PYTHONPATH": os.pathsep.join((str(substitute), str(src))),
    }
    run_id = "reader-startup-fixture"
    result = _native_cli("company_wiki.source_catalog.source_reader_cli", [
        "--config", str(tmp_path / "never-opened.json"), "--document-id", "doc",
        "--source-id", "source", "--content-sha256", "a" * 64,
    ], tmp_path, {**owner_env, "RESEARCH_FEEDBACK_RUN_ID": run_id})
    assert (result.returncode, result.stdout) == (1, b"")
    assert len(result.stderr.splitlines()) == 1
    assert json.loads(result.stderr) == {
        "schema_version": "2.1", "status": "unavailable", "reason": "reader_unavailable",
    }

    cold = _native_cli("company_wiki.runtime_trace", ["--run-id", run_id], tmp_path, owner_env)
    assert (cold.returncode, cold.stderr) == (0, b"")
    trace = json.loads(cold.stdout)
    assert trace["status"] == "available"
    assert [event["step"] for event in trace["events"]] == [
        "invocation", "initialize-reader", "failure", "invocation",
    ]
    assert trace["events"][-1]["exit_code"] == 1
    details, = trace["diagnostics"]
    assert details["reason"] == "reader_initialization_failed"
    assert details["exceptions"][0]["type"] == "ModuleNotFoundError"
    assert details["exceptions"][0]["messages"] == ["fixture yaml dependency is unavailable"]
    assert not (tmp_path / "never-opened.json").exists()


@pytest.mark.parametrize("damage", ("run_id", "attempt_id", "step_id", "nested"))
def test_trace_uses_only_original_event_bound_details(tmp_path, monkeypatch, damage):
    from company_wiki import runtime_feedback
    from company_wiki.runtime_journal import read_trace

    inbox = tmp_path / "routed" / "observations"
    sidecar = tmp_path / "supervisor" / "records.jsonl"
    env = {
        "LOCALAPPDATA": str(tmp_path / "state"),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "RESEARCH_FEEDBACK_OUT": str(sidecar),
        "RESEARCH_FEEDBACK_DIR": str(inbox),
        "RESEARCH_FEEDBACK_RUN_ID": "outer-invocation",
        "RESEARCH_FEEDBACK_ATTEMPT_ID": "outer-attempt",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    @runtime_feedback.entry("outer-source-read")
    def invocation():
        try:
            (tmp_path / "absent.conf").read_bytes()
        except FileNotFoundError as exc:
            runtime_feedback.record("read-config", "unavailable", reason="reader_unavailable",
                                    run="original-job", attempt="owner-attempt", error=exc)
        return 2

    assert invocation() == 2
    row = json.loads(sidecar.read_bytes())
    preferred = sidecar.parent / row["details_ref"]
    source = preferred.read_bytes()
    details = json.loads(source)
    assert (details["run_id"], details["attempt_id"], details["step_id"]) == (
        "original-job", "owner-attempt", "read-config",
    )
    inbox.mkdir(parents=True)
    backup = inbox / preferred.name
    backup.write_bytes(source)
    unrelated = inbox / ("feedback-" + "0" * 32 + ".ready")
    unrelated.write_bytes(b"[" * 1500 + b"null" + b"]" * 1500)

    if damage == "nested":
        # A valid decoded object can still be too deep to project recursively.
        corrupt = source.rstrip()[:-1] + b',"optional":' + b'{"nested":' * 620 + b"null" + b"}" * 620 + b"}"
    else:
        corrupt = json.dumps({**details, damage: "different"}).encode()
    preferred.write_bytes(corrupt)
    for run_id in ("outer-invocation", "original-job"):
        trace = read_trace(run_id, attempt_id="outer-attempt")
        assert trace["status"] == "available"
        assert trace["diagnostics"] == [details]
        assert [event["step"] for event in trace["events"]] == ["invocation", "failure", "invocation"]
    assert preferred.read_bytes() == corrupt
    assert backup.read_bytes() == source
    assert not read_trace("outer-invocation", attempt_id="foreign-attempt")["diagnostics"]


# The public Python -m locations predate packaging and remain deployed.
_STARTUP_CLI_CASES = [
    ("source-export", "source_contract.cli", "source-export", False),
    ("source-catalog", "source_catalog.cli", "source-catalog", True),
    ("source-read", "source_catalog.source_reader_cli", "source-read", True),
    ("source-query", "source_catalog.source_query_cli", "source-query", True),
    ("company-sources", "source_catalog.company_source_index_cli", "company-sources", True),
    ("source-export-v2", "source_catalog.source_export_v2_cli", "source-export-v2", True),
    ("identify", "source_catalog.identity_cli", "source-identity", False),
    ("transcript-import", "source_catalog.transcript_import_cli", "transcript-import", True),
    ("narrative-read", "automation.narrative_transport_cli", "narrative-read", True),
    ("narrative-batch", "automation.narrative_batch_cli", "narrative-batch", True),
    (None, "source_catalog.narrative_transport_cli", "narrative-read", True),
    (None, "source_catalog.public_canonical_browser_cli", "canonical-browser", True),
    (None, "source_catalog.public_document_browser_cli", "document-browser", True),
    (None, "source_catalog.source_stream_cli", "source-stream", True),
    (None, "source_catalog.local_prepare_cli", "local-source-prepare", True),
    (None, "source_catalog.processed_document_cli", "processed-document", True),
    (None, "source_catalog.public_legacy_source_link_cli", "legacy-source-link", True),
    (None, "source_catalog.public_legacy_source_recovery_cli", "legacy-source-recovery", True),
    (None, "source_catalog.public_source_citation_cli", "source-citation", True),
    (None, "source_catalog.financial_statements.cli", "financial-statements", True),
    (None, "source_catalog.incremental_cli", "scheduled-reading", True),
]

# Import metadata resolves module:callable exactly as an installed launcher.
_ENTRYPOINT_LAUNCH = (
    "from importlib.metadata import EntryPoint; import sys; "
    "name, target = sys.argv[1:3]; sys.argv = [name, *sys.argv[3:]]; "
    "raise SystemExit(EntryPoint(name, target, 'console_scripts').load()())"
)


@pytest.mark.parametrize(
    ("command", "module", "operation", "uses_yaml", "route"),
    [(*case, route) for case in _STARTUP_CLI_CASES for route in ("module", "console")
     if case[0] is not None or route == "module"],
)
def test_public_cli_owns_startup_failure(tmp_path, monkeypatch, route, command, module, operation, uses_yaml):
    import re

    from company_wiki.runtime_journal import read_trace

    root = Path(__file__).resolve().parents[2]
    if route == "module":
        arguments = ["-m", "company_wiki." + module]
    else:
        command = "company-wiki-" + command
        manifest = (root / "pyproject.toml").read_text(encoding="utf-8")
        block = manifest.split("[project.scripts]", 1)[1].split("[", 1)[0]
        (target,) = re.findall(r'^' + re.escape(command) + r' = "([^"]+)"$', block, re.MULTILINE)
        arguments = ["-c", _ENTRYPOINT_LAUNCH, command, target]

    state = tmp_path / "private-state"
    env = {
        **_native_cli_env(),
        "LOCALAPPDATA": str(state),
        "XDG_STATE_HOME": str(state),
        "PYTHONPATH": str(root / "src"),
        "PYTHONUTF8": "1",
        "RESEARCH_FEEDBACK_RUN_ID": "isolated-startup",
        "RESEARCH_FEEDBACK_ATTEMPT_ID": "startup-attempt",
    }
    healthy = _native_launch([*arguments, "--help"], tmp_path, env)
    assert healthy.returncode == 0 and b"usage:" in healthy.stdout
    assert healthy.stderr == b""
    assert not state.exists()

    stub = tmp_path / "fault"
    stub.mkdir()
    cause = "fixture yaml dependency is unavailable"
    sensitive = "s6-synthetic-token-value"
    failure_message = f"{cause} token={sensitive}"
    (stub / "yaml.py").write_text(
        f"raise ModuleNotFoundError({failure_message!r}, name='yaml')\n", encoding="utf-8",
    )
    failed = _native_launch(
        [*arguments, "--help"], tmp_path,
        {**env, "PYTHONPATH": os.pathsep.join((str(stub), env["PYTHONPATH"]))},
    )
    if not uses_yaml:
        assert (failed.returncode, failed.stdout, failed.stderr) == (0, healthy.stdout, healthy.stderr)
        assert not state.exists()
        return

    assert (failed.returncode, failed.stdout) == (1, b"")
    assert sensitive.encode() not in failed.stderr
    for key in ("RESEARCH_FEEDBACK_OUT", "RESEARCH_FEEDBACK_DIR"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(state))
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    trace = read_trace("isolated-startup", attempt_id="startup-attempt")
    assert trace["status"] == "available"
    assert {event["operation"] for event in trace["events"]} == {operation}
    steps = ["invocation", "failure", "invocation"]
    if operation == "source-read":
        steps.insert(1, "initialize-reader")
    assert [event["step"] for event in trace["events"]] == steps
    assert trace["events"][-1]["exit_code"] == 1
    details, = trace["diagnostics"]
    reason = "reader_initialization_failed" if operation == "source-read" else "command_initialization_failed"
    assert details["reason"] == reason
    assert details["exceptions"][0]["type"] == "ModuleNotFoundError"
    assert details["exceptions"][0]["messages"] == [cause + " token=<redacted>"]
