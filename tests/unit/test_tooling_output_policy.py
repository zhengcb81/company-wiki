"""R7: observations retain evidence without vetoing successful work by volume."""
from __future__ import annotations

import gzip
import hashlib
import json
import sys
from types import SimpleNamespace

import pytest

from company_wiki._bounded_process import ChildFailed, ChildTimeout, run_bounded
from tools.document_understanding_benchmark import phase_c_observer as observer


@pytest.mark.parametrize("pipe", ["stdout", "stderr"])
def test_log_tail_captures_volume_without_changing_success(pipe):
    body = b"x" * 131072 + b"final-log-message"
    code = f"import sys;sys.{pipe}.buffer.write(b'x'*131072+b'final-log-message');sys.{pipe}.flush()"
    result = run_bounded([sys.executable, "-B", "-c", code], timeout_seconds=10,
                         stdout_cap_bytes=512, stderr_cap_bytes=512, log_tail=True)
    assert result["returncode"] == 0
    assert result[pipe] == body[-512:]
    assert result[pipe + "_bytes_read"] == len(body)


def test_log_tail_preserves_actual_nonzero_exit_and_timeout():
    command = [sys.executable, "-B", "-c",
               "import sys;sys.stdout.write('x'*10000+'failure-tail');sys.exit(17)"]
    with pytest.raises(ChildFailed) as caught:
        run_bounded(command, timeout_seconds=10, stdout_cap_bytes=128,
                    stderr_cap_bytes=128, log_tail=True)
    assert caught.value.returncode == 17
    assert caught.value.stdout.endswith(b"failure-tail")
    with pytest.raises(ChildTimeout):
        run_bounded([sys.executable, "-B", "-c", "import time;time.sleep(30)"],
                    timeout_seconds=0.3, log_tail=True)


def test_large_generation_checkpoint_is_complete_and_still_immutable(tmp_path):
    generation = {"required_evidence": "exact-original-context" * 40000}
    pin = observer.capture_generation_checkpoint(generation, tmp_path, "large-generation")
    assert json.loads(gzip.decompress((tmp_path / pin["file"]).read_bytes())) == generation
    assert pin["bytes"] > 512 * 1024
    with pytest.raises(ValueError, match="CHANGED"):
        observer.capture_generation_checkpoint({**generation, "changed": True}, tmp_path, "large-generation")


def test_large_prepared_bytes_follow_successful_owner_and_keep_actual_binding(tmp_path):
    from unit.test_phase_c_read_capture import prepared_materials
    _, store, draft, config = prepared_materials(tmp_path)
    payload = json.dumps({"required_evidence": "x" * (2 * 1024 * 1024)}).encode()
    wrapped = observer.prepared_artifact_observer(type(store).prepare, config)
    version = wrapped(store, draft, payload)
    files = list((tmp_path / "materials").glob("*.prepared.bundle.json.gz"))
    assert len(files) == 1 and gzip.decompress(files[0].read_bytes()) == payload
    assert version.content_sha256 == hashlib.sha256(payload).hexdigest()


@pytest.mark.parametrize("failure", [OSError("synthetic disk error"), ValueError("synthetic encoding error")])
def test_prepare_observation_failure_keeps_real_owner_result_once(tmp_path, monkeypatch, failure):
    from unit.test_phase_c_read_capture import prepared_materials
    _, store, draft, config = prepared_materials(tmp_path)
    config["events"] = str(tmp_path / "events.jsonl")
    calls = []
    original = type(store).prepare

    def owner(*args):
        calls.append(1)
        return original(*args)

    def broken(*args):
        raise failure

    monkeypatch.setattr(observer, "capture_prepared_checkpoint", broken)
    version = observer.prepared_artifact_observer(owner, config)(store, draft, b"actual owner bytes")
    assert version.status == "prepared" and calls == [1]
    event = json.loads((tmp_path / "events.jsonl").read_text(encoding="utf-8"))
    assert event["observation_status"] == "incomplete" and event["owner_returned"] is True
    assert event["error_type"] == type(failure).__name__
    assert event["owner_artifact_version_id"] == version.artifact_version_id
    assert not list((tmp_path / "materials").iterdir())


def test_unwritable_observer_event_is_unknown_not_fake_saved_or_owner_retry(tmp_path, monkeypatch, capsys):
    version = SimpleNamespace(status="prepared", artifact_version_id="existing-owner-result")
    config = {"events": str(tmp_path / "unwritable"), "activation_run_id": "synthetic"}

    def broken(*args):
        raise OSError("synthetic observer unavailable")

    monkeypatch.setattr(observer, "capture_prepared_checkpoint", broken)
    monkeypatch.setattr(observer, "_append", broken)
    calls = []

    def owner(*args):
        calls.append(1)
        return version

    assert observer.prepared_artifact_observer(owner, config)(None, None, b"payload") is version
    assert calls == [1] and not list(tmp_path.iterdir())
    failure = config["observer_errors"][0]
    assert failure["observation_status"] == "incomplete" and failure["event_saved"] is False
    assert json.loads(capsys.readouterr().err)["event_saved"] is False
