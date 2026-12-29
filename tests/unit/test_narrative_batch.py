"""Batch request, file-tree accounting, and CLI secret-safety contracts."""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest

from company_wiki.automation.models import canonical_json_hash
from company_wiki.automation.narrative_batch_request import NarrativeBatchRequest
from company_wiki.file_usage import file_tree_bytes
from company_wiki.source_contract.source_manifest import source_id_for_sha256


def _request():
    digest = "a" * 64
    return NarrativeBatchRequest.from_dict({
        "schema_version": "narrative-batch-request/1", "run_id": "batch-a",
        "sources": [{"schema_version": "2.0", "document_id": "doc-a",
                     "source_id": source_id_for_sha256(digest), "content_sha256": digest,
                     "byte_size": 123, "mime_type": "text/plain"}],
        "profile": "P2", "max_seconds": 30, "max_tokens": 100_000,
        "max_cost_usd": "0.1",
        "model": {"model_id": "local-model", "endpoint": "https://example.invalid/v1/chat/completions",
                  "api_key_env": "BATCH_TEST_KEY"},
        "pricing": {"version": "test/1", "input_micro_usd_per_million_tokens": 300_000,
                    "output_micro_usd_per_million_tokens": 1_200_000},
    })


@pytest.mark.parametrize("name", ["catalog.db-shm", "artifact.tmp"])
def test_owned_storage_sample_tolerates_file_removal_between_stats(tmp_path, monkeypatch, name):
    transient = tmp_path / name
    transient.write_bytes(b"transient")
    original_stat = Path.stat
    seen = False

    def stat_then_remove(path, *args, **kwargs):
        nonlocal seen
        result = original_stat(path, *args, **kwargs)
        if path == transient and not seen:
            seen = True
            path.unlink()
        return result

    monkeypatch.setattr(Path, "stat", stat_then_remove)
    # The file existed for one instant during the sample. Either observation
    # is valid; aborting a whole batch because it was reclaimed is not.
    assert file_tree_bytes(tmp_path) in {0, len(b"transient")}
    assert seen and not transient.exists()


def test_owned_storage_sample_preserves_access_errors(tmp_path, monkeypatch):
    inaccessible = tmp_path / "catalog.db"
    inaccessible.write_bytes(b"retained")
    original_stat = Path.stat

    def reject_stat(path, *args, **kwargs):
        if path == inaccessible:
            raise PermissionError("fixture storage is inaccessible")
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", reject_stat)
    with pytest.raises(PermissionError):
        file_tree_bytes(tmp_path)


def test_batch_thinking_control_is_optional_and_binds_run_generation():
    original = _request()
    wire = original.to_dict()
    assert "thinking" not in wire["model"]
    assert canonical_json_hash(NarrativeBatchRequest.from_dict(wire).to_dict()) == canonical_json_hash(
        original.to_dict()
    )
    wire["model"]["thinking"] = "disabled"
    disabled = NarrativeBatchRequest.from_dict(wire)
    assert disabled.model_options["thinking"] == "disabled"
    assert disabled.model_options_json != original.model_options_json
    wire["model"]["thinking"] = "adaptive"
    assert NarrativeBatchRequest.from_dict(wire).model_options_json != disabled.model_options_json


def test_cli_error_is_static_and_does_not_echo_request_secrets(tmp_path, capsys):
    cli = importlib.import_module("company_wiki.automation.narrative_batch_cli")
    request = tmp_path / "request.json"
    request.write_text('{"api_key":"never-print-this-secret"}', encoding="utf-8")
    code = cli.main(["--project-root", str(tmp_path), "--catalog-config", str(tmp_path / "c.json"),
                     "--automation-db", str(tmp_path / "auto.db"), "--work-dir", str(tmp_path / "work"),
                     "--request", str(request)])
    assert code == 1
    captured = capsys.readouterr()
    assert "never-print-this-secret" not in captured.out + captured.err
    assert "NARRATIVE_BATCH_INVALID_REQUEST" in captured.out


@pytest.mark.parametrize("reason,expected", [
    ("SOURCE_LANGUAGE_UNDETERMINED", "SOURCE_LANGUAGE_UNDETERMINED"),
    ("SOURCE_LANGUAGE_TEXT_EXTRACTION_FAILED", "SOURCE_LANGUAGE_TEXT_EXTRACTION_FAILED"),
    ("never-print-this-secret /private/original.pdf", "SOURCE_LANGUAGE_FAILURE"),
])
def test_cli_preserves_closed_language_failure_reason(tmp_path, capsys, monkeypatch, reason, expected):
    from company_wiki.automation import narrative_batch_command
    from company_wiki.automation import narrative_batch_cli as cli
    from company_wiki.source_catalog.narrative_language import NarrativeLanguageError

    request = tmp_path / "request.json"
    request.write_text("{}", encoding="utf-8")
    parsed = _request()
    monkeypatch.setattr(narrative_batch_command.NarrativeBatchRequest, "from_dict", lambda raw: parsed)

    def fail(*args, **kwargs):
        raise NarrativeLanguageError(reason)

    monkeypatch.setattr(narrative_batch_command, "run_summary_batch", fail)
    code = cli.main(["--project-root", str(tmp_path), "--catalog-config", str(tmp_path / "c.json"),
                     "--automation-db", str(tmp_path / "auto.db"), "--work-dir", str(tmp_path / "work"),
                     "--request", str(request)])
    receipt = json.loads(capsys.readouterr().out)
    assert code == 2 and receipt["status"] == "failed"
    assert receipt["error"] == expected
    assert all(row["artifact_ref"] is None for row in receipt["documents"])
    assert "never-print-this-secret" not in json.dumps(receipt)
