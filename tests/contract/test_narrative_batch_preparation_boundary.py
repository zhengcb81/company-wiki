"""Narrative source preparation runs without persistence or the AUTO host."""

import os
from pathlib import Path
import subprocess
import sys


def test_public_planner_binds_source_with_no_runtime_or_catalog(tmp_path):
    project = Path(__file__).resolve().parents[2]
    script = r"""
from importlib.abc import MetaPathFinder
import json
import sys

blocked = (
    "sqlite3", "company_wiki.catalog_storage", "company_wiki.source_catalog.store",
    "company_wiki.source_catalog.catalog", "company_wiki.source_catalog.source_reader",
    "company_wiki.automation.store", "company_wiki.automation.scheduler",
    "company_wiki.automation.supervisor",
)
class Boundary(MetaPathFinder):
    def find_spec(self, name, *args):
        if any(name == prefix or name.startswith(prefix + ".") for prefix in blocked):
            raise AssertionError("PERSISTENCE_IMPORTED:" + name)
        return None
sys.meta_path.insert(0, Boundary())
try:
    import sqlite3
except AssertionError as exc:
    assert str(exc) == "PERSISTENCE_IMPORTED:sqlite3"
else:
    raise AssertionError("SQLite import blocker is ineffective")

from company_wiki.automation.narrative_batch_request import NarrativeBatchRequest
from company_wiki.source_contract import SourceRef, source_id_for_sha256

from company_wiki.automation import narrative_batch_preparation as module
digest = "a" * 64
ref = SourceRef("doc-a", source_id_for_sha256(digest), digest, 123, "text/plain")
request = NarrativeBatchRequest.from_dict({
    "schema_version": "narrative-batch-request/1", "run_id": "batch-a",
    "sources": [ref.to_dict()],
    "profile": "P2", "max_seconds": 30, "max_tokens": 100_000,
    "max_cost_usd": "0.1",
    "model": {"model_id": "local-model", "endpoint": "https://example.invalid/v1/chat/completions",
              "api_key_env": "BATCH_TEST_KEY"},
    "pricing": {"version": "test/1", "input_micro_usd_per_million_tokens": 300_000,
                "output_micro_usd_per_million_tokens": 1_200_000},
})
class Reader:
    def query_ref(self, document_id, source_id, expected_sha256):
        assert (document_id, source_id, expected_sha256) == (ref.document_id, ref.source_id, digest)
        return ref
    def describe_version(self, value):
        assert value == ref
        return {"title": "Company call", "document_kind": "investor_call_transcript", "language": "en",
                "canonical_entity_id": "issuer-1", "fiscal_year": 2025, "fiscal_period": "Q3"}
    def read_policy_sha256(self, value):
        assert value == ref
        return "b" * 64
    def open_version(self, *args, **kwargs):
        raise AssertionError("declared-language source need not be opened during preparation")
reader = Reader()
a = module.build_batch_events(request, reader, now="2026-10-03T10:00:00Z")
b = module.build_batch_events(request, reader, now="2026-10-03T11:00:00Z")
assert a.input_hash == b.input_hash
event, = a.events
assert b.events[0].event_id == event.event_id
wire = json.loads(event.payload_json)
assert wire["source_ref"] == ref.to_dict()
assert wire["expected_read_policy_sha256"] == "b" * 64
assert wire["source_metadata"] == {
    "source_class": "transcript", "title": "Company call",
    "document_kind": "investor_call_transcript", "language": "en",
}
assert a.source_facts[0]["canonical_entity_id"] == "issuer-1"
assert a.source_facts[0]["fiscal_period"] == "Q3"
assert not any(name.startswith(blocked) for name in sys.modules)
"""
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(project / "src")
    completed = subprocess.run(
        [sys.executable, "-B", "-c", script],
        cwd=tmp_path,
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert list(tmp_path.iterdir()) == []
