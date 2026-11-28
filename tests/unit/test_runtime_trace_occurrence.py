"""Native CWP correlation survives misdirected or absent event sidecar pointers."""
import json

import pytest


@pytest.mark.parametrize("fault", ("foreign_attempt", "foreign_step", "missing_locator", "legacy"))
def test_trace_uses_native_occurrence_when_the_detail_pointer_is_lost(tmp_path, monkeypatch, fault):
    from company_wiki import runtime_feedback
    from company_wiki.runtime_journal import read_trace

    state = tmp_path / "state"
    for key in ("RESEARCH_FEEDBACK_OUT", "RESEARCH_FEEDBACK_DIR"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(state))
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    monkeypatch.setenv("RESEARCH_FEEDBACK_RUN_ID", "caller-run")
    monkeypatch.setenv("RESEARCH_FEEDBACK_ATTEMPT_ID", "caller-attempt")

    @runtime_feedback.entry("caller-operation")
    def invocation():
        try:
            (tmp_path / "configuration-missing.json").read_bytes()
        except FileNotFoundError as exc:
            runtime_feedback.record("read-config", "unavailable", run="business-run", attempt="original-attempt",
                                    item="original-input", reason="original_file_not_found", error=exc)
            return 2
        raise AssertionError("test fixture unexpectedly exists")

    assert invocation() == 2
    runtime_feedback.record("read-config", "unavailable", run="business-run", attempt="alternate-attempt",
                            item="original-input", reason="foreign_attempt")
    runtime_feedback.record("read-config", "unavailable", run="business-run", attempt="original-attempt",
                            item="alternate-input", reason="foreign_step")
    owner = state / "company-wiki"
    observations = owner / "observations"
    files = {json.loads(path.read_bytes())["reason"]: path for path in observations.glob("*.diagnostic.json")}
    genuine = files["original_file_not_found"]
    original = json.loads(genuine.read_bytes())
    genuine.with_name(genuine.name.removesuffix(".diagnostic.json") + ".ready").unlink()
    genuine.with_name(genuine.name.removesuffix(".diagnostic.json") + ".jsonl").unlink()

    journal = owner / "logs/runtime_events.log"
    original_pointer = None
    changed = []
    for line in journal.read_text(encoding="utf-8").splitlines():
        prefix, separator, data = line.partition("runtime-event ")
        if separator:
            event = json.loads(data)
            if event["run_id"] == "caller-run" and event["step"] == "failure":
                original_pointer = event["details_ref"]
                if fault == "legacy":
                    event.pop("observation_attempt_id", None)
                    event.pop("observation_step_id", None)
                elif fault == "missing_locator":
                    del event["details_ref"]
                else:
                    event["details_ref"] = files[fault].name
                line = prefix + separator + json.dumps(event, ensure_ascii=True)
        changed.append(line)
    assert original_pointer == genuine.name
    journal.write_text("\n".join(changed) + "\n", encoding="utf-8")
    before = {p: p.read_bytes() for p in (journal, *files.values())}

    trace = read_trace("caller-run", attempt_id="caller-attempt")
    assert trace["status"] == "available"
    assert trace["diagnostics"] == [original]
    assert [event["step"] for event in trace["events"]] == ["invocation", "failure", "invocation"]
    assert {p: p.read_bytes() for p in before} == before
