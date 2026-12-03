"""Native opt-in transcript publishing and cold reads of one unchanged carrier."""

import base64
import hashlib
import io
import json

import pytest

from company_wiki.source_catalog import transcript_import_command
from company_wiki.source_catalog import transcript_projection
from company_wiki.source_catalog.source_request import SourceRequest
from company_wiki.source_catalog.transcript_import import TranscriptImportError

from test_transcript_import_cli_e2e import FF_WIRE, _assert_no_local_path, _run_bytes, _scratch_root, _stored_files, _wire


def _selected_wires():
    texts = ["CEO: Initial overseas commentary.\nAnalyst: Earlier assumptions?",
             "CEO: Updated 亚洲 growth assumptions.\nAnalyst: Different edition on the same call day."]
    records = [
        {"symbol": "MSFT", "year": 2026, "quarter": 3,
         "date": "2026-07-22T16:30:00Z", "content": text}
        for text in texts
    ]
    original = json.dumps(records, ensure_ascii=False, indent=2).encode("utf-8")
    original_sha = hashlib.sha256(original).hexdigest()
    observed_time = "2026-07-22T16:30:00+00:00"
    wires = []
    for index, text in enumerate(texts):
        archive = _wire(FF_WIRE)
        payload = archive["transcript_result"]
        content_sha = hashlib.sha256(text.encode()).hexdigest()
        key_material = json.dumps(["MSFT", 2026, 3, observed_time, content_sha],
                                  separators=(",", ":")).encode()
        payload.update(
            provider_payload_base64=base64.b64encode(original).decode("ascii"),
            provider_payload_sha256=original_sha,
            canonical_content_sha256=content_sha,
            content_bytes=len(text.encode()), publication_date=None, as_of_cutoff_verified=False,
            selected_record={
                "key": "fmp-record/1:" + hashlib.sha256(key_material).hexdigest(),
                "index": index, "pointer": f"/{index}/content", "call_date": "2026-07-22",
                "observed_time": observed_time, "canonical_content_sha256": content_sha,
                "content_bytes": len(text.encode()),
            },
        )
        wires.append(archive)
    return original, texts, wires


def _bytes(envelope):
    return json.dumps(envelope, ensure_ascii=False).encode("utf-8")


def test_two_same_date_views_publish_one_raw_and_cold_read_via_native_cli(tmp_path):
    root = _scratch_root(tmp_path, "selected-native")
    original, texts, wires = _selected_wires()
    responses = []
    for index, wire in enumerate(wires):
        result = _run_bytes(root, _bytes(wire), "--selected-view")
        assert result.returncode == 0, result.stderr
        receipt = json.loads(result.stdout)
        assert receipt["schema_version"] == "company-wiki-transcript-import-response/4"
        assert receipt["canonical_status"] == ("imported_new" if index == 0 else "reused_existing")
        assert receipt["selected_view"]["record"]["pointer"] == f"/{index}/content"
        assert receipt["selected_view"]["publication_date"] is None
        assert receipt["selected_view"]["as_of_cutoff_verified"] is False
        responses.append(receipt)

    left, right = responses
    assert left["source_ref"] == right["source_ref"]
    assert left["selected_view"]["projection_id"] != right["selected_view"]["projection_id"]
    originals = _stored_files(root)
    assert len(originals) == 1 and originals[0].read_bytes() == original
    source_meta = json.loads(originals[0].with_name(originals[0].name + ".source.json").read_bytes())
    assert source_meta["provider"] == "fmp"

    fetched = _run_bytes(
        root, b"", "--read-view", left["selected_view"]["projection_id"],
        "--read-view", right["selected_view"]["projection_id"],
        "--max-original-bytes", str(len(original)),
    )
    assert fetched.returncode == 0, fetched.stderr
    data = json.loads(fetched.stdout)
    assert data["schema_version"] == "company-wiki-transcript-view-read/1"
    assert data["status"] == "read"
    assert [view["text_utf8"].rstrip("\n") for view in data["views"]] == texts
    for view in data["views"]:
        assert all(line["source_locator"].startswith("byte:") for line in view["lines"])
        assert view["view"]["source_ref"] == left["source_ref"]
    _assert_no_local_path(data, root)
    assert len(_stored_files(root)) == 1


def test_selected_mode_keeps_existing_as_of_bound_before_publication(tmp_path):
    root = _scratch_root(tmp_path, "selected-before-call")
    _, _, wires = _selected_wires()
    wire = wires[1]
    wire["source_request"]["as_of_date"] = "2026-07-21"
    wire["transcript_result"]["as_of_date"] = "2026-07-21"
    wire["transcript_result"]["request_id"] = SourceRequest(**wire["source_request"]).request_id
    with pytest.raises(TranscriptImportError, match="invalid FMP cutoff metadata"):
        transcript_import_command.run_import(root, io.BytesIO(_bytes(wire)), selected_view=True)
    result = _run_bytes(root, _bytes(wire), "--selected-view")
    assert result.returncode == 2
    receipt = json.loads(result.stdout)
    assert receipt["status"] == "rejected"
    assert not _stored_files(root)
    assert not (root / ".source_catalog" / "transcript-views").exists()


def test_failed_selected_view_write_never_reports_publication_and_parent_can_retry(tmp_path, monkeypatch):
    root = _scratch_root(tmp_path, "selected-retry")
    original, _, wires = _selected_wires()
    raw = _bytes(wires[1])

    def unavailable(*_args, **_kwargs):
        raise OSError("derived view store unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(transcript_projection, "_save", unavailable)
        with pytest.raises(OSError, match="derived view store unavailable"):
            transcript_import_command.run_import(root, io.BytesIO(raw), selected_view=True)

    stored = _stored_files(root)
    assert len(stored) == 1 and stored[0].read_bytes() == original
    assert not list((root / ".source_catalog" / "transcript-views").glob("*.json"))
    retry = transcript_import_command.run_import(root, io.BytesIO(raw), selected_view=True)
    assert retry["canonical_status"] == "reused_existing"
    assert retry["selected_view"]["record"]["index"] == 1
    assert _stored_files(root) == stored


def test_selected_scope_is_attested_and_lookup_distinguishes_already_present(tmp_path):
    root = _scratch_root(tmp_path, "selected-scope")
    _, _, wires = _selected_wires()
    wire = wires[1]
    record_key = wire["transcript_result"]["selected_record"]["key"]
    lookup = {
        "schema_version": "company-wiki-transcript-view-lookup-request/1",
        "source_request": {**wire["source_request"], "allow_download": False},
        "exchange": "NASDAQ", "record_key": record_key,
    }
    def query(value):
        result = _run_bytes(root, _bytes(value), "--lookup-view")
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    assert query(lookup)["status"] == "not_found"
    result = _run_bytes(root, _bytes(wire), "--selected-view")
    assert result.returncode == 0, result.stderr
    view = json.loads(result.stdout)["selected_view"]
    assert view["schema_version"] == "fmp-transcript-view/2"
    assert view["listing"] == {
        "entity": wire["source_request"]["entity"], "security_id": "MSFT",
        "market": "US", "exchange": "NASDAQ", "provider": "fmp",
    }
    assert query(lookup)["projection_id"] == view["projection_id"]
    assert query({**lookup, "record_key": wires[0]["transcript_result"]["selected_record"]["key"]})["status"] == "scope_present"
    assert query({**lookup, "exchange": "NYSE"})["status"] == "not_found"
    cold = _run_bytes(root, b"", "--read-view", view["projection_id"], "--reference-only")
    assert cold.returncode == 0, cold.stderr
    assert json.loads(cold.stdout)["views"] == [{"view": view}]


def test_failed_selected_view_scope_remains_pending_until_exact_replay(tmp_path, monkeypatch):
    root = _scratch_root(tmp_path, "selected-scope-pending")
    _, _, wires = _selected_wires()
    wire = wires[1]
    lookup = {
        "schema_version": "company-wiki-transcript-view-lookup-request/1",
        "source_request": {**wire["source_request"], "allow_download": False},
        "exchange": "NASDAQ", "record_key": wire["transcript_result"]["selected_record"]["key"],
    }

    def fail(*args, **kwargs):
        raise OSError("view publication interrupted")

    with monkeypatch.context() as scoped:
        scoped.setattr(transcript_projection, "_save", fail)
        with pytest.raises(OSError, match="publication interrupted"):
            transcript_import_command.run_import(root, io.BytesIO(_bytes(wire)), selected_view=True)
    pending = transcript_import_command.run_lookup_view(root, io.BytesIO(_bytes(lookup)))
    assert pending["status"] == "pending" and pending["projection_id"] is None
    exact = transcript_import_command.run_import(root, io.BytesIO(_bytes(wire)), selected_view=True)
    found = transcript_import_command.run_lookup_view(root, io.BytesIO(_bytes(lookup)))
    assert found["projection_id"] == exact["selected_view"]["projection_id"]
    assert exact["canonical_status"] == "reused_existing"
    assert len(_stored_files(root)) == 1
