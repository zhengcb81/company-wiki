"""The processed-document endpoint composes owners through public ports."""

from __future__ import annotations

import ast
import hashlib
from pathlib import Path

import pytest

from company_wiki.source_contract import (
    SourceChunkSinkError,
    SourceProcessingDescriptor,
    SourceReadError,
    SourceRef,
    source_id_for_sha256,
)
from company_wiki.source_catalog.processed_document import read_processed_document
from company_wiki.source_catalog.processed_document_parser import _TempFileParseSession


ROOT = Path(__file__).resolve().parents[2]
PROCESSED_DOCUMENT = ROOT / "src/company_wiki/projection/processed_document.py"


def _function_tree(source: str, name: str) -> ast.FunctionDef:
    module = ast.parse(source)
    return next(
        node for node in module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
    )


def test_processed_reader_uses_the_pathless_stream_and_processing_descriptor_ports():
    source = PROCESSED_DOCUMENT.read_text(encoding="utf-8")
    function = _function_tree(source, "read_processed_document")
    calls = {
        node.func.attr
        for node in ast.walk(function)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }

    assert "describe_processing_version" in calls
    assert "stream_version" in calls
    assert "open_described_version" not in calls


def test_processed_document_endpoint_does_not_reach_into_catalog_storage():
    source = PROCESSED_DOCUMENT.read_text(encoding="utf-8")
    module = ast.parse(source)
    storage_reaches = [
        node.lineno
        for node in ast.walk(module)
        if isinstance(node, ast.Attribute)
        and node.attr == "catalog"
        and isinstance(node.value, ast.Name)
        and node.value.id == "reader"
    ]
    internal_attributes = [
        node.attr
        for node in ast.walk(module)
        if isinstance(node, ast.Attribute)
        and node.attr in {"original_path", "manifest_json", "exact_source_locations"}
    ]
    source_manifest_names = [
        node.id
        for node in ast.walk(module)
        if isinstance(node, ast.Name) and node.id == "SourceManifest"
    ]

    assert storage_reaches == []
    assert internal_attributes == []
    assert source_manifest_names == []


def _descriptor() -> SourceProcessingDescriptor:
    digest = hashlib.sha256(b"x").hexdigest()
    ref = SourceRef(
        document_id="test-document",
        source_id=source_id_for_sha256(digest),
        content_sha256=digest,
        byte_size=1,
        mime_type="application/pdf",
    )
    return SourceProcessingDescriptor(
        source_ref=ref,
        format_hint="pdf",
        source_type="filing",
        entity_ids=("test-entity",),
        published_date=None,
        retrieved_at="2026-01-01T00:00:00Z",
        collector_name="test",
        collector_version="1.0.0",
        immutable_status="immutable",
    )


def test_temp_parse_session_attempts_directory_cleanup_after_discard_failure(monkeypatch):
    session = _TempFileParseSession(_descriptor())
    temporary_path = Path(session._temporary.name)
    cleanup_calls = []
    cleanup = session._temporary.cleanup

    def fail_discard():
        raise OSError("staged file could not be unlinked")

    def observe_cleanup():
        cleanup_calls.append(True)
        cleanup()

    monkeypatch.setattr(session, "discard_candidate", fail_discard)
    monkeypatch.setattr(session._temporary, "cleanup", observe_cleanup)

    with pytest.raises(SourceChunkSinkError, match="cleanup"):
        session.close()

    assert cleanup_calls == [True]
    assert not temporary_path.exists()


def test_source_failure_survives_parser_session_close_failure(caplog):
    descriptor = _descriptor()
    source_failure = SourceReadError("unavailable", "source_read_failed")

    class Reader:
        def describe_processing_version(self, _ref):
            return descriptor

        def describe_version(self, _ref):
            return {}

        def stream_version(self, *_args, **_kwargs):
            raise source_failure

    class Session:
        def close(self):
            raise OSError("temporary directory cleanup failed")

    class Parser:
        def requires_verified_content(self, _descriptor):
            return False

        def begin_stream(self, _descriptor):
            return Session()

    request = {
        "schema_version": "company-wiki-processed-document/1",
        "source_ref": descriptor.source_ref.to_dict(),
    }

    with pytest.raises(SourceReadError) as caught:
        read_processed_document(Reader(), request, parser=Parser())

    assert caught.value.reason == "source_read_failed"
    assert "Parser session cleanup also failed" in caplog.text


def test_cold_processed_document_ports_need_no_persistence_runtime():
    import os
    import subprocess
    import sys

    program = """
from hashlib import sha256
from importlib import import_module
import sys
from types import SimpleNamespace

blocked = ("sqlite3", "company_wiki.catalog_storage", "company_wiki.source_catalog.store",
           "company_wiki.source_catalog.service", "company_wiki.source_catalog.source_reader",
           "company_wiki.automation")
class RefuseRuntime:
    def find_spec(self, fullname, path=None, target=None):
        if any(fullname == prefix or fullname.startswith(prefix + ".") for prefix in blocked):
            raise AssertionError("concrete runtime reached: " + fullname)
        return None

sys.meta_path.insert(0, RefuseRuntime())
try:
    import_module("sqlite3")
except AssertionError as error:
    assert str(error) == "concrete runtime reached: sqlite3"
else:
    raise AssertionError("the negative control did not block SQLite")

from company_wiki.source_catalog.processed_document_contract import ProcessedParseOutcome
assert "company_wiki.source_catalog.processed_document_parser" not in sys.modules
from company_wiki.source_catalog.processed_document import read_processed_document
from company_wiki.source_catalog.processed_document_parser import ProcessedParseOutcome as LegacyResult
assert LegacyResult is ProcessedParseOutcome
from company_wiki.source_contract import (
    SourceProcessingDescriptor, SourceRef, VerifiedContent, source_id_for_sha256,
)

original = b"Product shipments remain subject to customer approval."
digest = sha256(original).hexdigest()
ref = SourceRef(document_id="d-a", source_id=source_id_for_sha256(digest),
                content_sha256=digest, byte_size=len(original), mime_type="text/html")
descriptor = SourceProcessingDescriptor(
    source_ref=ref, format_hint="html", source_type="filing", entity_ids=("entity-a",),
    published_date=None, retrieved_at="2026-01-01T00:00:00Z", collector_name="fixture",
    collector_version="1.0.0", immutable_status="immutable",
)
opened = VerifiedContent(document_id=ref.document_id, source_id=ref.source_id,
    content_sha256=digest, data=original, byte_size=len(original),
    read_at="2026-01-01T00:00:00Z", policy_sha256="a" * 64, source_read_policy_sha256="b" * 64)
manifest = {"document_id": ref.document_id, "source_id": ref.source_id}
calls = []

def describe(requested):
    assert requested == ref
    calls.append("descriptor")
    return descriptor

def read_manifest(requested):
    assert requested == ref
    calls.append("manifest")
    return manifest

def open_version(requested, *, purpose, budget):
    assert requested == ref and purpose == "source_export" and budget is None
    calls.append("bytes")
    return opened

def require_direct(requested):
    assert requested is descriptor
    return True

def parse(contents, requested):
    assert contents is opened and requested is descriptor
    calls.append("parse")
    return ProcessedParseOutcome("wire-parser", "1", "complete", (), True, None, (), None,
                                 ({"unit_id": "u-a", "raw_text": original.decode()},))

reader = SimpleNamespace(describe_processing_version=describe, describe_version=read_manifest,
                         open_version=open_version)
parser = SimpleNamespace(requires_verified_content=require_direct, parse_verified_content=parse)
output = read_processed_document(reader, {"schema_version": "company-wiki-processed-document/1",
                                           "source_ref": ref.to_dict()}, parser=parser)
assert calls == ["descriptor", "manifest", "bytes", "parse"]
assert output["status"] == "complete" and output["source_ref"] == ref.to_dict()
assert output["manifest"] == manifest and output["units"][0]["raw_text"] == original.decode()
assert not any(module.startswith(blocked) for module in sys.modules)
"""
    completed = subprocess.run(
        [sys.executable, "-B", "-c", program],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=25,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert completed.returncode == 0, completed.stderr

@pytest.mark.parametrize("streamed", [False, True])
def test_processed_projection_uses_only_supplied_live_ports(streamed):
    import os
    import subprocess
    import sys

    program = """
from hashlib import sha256
from importlib import import_module
import sys
from types import SimpleNamespace

blocked = (
    "sqlite3", "company_wiki.catalog_storage", "company_wiki.automation",
    "company_wiki.source_catalog",
    "company_wiki.document_normalization", "company_wiki.parser_adapters",
    "requests", "urllib.request", "httpx", "fitz", "playwright",
)

class RefuseConcreteRuntime:
    def find_spec(self, fullname, path=None, target=None):
        if any(fullname == name or fullname.startswith(name + ".") for name in blocked):
            raise AssertionError("concrete parsed-document runtime reached: " + fullname)
        return None

sys.meta_path.insert(0, RefuseConcreteRuntime())
try:
    import_module("sqlite3")
except AssertionError as error:
    assert str(error) == "concrete parsed-document runtime reached: sqlite3"
else:
    raise AssertionError("SQLite negative control did not work")

from company_wiki.document_model import ProcessedParseOutcome
from company_wiki.projection import read_processed_document
from company_wiki.source_contract import (
    SourceProcessingDescriptor, SourceRef, VerifiedContent, VerifiedVersionReceipt, source_id_for_sha256,
)

raw = b"New service products expanded after approval."
digest = sha256(raw).hexdigest()
ref = SourceRef(document_id="d-test", source_id=source_id_for_sha256(digest),
    content_sha256=digest, byte_size=len(raw), mime_type="text/plain")
descriptor = SourceProcessingDescriptor(ref, "txt", "filing", ("entity-id",), None,
    "2026-01-01T00:00:00Z", "test-collector", "1", "immutable")
stamp = "2026-01-01T00:00:00Z"
receipt = VerifiedVersionReceipt(ref.document_id, ref.source_id, digest, len(raw), stamp, "a"*64, "b"*64)
content = VerifiedContent(document_id=ref.document_id, source_id=ref.source_id,
    content_sha256=digest, data=raw, byte_size=len(raw), read_at=stamp,
    policy_sha256="a"*64, source_read_policy_sha256="b"*64)
manifest = {"document_id": ref.document_id, "source_id": ref.source_id}
result = ProcessedParseOutcome("injected-parser", "1", "complete", (), True, None, (), None,
    ({"unit_id": "u1", "content": raw.decode()},))
calls = []

def describe(requested_ref):
    assert requested_ref == ref
    return descriptor

def manifest_for(requested_ref):
    assert requested_ref == ref
    return manifest

def open_bytes(requested_ref, *, purpose, budget):
    assert requested_ref == ref and purpose == "source_export" and budget is None
    calls.append("open")
    return content

def parse_content(value, facts):
    assert value is content and facts is descriptor
    calls.append("parse")
    return result

def parse_stream(observed):
    assert observed is receipt
    calls.append("parse")
    return result

session = SimpleNamespace(parse_verified=parse_stream, close=lambda: calls.append("close"))

def open_stream(requested_ref, *, sink, purpose, budget):
    assert requested_ref == ref and purpose == "source_export" and budget is None and sink is session
    calls.append("stream")
    return receipt

is_streamed = sys.argv[1] == "streamed"
source_port = SimpleNamespace(describe_processing_version=describe, describe_version=manifest_for,
    **({"stream_version": open_stream} if is_streamed else {"open_version": open_bytes}))
parser_port = SimpleNamespace(requires_verified_content=lambda facts: not is_streamed,
    **({"begin_stream": lambda facts: session} if is_streamed else {"parse_verified_content": parse_content}))
actual = read_processed_document(source_port, {"schema_version": "company-wiki-processed-document/1",
    "source_ref": ref.to_dict()}, parser=parser_port)
assert calls == (["stream", "parse", "close"] if is_streamed else ["open", "parse"])
assert actual["schema_version"] == "company-wiki-processed-document/1"
assert actual["source_ref"] == ref.to_dict() and actual["manifest"] == manifest
assert actual["units"][0]["content"] == raw.decode() and actual["status"] == "complete"
assert actual["parser"]["name"] == "injected-parser"
"""
    completed = subprocess.run(
        [sys.executable, "-B", "-c", program, "streamed" if streamed else "direct"],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
        timeout=25, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert completed.returncode == 0, completed.stderr
