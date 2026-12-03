"""W03 responsibilities: immutable official import and honest bounded discovery."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import tempfile
import socket
import sqlite3
from threading import Event
from support import narrative_batch_fixtures as batch_fixtures

# Capture before the hermetic autouse fixture. Windows asyncio uses a local
# socket pair even for an httpx MockTransport; only that local pair is allowed.
import pytest
from company_wiki.source_catalog.models import CatalogConfig, RootSpec
from company_wiki.source_catalog.service import SourceCatalog
from company_wiki.source_catalog.source_reader import SourceRef, SourceVersionReader
from company_wiki.source_catalog.canonical_writer import CanonicalSourceWriter
from company_wiki.source_catalog.official_source_flow import (
    OfficialSourceError, import_official_source, list_retained_official_captures, recover_official_source,
)


_SOCKET_CONNECT = socket.socket.connect


@contextmanager
def owned_lake():
    with tempfile.TemporaryDirectory(prefix="cwpaW03-") as folder:
        root = Path(folder)
        (root / "companies").mkdir()
        catalog = SourceCatalog(
            CatalogConfig(
                project_root=root,
                catalog_dir=root / "catalog",
                roots=(RootSpec("company_raw", root / "companies", "company_raw"),),
            )
        )
        try:
            yield root, catalog
        finally:
            catalog.close()
    assert not root.exists()


def request(
    data,
    *,
    entity="Acme",
    kind="investor_relations",
    mime="text/html",
    published="2026-08-26",
    language="en",
):
    return {
        "schema_version": "official-source-import-request/1",
        "request_id": "w03-test-1",
        "source": {
            "entity": entity,
            "market": "US",
            "security_id": "ACME" if entity == "Acme" else None,
            "document_kind": kind,
            "title": entity + " business update",
            "publisher": entity,
            "source_url": "https://official.example/" + entity + "/update",
            "published_date": published,
            "fiscal_year": None,
            "fiscal_period": None,
            "language": language,
        },
        "content_sha256": hashlib.sha256(data).hexdigest(),
        "mime_type": mime,
        "max_bytes": 1048576,
        "capture_receipt": {
            "capture_method": "local_document",
            "tool_name": "w03-fixture",
            "tool_call_id": "fixture-1",
            "captured_at": "2026-10-09T00:00:00Z",
            "response_bytes": len(data),
            "content_sha256": hashlib.sha256(data).hexdigest(),
        },
    }


def _import(catalog, data, **kw):
    from company_wiki.source_catalog.official_source_flow import import_official_source

    return import_official_source(catalog, original=data, request=request(data, **kw))


def test_official_import_is_pathless_byte_verified_and_idempotent():
    data = b"<html><h1>Acme business update</h1><p>We launched a new product and expanded overseas capacity.</p></html>"
    with owned_lake() as (root, catalog):
        first = _import(catalog, data)
        assert first["schema_version"] == "official-source-import-result/1"
        ref = SourceVersionReader(catalog).query_ref(
            **{k: first["source_ref"][k] for k in ["document_id", "source_id"]},
            expected_sha256=first["source_ref"]["content_sha256"],
        )
        assert (
            SourceVersionReader(catalog).open_version(ref, purpose="source_export").data
            == data
        )
        before = {
            p: p.read_bytes() for p in (root / "companies").rglob("*") if p.is_file()
        }
        other = request(data)
        other["request_id"] = "another-attempt"
        other["capture_receipt"]["tool_call_id"] = "another-capture"
        from company_wiki.source_catalog.official_source_flow import (
            import_official_source,
        )

        again = import_official_source(catalog, original=data, request=other)
        assert (
            again["status"] == "deduplicated"
            and first["source_ref"] == again["source_ref"]
        )
        assert before == {
            p: p.read_bytes() for p in (root / "companies").rglob("*") if p.is_file()
        }
        assert "canonical_path" not in json.dumps(first) and str(
            root
        ) not in json.dumps(first)
        assert len([p for p in (root / "companies").rglob("*.html")]) == 1
        changed = _import(catalog, data.replace(b"new product", b"second new product"))
        assert changed["source_ref"] != first["source_ref"]
        assert all(p.read_bytes() == b for p, b in before.items())



@pytest.mark.parametrize("variation", ["encoding", "encoding_from_lang", "western_fallback", "locale", "long_id", "extra_metadata"])
def test_official_source_import_reads_compatible_originals_through_one_owner(variation):
    from company_wiki.document_normalization.html_parser import decode_html_bytes
    from company_wiki.source_catalog.official_source_flow import import_official_source

    text = '<html><h1>Corporate update</h1><p>Export capacity expanded.</p></html>'
    data = text.encode()
    if variation == "encoding":
        text = '<html><head><meta charset="gb18030"></head><body><p>海外业务扩大</p></body></html>'
        data = text.encode("gb18030")
    elif variation == "encoding_from_lang":
        text = '<html lang="zh-Hans"><body><p>海外业务扩大</p></body></html>'
        data = text.encode("gb18030")
    elif variation == "western_fallback":
        text = '<html lang="en"><body><p>Orders in Québec</p></body></html>'
        data = text.encode("windows-1252")
    value = request(data, entity="Neutral Instruments")
    source = value["source"]
    if variation == "locale":
        source.update(market="JP", language="ja", security_id="7213")
    if variation == "long_id":
        source["security_id"] = "GROUP.CLASS.LISTING.MAIN.BUSINESS"
    if variation == "extra_metadata":
        source["producer_annotation"] = {"synthetic_note": "unknown capture field"}
    with owned_lake() as (root, catalog):
        result = import_official_source(catalog, original=data, request=value)
        ref_payload = result["source_ref"]
        owner = SourceVersionReader(catalog)
        ref = owner.query_ref(ref_payload["document_id"], ref_payload["source_id"], ref_payload["content_sha256"])
        assert owner.open_version(ref, purpose="source_export").data == data
        assert decode_html_bytes(data)[0] == text
        stored = catalog.reader.exact_source_version(ref.document_id)
        assert "producer_annotation" not in stored["metadata_json"]
        if variation == "extra_metadata":
            assert "producer_annotation" not in json.dumps(result)
            assert all(b"unknown capture field" not in path.read_bytes() for path in root.rglob("*.json"))
        if variation == "locale":
            assert result["metadata"]["market"] == "JP" and result["metadata"]["language"] == "ja"
        if variation == "long_id":
            assert result["metadata"]["security_id"] == source["security_id"]
        assert len(list((root / "companies").rglob("*.html"))) == 1


@pytest.mark.parametrize(("key", "value"), [
    ("market", "JP/TEST"), ("security_id", "../another-location"), ("security_id", "X" * 65),
    ("language", "ja/unknown"),
])
def test_official_source_import_still_rejects_malformed_identity_fields(key, value):
    from company_wiki.source_catalog.official_source_flow import OfficialSourceError, import_official_source

    data = b"<html><h1>Export capacity expanded</h1></html>"
    declared = request(data)
    declared["source"][key] = value
    with owned_lake() as (root, catalog):
        with pytest.raises(OfficialSourceError, match="invalid_" + key):
            import_official_source(catalog, original=data, request=declared)
        assert not list((root / "companies").rglob("*.html"))


@pytest.mark.parametrize("entity", ["Microsoft", "OpenAI"])
def test_other_company_and_unknown_dates_are_never_relabelled(entity):
    with owned_lake() as (_, catalog):
        result = _import(
            catalog,
            f"<html><h1>{entity}</h1><p>Customer demand exceeds available supply.</p></html>".encode(),
            entity=entity,
            published=None,
            language="unknown",
        )
        m = result["metadata"]
        assert (
            m["entity"] == entity
            and m["published_date"] is None
            and m["fiscal_year"] is None
        )
        ref = result["source_ref"]
        reader = SourceVersionReader(catalog)
        actual = reader.describe_version(
            reader.query_ref(
                ref["document_id"], ref["source_id"], ref["content_sha256"]
            )
        )
        assert (
            actual["display_name"] == entity
            and actual["published_date"] is None
            and actual["fiscal_year"] is None
        )
        assert result["capture_receipt"]["captured_at"] != "" + str(
            actual["published_date"]
        )


@pytest.mark.parametrize(
    "data,mime,error",
    [
        (
            b"<html><title>Access Denied</title><body>Access Denied</body></html>",
            "text/html",
            "response_is_error",
        ),
        (b"%PDF-1.4\n%%EOF", "application/pdf", "invalid_pdf"),
        (b"<html>not a PDF</html>", "application/pdf", "mime_mismatch"),
    ],
)
def test_bad_originals_refused_before_canonical_write(data, mime, error):
    from company_wiki.source_catalog.official_source_flow import OfficialSourceError

    with owned_lake() as (root, catalog):
        with pytest.raises(OfficialSourceError, match=error):
            _import(catalog, data, mime=mime)
        assert not list((root / "companies").rglob("*"))
        assert not list((root / "catalog/staging").glob("*"))


def test_bad_sha_refused_and_failed_import_cleans_only_owned_staging(monkeypatch):
    from company_wiki.source_catalog.official_source_flow import (
        import_official_source,
        OfficialSourceError,
    )

    data = b"CEO: We launched a new product and expanded overseas capacity."
    with owned_lake() as (root, catalog):
        req = request(data, mime="text/plain", kind="investor_call_transcript")
        req["content_sha256"] = "0" * 64
        with pytest.raises(OfficialSourceError, match="source_sha_mismatch"):
            import_official_source(catalog, original=data, request=req)
        assert not list((root / "companies").rglob("*"))


def test_discovery_notice_dynamic_future_and_unknown_are_explicit():
    from company_wiki.source_catalog.official_discovery import (
        discover_official_documents,
    )

    html = """<html><h1>Acme investor relations</h1><div>Loading</div>
    <article><time datetime="2026-09-10"></time><a href="/notice">Upcoming conference event notice</a></article>
    <article><time datetime="2026-10-21"></time><a href="/speech.pdf">Investor presentation business expansion</a></article>
    <article><time datetime="2026-08-26"></time><a href="/call.pdf">Q2 earnings call transcript</a></article>
    <a href="/unknown.pdf">Business presentation</a></html>""".encode()
    out = discover_official_documents(
        [
            {
                "url": "https://official.example/ir",
                "original": html,
                "mime_type": "text/html",
                "capture_id": "real-fixture-receipt",
            }
        ],
        entity="Acme",
        as_of_date="2026-10-09",
        start_date="2026-02-01",
        max_items=30,
        max_bytes=8388608,
    )
    by = {x["source_url"]: x for x in out["candidates"]}
    # W11: event notices carry a material clue (业绩说明会/conference call) so
    # they surface as index_notice; "Investor presentation business expansion"
    # on 2026-10-21 is after as-of and lands in excluded, not candidates.
    assert by["https://official.example/notice"]["disposition"] == "index_notice"
    assert (
        by["https://official.example/call.pdf"]["document_kind"]
        == "investor_call_transcript"
    )
    assert (
        by["https://official.example/unknown.pdf"]["published_date"] is None
        and by["https://official.example/unknown.pdf"]["disposition"] == "date_unknown"
    )
    assert "https://official.example/speech.pdf" not in by
    assert out["excluded"] == [
        {
            "source_url": "https://official.example/speech.pdf",
            "published_date": "2026-10-21",
            "reason": "after_as_of",
        }
    ]
    assert (
        out["coverage_status"] == "partial"
        and "dynamic_content_unresolved" in out["limitations"]
    )
    assert out["receipt"]["event_ids"] == ["real-fixture-receipt"]


def test_discovery_limits_do_not_turn_truncation_into_no_materials():
    from company_wiki.source_catalog.official_discovery import (
        discover_official_documents,
    )

    body = b'<html><a href="/one.pdf">Earnings call</a><a href="/two.pdf">Investor business presentation</a></html>'
    out = discover_official_documents(
        [
            {
                "url": "https://official.example/ir",
                "original": body,
                "mime_type": "text/html",
                "capture_id": "fixture",
            }
        ],
        entity="Acme",
        as_of_date="2026-10-09",
        start_date="2026-02-01",
        max_items=1,
        max_bytes=8388608,
    )
    assert (
        out["coverage_status"] == "partial"
        and "item_limit_reached" in out["limitations"]
        and len(out["candidates"]) == 1
    )


def test_pdf_call_is_normalized_as_pdf_and_unknown_language_is_detected():
    from company_wiki.automation.narrative_batch import build_batch_events
    from company_wiki.automation.narrative_batch_request import NarrativeBatchRequest
    import pymupdf as fitz

    doc = fitz.open()
    doc.new_page().insert_text(
        (72, 72),
        "CEO: Company launched a new product and expanded overseas capacity for customers.",
    )
    data = doc.tobytes()
    doc.close()
    with owned_lake() as (_, catalog):
        result = _import(
            catalog,
            data,
            mime="application/pdf",
            kind="investor_call_transcript",
            language="unknown",
        )
        req = NarrativeBatchRequest.from_dict(
            {
                "schema_version": "narrative-batch-request/1",
                "run_id": "pdf-official",
                "sources": [result["source_ref"]],
                "profile": "P1",
                "max_seconds": 10,
                "max_tokens": 10000,
                "max_cost_usd": "1",
                "model": {
                    "model_id": "fixture",
                    "endpoint": "http://127.0.0.1:1/v1/chat/completions",
                    "api_key_env": "FAKE",
                    "allow_local_http": True,
                },
                "pricing": {
                    "version": "test/1",
                    "input_micro_usd_per_million_tokens": 0,
                    "output_micro_usd_per_million_tokens": 0,
                },
            }
        )
        binding = build_batch_events(
            req, SourceVersionReader(catalog), now="2026-10-09T00:00:00Z"
        )
        payload = json.loads(binding.events[0].payload_json)
        assert (
            payload["source_metadata"]["source_class"] == "filing"
        )  # carrier parser class; actual kind remains transcript
        assert payload["source_metadata"]["document_kind"] == "investor_call_transcript"
        assert payload["source_metadata"]["language"] == "en"


def test_format_selection_replay_32_spans_parses_original_once(monkeypatch):
    from company_wiki.document_normalization import normalize_document
    from company_wiki.source_catalog.narrative_evidence import select_narrative_evidence
    import company_wiki.source_catalog.narrative_material_replay as replay
    from types import SimpleNamespace
    from company_wiki.source_contract import source_id_for_sha256
    from company_wiki.source_catalog.narrative_formats import parser_component

    data = (
        "<html>"
        + "".join(
            "<p>Company launched a new product line "
            + str(n)
            + " and expanded overseas capacity for customers.</p>"
            for n in range(32)
        )
        + "</html>"
    ).encode()
    sha = hashlib.sha256(data).hexdigest()
    sid = source_id_for_sha256(sha)
    doc = normalize_document(
        data, source_id=sid, source_sha256=sha, mime_type="text/html"
    )
    package = select_narrative_evidence(
        doc.structure,
        title="Company business update",
        existing_kind="investor_relations",
    )
    assert len(package.evidence_spans) == 32
    calls = []
    from company_wiki.document_normalization import normalize as normalization_owner
    from company_wiki.source_catalog.narrative_normalization import NarrativeNormalization
    port = NarrativeNormalization()
    original = normalization_owner._parse_html

    def counted(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(normalization_owner, "_parse_html", counted)
    name, version = parser_component("text/html")
    selected = SimpleNamespace(
        source_ref=SimpleNamespace(
            source_id=sid,
            content_sha256=sha,
            byte_size=len(data),
            mime_type="text/html",
        ),
        source_metadata=SimpleNamespace(source_class="filing",language=package.evidence_spans[0].structured_value["language"]),
        versions=SimpleNamespace(parser=version),
        evidence_spans=package.evidence_spans,
    )
    assert replay.replay_narrative_evidence(data, selected, normalization=port) == 32 and len(calls) == 1
    selected.versions.parser = "different-parser-generation"
    with pytest.raises(replay.NarrativeReplayError):
        replay.replay_narrative_evidence(data, selected, normalization=port)


@pytest.mark.parametrize(
    "kind,mime,body",
    [
        (
            "investor_call_transcript",
            "text/plain",
            b"Full Conference Call Transcript\nCEO: We expanded overseas production capacity for customers.\n",
        ),
        (
            "investor_call_transcript",
            "application/json",
            b'[{"content":"Full Conference Call Transcript\\nCEO: We launched a new product and expanded overseas capacity."}]',
        ),
    ],
)
def test_txt_and_json_originals_stay_exact_and_real_kind(kind, mime, body):
    with owned_lake() as (_, catalog):
        result = _import(catalog, body, kind=kind, mime=mime)
        ref = result["source_ref"]
        reader = SourceVersionReader(catalog)
        assert (
            reader.open_version(
                reader.query_ref(
                    ref["document_id"], ref["source_id"], ref["content_sha256"]
                ),
                purpose="source_export",
            ).data
            == body
        )
        assert (
            reader.describe_version(
                reader.query_ref(
                    ref["document_id"], ref["source_id"], ref["content_sha256"]
                )
            )["document_kind"]
            == kind
        )


def test_public_import_cli_keeps_source_storage_path_private():
    import os
    import subprocess
    import sys

    repo = Path(__file__).resolve().parents[2]
    body = b"<html><h1>Acme</h1><p>Company launched a new product and expanded overseas capacity.</p></html>"
    with owned_lake() as (root, catalog):
        (root / "config").mkdir()
        cfg = root / "config/catalog.json"
        cfg.write_text(
            json.dumps(
                {
                    "schema_version": "1.0",
                    "catalog_dir": "catalog",
                    "roots": [
                        {
                            "root_id": "company_raw",
                            "path": "companies",
                            "kind": "company_raw",
                        }
                    ],
                }
            ),
            encoding="utf8",
        )
        raw = root / "incoming.html"
        raw.write_bytes(body)
        req = root / "request.json"
        req.write_text(json.dumps(request(body)), encoding="utf8")
        call = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                "-B",
                "-m",
                "company_wiki.source_catalog.official_source_cli",
                "--config",
                str(cfg),
                "--input-file",
                str(raw),
                "--request",
                str(req),
            ],
            cwd=root,
            env={
                **os.environ,
                "PYTHONPATH": os.pathsep.join(
                    [str(repo / "src"), str(repo / "scripts")]
                ),
            },
            capture_output=True,
            text=True,
            encoding="utf8",
            timeout=20,
        )
        assert call.returncode == 0, call.stderr
        out = json.loads(call.stdout)
        assert (
            out["source_ref"]["schema_version"] == "2.0"
            and str(root) not in call.stdout
        )
        assert raw.read_bytes() == body


def test_official_index_http_uses_existing_shared_budget_with_mock_transport(
    monkeypatch,
):
    def local_pair_only(sock, address):
        if address[0] not in {"127.0.0.1", "::1"}:
            raise RuntimeError("external network forbidden in W03")
        return _SOCKET_CONNECT(sock, address)

    monkeypatch.setattr(socket.socket, "connect", local_pair_only)
    import httpx
    from company_wiki.source_catalog.official_discovery import fetch_official_indexes

    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'<html><a href="/call.pdf">Q2 earnings call transcript</a></html>'

    async def respond(req):
        return httpx.Response(
            200, headers={"content-type": "text/html"}, stream=Body(), request=req
        )

    pages, receipts = fetch_official_indexes(
        ["https://official.example/ir"],
        transport=httpx.MockTransport(respond),
        max_bytes=200,
        max_seconds=5,
    )
    assert (
        len(pages) == 1
        and receipts[0]["status"] == "opened"
        and receipts[0]["usage_complete"]
    )
    assert receipts[0]["cumulative_response_bytes"] == len(pages[0]["original"])
    pages, receipts = fetch_official_indexes(
        ["https://official.example/ir"],
        transport=httpx.MockTransport(respond),
        max_bytes=10,
        max_seconds=5,
    )
    assert pages == [] and receipts[0]["status"] == "failed"


loopback_model_server = batch_fixtures.loopback_model_server


def _public_official_import(root, config, body, *, mime, kind, language):
    import os
    import subprocess
    import sys

    repo = Path(__file__).resolve().parents[2]
    identity = hashlib.sha256(body).hexdigest()
    original = root / ("incoming-" + identity[:16])
    original.write_bytes(body)
    value = request(body, mime=mime, kind=kind, language=language)
    request_path = root / ("import-" + identity[:16] + ".json")
    request_path.write_text(json.dumps(value), encoding="utf-8")
    call = subprocess.run(
        [
            sys.executable,
            "-X",
            "utf8",
            "-B",
            "-m",
            "company_wiki.source_catalog.official_source_cli",
            "--config",
            str(config),
            "--project-root",
            str(root),
            "--input-file",
            str(original),
            "--request",
            str(request_path),
        ],
        cwd=root,
        env={
            **os.environ,
            "PYTHONPATH": str(repo / "src"),
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        capture_output=True,
        timeout=20,
    )
    assert call.returncode == 0, call.stderr
    assert str(root).encode() not in call.stdout
    assert original.read_bytes() == body
    return json.loads(call.stdout)


def _configured_invoke(root, config, req_path, llm_config):
    import os
    import subprocess
    import sys

    repo = Path(__file__).resolve().parents[2]
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(repo / "src"), str(repo / "scripts")]),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHON_DOTENV_DISABLED": "1",
    }
    call = subprocess.run(
        [
            sys.executable,
            "-X",
            "utf8",
            "-B",
            str(repo / "scripts/narrative_batch_configured.py"),
            "--llm-config",
            str(llm_config),
            "--allow-local-model-http",
            "--project-root",
            str(root),
            "--catalog-config",
            str(config),
            "--automation-db",
            str(root / "AUTO.sqlite"),
            "--work-dir",
            str(root / "work"),
            "--request",
            str(req_path),
        ],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf8",
        timeout=60,
    )
    assert batch_fixtures.KEY not in call.stdout + call.stderr
    assert "LEGACY WRITER BLOCKED" not in call.stdout + call.stderr
    assert call.stdout.strip(), call.stderr
    return call, json.loads(call.stdout)


def _public_narrative(root, config, operation, request_value):
    import os
    import subprocess
    import sys

    repo = Path(__file__).resolve().parents[2]
    call = subprocess.run(
        [
            sys.executable,
            "-X",
            "utf8",
            "-B",
            "-m",
            "company_wiki.automation.narrative_transport_cli",
            "--config",
            str(config),
            "--operation",
            operation,
        ],
        cwd=root,
        env={
            **os.environ,
            "PYTHONPATH": str(repo / "src"),
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        input=json.dumps(request_value).encode("utf-8"),
        capture_output=True,
        timeout=20,
    )
    assert call.returncode == 0, call.stderr
    assert batch_fixtures.KEY.encode() not in call.stdout + call.stderr
    receipt = json.loads(call.stderr)
    if operation == "read":
        reference = request_value["narrative_ref"]
        assert len(call.stdout) == reference["byte_size"]
        assert hashlib.sha256(call.stdout).hexdigest() == reference["artifact_sha256"]
        assert receipt["narrative_ref"] == reference
        proof_file = os.environ.get("CWPA_W03_PROOF_FILE")
        if proof_file and reference["source_ref"]["mime_type"] == "text/html":
            destination = Path(proof_file).parent
            (destination / "html-bundle.json").write_bytes(call.stdout)
            (destination / "html-read-receipt.json").write_bytes(call.stderr)
            (destination / "html-read-request.json").write_text(
                json.dumps(request_value, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
    return json.loads(call.stdout), receipt


def test_configured_official_three_formats_summary_public_read_and_repeat(
    loopback_model_server, monkeypatch
):
    import pymupdf as fitz
    from company_wiki.automation.source_request import (
        prepare_official_narrative_request,
    )
    from company_wiki.automation.narrative_run_store import NarrativeRunStore

    monkeypatch.setenv("DEEPSEEK_API_KEY", batch_fixtures.KEY)
    doc = fitz.open()
    doc.new_page().insert_text(
        (72, 72),
        "CEO: We launched a new product and expanded overseas capacity for customers.",
    )
    pdf = doc.tobytes()
    doc.close()
    sources = [
        (
            b"<html><h1>Acme business update</h1><p>We launched a new product and expanded overseas capacity for customers.</p></html>",
            "text/html",
            "investor_relations",
            "en",
        ),
        (pdf, "application/pdf", "investor_call_transcript", "unknown"),
        (
            "Full Conference Call Transcript\nCEO: 公司完成海外产能扩张，新产品已完成客户认证并进入量产。\n".encode(),
            "text/plain",
            "investor_call_transcript",
            "zh",
        ),
    ]
    with owned_lake() as (root, catalog):
        (root / "config").mkdir()
        cfg = root / "config/catalog.json"
        cfg.write_text(
            json.dumps(
                {
                    "schema_version": "1.0",
                    "catalog_dir": "catalog",
                    "roots": [
                        {
                            "root_id": "company_raw",
                            "path": "companies",
                            "kind": "company_raw",
                        }
                    ],
                }
            ),
            encoding="utf8",
        )
        results = [
            _public_official_import(
                root, cfg, data, mime=mime, kind=kind, language=language
            )
            for data, mime, kind, language in sources
        ]
        baseline = {
            p: p.read_bytes() for p in (root / "companies").rglob("*") if p.is_file()
        }
        template = {
            "schema_version": "narrative-batch-request/1",
            "run_id": "official-three",
            "profile": "P2",
            "max_seconds": 40,
            "max_tokens": 100000,
            "max_cost_usd": "1",
            "model": {
                "model_id": "stub-model",
                "endpoint": loopback_model_server.endpoint,
                "api_key_env": batch_fixtures.KEY_ENV,
                "max_output_tokens": 400,
                "timeout_seconds": 5,
                "allow_local_http": True,
            },
            "pricing": {
                "version": "fixture-price/1",
                "input_micro_usd_per_million_tokens": 1000000,
                "output_micro_usd_per_million_tokens": 2000000,
            },
        }
        batch = prepare_official_narrative_request(results, batch_template=template)
        req = root / "batch.json"
        req.write_text(json.dumps(batch.to_dict()), encoding="utf8")
        llm = root / "llm.yaml"
        llm.write_text(
            "llm:\n  provider: deepseek\n  model: stub-model\n  base_url: "
            + loopback_model_server.endpoint.removesuffix("/chat/completions")
            + "\n  max_tokens: 8192\n  temperature: 0.7\n",
            encoding="utf8",
        )
        call, output = _configured_invoke(root, cfg, req, llm)
        assert call.returncode == 0 and output["status"] == "completed", (
            call.stderr,
            output,
        )
        assert (
            len(loopback_model_server.requests) == 3
            and not loopback_model_server.errors
        )
        assert output["budget"] == {
            "tokens": 276,
            "estimated_micro_usd": 333,
            "unknown_reservations": 0,
            "unsettled_reservations": 0,
        }
        assert all(row["artifact_ref"] is not None for row in output["documents"])
        proofs = []
        for imported, (_data, _mime, kind, language) in zip(results, sources):
            source = imported["source_ref"]
            exact = SourceVersionReader(catalog).query_ref(
                source["document_id"], source["source_id"], source["content_sha256"]
            )
            assert (
                SourceVersionReader(catalog)
                .open_version(exact, purpose="source_export")
                .data
                == _data
            )
            ref, ref_receipt = _public_narrative(
                root,
                cfg,
                "reference",
                {
                    "schema_version": "narrative-reference-request/1",
                    "source_ref": imported["source_ref"],
                },
            )
            read, read_receipt = _public_narrative(
                root,
                cfg,
                "read",
                {
                    "schema_version": "narrative-read-request/1",
                    "narrative_ref": ref,
                    "as_of_date": "2026-10-09",
                    "expected_source": {
                        "canonical_entity_id": None,
                        "market": "US",
                        "security_id": "ACME",
                        "document_kind": kind,
                        "fiscal_year": None,
                        "fiscal_period": None,
                    },
                },
            )
            assert ref_receipt["status"] == "metadata_only"
            assert read_receipt["replay_status"] == "verified"
            assert read["summary"]["translate"] is False and read["summary"]["draft"][
                "language"
            ] == ("en" if language == "unknown" else language)
            assert read["evidence_spans"] and all(
                span["locator"] for span in read["evidence_spans"]
            )
            assert (
                read["source_ref"]["content_sha256"]
                == imported["source_ref"]["content_sha256"]
            )
            evidence_ids = {span["span_id"] for span in read["evidence_spans"]}
            assert all(
                set(claim["evidence_ids"]) <= evidence_ids
                for claim in read["summary"]["draft"]["claims"]
            )
            proofs.append(
                {
                    "source_ref": source,
                    "narrative_ref": ref,
                    "read_receipt": read_receipt,
                    "parser_versions": read["versions"],
                    "summary_language": read["summary"]["draft"]["language"],
                    "translate": False,
                    "locators": [
                        {"span_id": span["span_id"], "locator": span["locator"]}
                        for span in read["evidence_spans"]
                    ],
                    "selection": read["selection"],
                }
            )
        repeated_imports = [
            _public_official_import(
                root, cfg, data, mime=mime, kind=kind, language=language
            )
            for data, mime, kind, language in sources
        ]
        assert all(
            item["status"] == "deduplicated"
            and item["source_ref"] == original["source_ref"]
            for item, original in zip(repeated_imports, results)
        )
        again, resumed = _configured_invoke(root, cfg, req, llm)
        assert again.returncode == 0 and resumed["budget"] == output["budget"]
        assert len(loopback_model_server.requests) == 3
        assert (
            len(
                NarrativeRunStore(root / "AUTO.sqlite").reservations_for_run(
                    "official-three"
                )
            )
            == 3
        )
        assert baseline == {
            p: p.read_bytes() for p in (root / "companies").rglob("*") if p.is_file()
        }

        import os

        proof_file = os.environ.get("CWPA_W03_PROOF_FILE")
        if proof_file:
            Path(proof_file).write_text(
                json.dumps(
                    {
                        "schema_version": "w03-engineering-proof/1",
                        "fixture_only": True,
                        "supplier_requests": 0,
                        "supplier_cost_usd": "0",
                        "loopback_requests": len(loopback_model_server.requests),
                        "simulated_budget": output["budget"],
                        "repeat_budget": resumed["budget"],
                        "repeat_import_statuses": [
                            item["status"] for item in repeated_imports
                        ],
                        "canonical_bytes_and_sidecars_unchanged": True,
                        "documents": proofs,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )


def test_image_only_pdf_is_parser_incomplete_not_successful_skip(
    loopback_model_server, monkeypatch
):
    import pymupdf as fitz
    from company_wiki.automation.source_request import (
        prepare_official_narrative_request,
    )

    monkeypatch.setenv("DEEPSEEK_API_KEY", batch_fixtures.KEY)
    doc = fitz.open()
    doc.new_page().draw_rect(
        fitz.Rect(70, 70, 200, 200), color=(0, 0, 0), fill=(0, 0, 0)
    )
    pdf = doc.tobytes()
    doc.close()
    with owned_lake() as (root, catalog):
        (root / "config").mkdir()
        cfg = root / "config/catalog.json"
        cfg.write_text(
            json.dumps(
                {
                    "schema_version": "1.0",
                    "catalog_dir": "catalog",
                    "roots": [
                        {
                            "root_id": "company_raw",
                            "path": "companies",
                            "kind": "company_raw",
                        }
                    ],
                }
            ),
            encoding="utf8",
        )
        imported = _import(catalog, pdf, mime="application/pdf", kind="prospectus")
        template = {
            "schema_version": "narrative-batch-request/1",
            "run_id": "image-official",
            "profile": "P2",
            "max_seconds": 15,
            "max_tokens": 10000,
            "max_cost_usd": "1",
            "model": {
                "model_id": "stub-model",
                "endpoint": loopback_model_server.endpoint,
                "api_key_env": batch_fixtures.KEY_ENV,
                "max_output_tokens": 400,
                "timeout_seconds": 5,
                "allow_local_http": True,
            },
            "pricing": {
                "version": "fixture-price/1",
                "input_micro_usd_per_million_tokens": 1000000,
                "output_micro_usd_per_million_tokens": 2000000,
            },
        }
        req = root / "batch.json"
        req.write_text(
            json.dumps(
                prepare_official_narrative_request(
                    [imported], batch_template=template
                ).to_dict()
            ),
            encoding="utf8",
        )
        llm = root / "llm.yaml"
        llm.write_text(
            "llm:\n  provider: deepseek\n  model: stub-model\n  base_url: "
            + loopback_model_server.endpoint.removesuffix("/chat/completions")
            + "\n  max_tokens: 8192\n  temperature: 0.7\n",
            encoding="utf8",
        )
        call, out = _configured_invoke(root, cfg, req, llm)
        assert out["status"] != "completed" and not loopback_model_server.requests
        assert "PARSER_INCOMPLETE" in json.dumps(out)
        assert out["documents"][0]["artifact_ref"] is None


def test_cn_fundraising_index_and_old_ipo_exclusion_are_honest():
    from company_wiki.source_catalog.official_discovery import (
        discover_official_documents,
    )

    body = '<html><article><time datetime="2026-08-15"></time><a href="/convertible.pdf">向不特定对象发行可转换公司债券募集说明书</a></article><article><time datetime="2021-08-15"></time><a href="/ipo.pdf">首次公开发行股票招股说明书</a></article></html>'.encode()
    out = discover_official_documents(
        [
            {
                "url": "https://official.example/cn-ir",
                "original": body,
                "mime_type": "text/html",
                "capture_id": "fixture-cn",
            }
        ],
        entity="另一家公司",
        as_of_date="2026-10-09",
        start_date="2026-02-01",
    )
    assert (
        len(out["candidates"]) == 1 and out["candidates"][0]["entity"] == "另一家公司"
    )
    assert out["candidates"][0]["document_kind"] == "convertible_bond_prospectus"
    assert (
        out["excluded"][0]["reason"] == "before_window"
        and out["no_documents_claimed"] is False
    )


def test_capture_offset_and_supplied_period_metadata_remain_exact():
    from company_wiki.source_catalog.official_source_flow import import_official_source

    body = b"<html><p>Company launched a new product and expanded capacity for customers.</p></html>"
    with owned_lake() as (root, catalog):
        value = request(body)
        value["capture_receipt"]["captured_at"] = "2026-10-09T02:30:00+02:00"
        value["source"].update(
            fiscal_year=2026,
            fiscal_period="Q2",
            period_end="2026-06-30",
            filing_date="2026-08-27",
        )
        result = import_official_source(catalog, original=body, request=value)
        assert result["metadata"]["retrieved_at"] == "2026-10-09T00:30:00Z"
        assert result["metadata"]["published_date"] == "2026-08-26"
        assert result["metadata"]["period_end"] == "2026-06-30"
        sidecar = json.loads(
            next((root / "companies").rglob("*.source.json")).read_text(
                encoding="utf-8"
            )
        )
        assert sidecar["filing_date"] == "2026-08-27"
        assert sidecar["fiscal_year"] == 2026 and sidecar["fiscal_period"] == "Q2"


@pytest.mark.parametrize("mode", ["truncated", "both"])
def test_discovery_cli_never_hides_omitted_local_indexes(mode):
    import os
    import subprocess
    import sys

    repo = Path(__file__).resolve().parents[2]
    body = b'<html><a data-date="2026-08-26" href="/one.pdf">Earnings call</a></html>'
    with owned_lake() as (root, _):
        first = root / "one.html"
        first.write_bytes(body)
        second = root / "two.html"
        second.write_bytes(body.replace(b"one", b"two"))
        value = {
            "schema_version": "official-discovery-request/1",
            "entity": "Acme",
            "start_date": "2026-02-01",
            "as_of_date": "2026-10-09",
            "max_bytes": len(body),
            "pages": [
                {
                    "input_file": str(path),
                    "url": "https://official.example/ir",
                    "mime_type": "text/html",
                    "capture_id": path.stem,
                }
                for path in (first, second)
            ],
        }
        if mode == "both":
            value["urls"] = []
        path = root / "discovery.json"
        path.write_text(json.dumps(value), encoding="utf-8")
        call = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                "-B",
                "-m",
                "company_wiki.source_catalog.official_source_cli",
                "--operation",
                "discover",
                "--request",
                str(path),
            ],
            cwd=root,
            env={**os.environ, "PYTHONPATH": str(repo / "src")},
            capture_output=True,
            timeout=20,
        )
        if mode == "both":
            assert call.returncode == 2 and not call.stdout
        else:
            assert call.returncode == 0, call.stderr
            output = json.loads(call.stdout)
            assert output["coverage_status"] == "partial"
            assert "byte_limit_reached" in output["limitations"]
            assert output["no_documents_claimed"] is False


def test_reused_original_reports_the_persisted_publisher():
    from company_wiki.source_catalog.official_source_flow import import_official_source

    body = b"<html><p>Company launched a new product and expanded capacity for customers.</p></html>"
    with owned_lake() as (_, catalog):
        value = request(body)
        first = import_official_source(catalog, original=body, request=value)
        value["source"]["publisher"] = "Different capture publisher"
        again = import_official_source(catalog, original=body, request=value)
        assert again["source_ref"] == first["source_ref"]
        assert again["metadata"]["publisher"] == first["metadata"]["publisher"]


def test_long_cn_fundraising_business_and_routine_ir_use_existing_selection():
    from company_wiki.document_normalization import normalize_document
    from company_wiki.source_catalog.narrative_evidence import select_narrative_evidence
    from company_wiki.source_catalog.official_source_flow import import_official_source

    body = (
        "<html><h1>向不特定对象发行可转换公司债券募集说明书</h1>"
        + "".join(
            "<p>本文件第"
            + str(index)
            + "页介绍登记程序、资料递交、审批步骤和联系人信息。</p>"
            for index in range(120)
        )
        + "<h2>募集资金用途与海外业务</h2><p>公司完成海外产能扩张，新产品已完成客户认证并进入量产。</p></html>"
    ).encode()
    with owned_lake() as (_, catalog):
        value = request(
            body, entity="另一家公司", kind="convertible_bond_prospectus", language="zh"
        )
        value["source"].update(market="CN", security_id="688012")
        imported = import_official_source(catalog, original=body, request=value)
        ref = imported["source_ref"]
        document = normalize_document(
            body,
            source_id=ref["source_id"],
            source_sha256=ref["content_sha256"],
            mime_type="text/html",
        )
        selected = select_narrative_evidence(
            document.structure,
            title=value["source"]["title"],
            existing_kind="convertible_bond_prospectus",
        )
        assert (
            selected.status == "selected"
            and selected.document_kind == "convertible_bond_prospectus"
        )
        assert selected.coverage_complete and any(
            "海外产能扩张" in (span.raw_text or "") for span in selected.evidence_spans
        )
        assert selected.selected_text_bytes < len(body) // 5
        assert all(
            span.locator and span.source_id == ref["source_id"]
            for span in selected.evidence_spans
        )
        assert (
            imported["metadata"]["entity"] == "另一家公司"
            and imported["metadata"]["market"] == "CN"
        )
        routine = b"<html><p>Shareholder meeting registration contact and attendance procedure.</p></html>"
        routine_sha = hashlib.sha256(routine).hexdigest()
        from company_wiki.source_contract import source_id_for_sha256

        parsed = normalize_document(
            routine,
            source_id=source_id_for_sha256(routine_sha),
            source_sha256=routine_sha,
            mime_type="text/html",
        )
        skip = select_narrative_evidence(
            parsed.structure,
            title="Investor relations management policy",
            existing_kind="investor_relations",
        )
        assert (
            skip.status == "skipped_no_narrative"
            and skip.coverage_complete
            and not skip.evidence_spans
        )


def test_storage_failure_retains_owned_original_and_preserves_other_owners(monkeypatch):
    from company_wiki.source_catalog.official_source_flow import import_official_source
    from company_wiki.source_catalog.canonical_writer import (
        CanonicalSourceWriter,
        CanonicalImportError,
    )

    body = b"<html><p>Company launched a new product and expanded capacity for customers.</p></html>"
    with owned_lake() as (root, catalog):
        first = _import(catalog, body)
        baseline = {
            p: p.read_bytes() for p in (root / "companies").rglob("*") if p.is_file()
        }
        sentinel = root / "catalog/staging/other-owner.txt"
        sentinel.write_bytes(b"pre-existing staging sentinel")

        def fail(*_args, **_kwargs):
            raise CanonicalImportError("fixture_storage_failure")

        monkeypatch.setattr(CanonicalSourceWriter, "import_original_staged", fail)
        changed = body.replace(b"new product", b"new services")
        with pytest.raises(CanonicalImportError, match="fixture_storage_failure"):
            import_official_source(catalog, original=changed, request=request(changed))
        assert sentinel.read_bytes() == b"pre-existing staging sentinel"
        captures = list(sentinel.parent.glob("*.capture.json"))
        assert len(captures) == 1
        state = json.loads(captures[0].read_text(encoding="utf-8"))
        assert (sentinel.parent / state["staged_name"]).read_bytes() == changed
        assert state["request"]["capture_receipt"] == request(changed)["capture_receipt"]
        assert baseline == {
            p: p.read_bytes() for p in (root / "companies").rglob("*") if p.is_file()
        }
        ref = first["source_ref"]
        exact = SourceVersionReader(catalog).query_ref(
            ref["document_id"], ref["source_id"], ref["content_sha256"]
        )
        assert (
            SourceVersionReader(catalog)
            .open_version(exact, purpose="source_export")
            .data
            == body
        )


@pytest.mark.parametrize("image_only", [False, True])
def test_official_presentation_import_preserves_original_and_opaque_content(image_only):
    import io
    from pptx import Presentation

    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    if image_only:
        from PIL import Image
        from pptx.util import Inches
        image = io.BytesIO()
        Image.new("RGB", (40, 30), "white").save(image, format="PNG")
        image.seek(0)
        slide.shapes.add_picture(image, Inches(0), Inches(0))
    else:
        from pptx.util import Inches
        slide.shapes.add_textbox(Inches(0), Inches(0), Inches(4), Inches(1)).text = (
            "Customer demand grows as the company expands production capacity.")
    original = io.BytesIO()
    deck.save(original)
    body = original.getvalue()
    mime = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    with owned_lake() as (root, catalog):
        first = _import(catalog, body, mime=mime, published=None)
        again = _import(catalog, body, mime=mime, published=None)
        assert first["source_ref"] == again["source_ref"] and again["status"] == "deduplicated"
        ref = first["source_ref"]
        reader = SourceVersionReader(catalog)
        exact = reader.query_ref(ref["document_id"], ref["source_id"], ref["content_sha256"])
        assert reader.open_version(exact, purpose="source_export").data == body
        assert len(list((root / "companies").rglob("*.pptx"))) == 1
        assert first["metadata"]["published_date"] is None
        # Successful original storage makes no claim about OCR/text coverage.
        assert "canonical_path" not in json.dumps(first) and str(root) not in json.dumps(first)


@pytest.mark.parametrize("body", [b"<html>not a presentation</html>", b"PK\x03\x04broken"])
def test_invalid_presentation_refused_before_canonical_write(body):
    from company_wiki.source_catalog.official_source_flow import OfficialSourceError
    mime = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    with owned_lake() as (root, catalog):
        with pytest.raises(OfficialSourceError, match="invalid_pptx"):
            _import(catalog, body, mime=mime)
        assert not list((root / "companies").rglob("*"))


def _capture_request(body, mime="text/html"):
    value = request(body, mime=mime)
    value["schema_version"] = "official-source-capture-request/1"
    value["max_seconds"] = 5
    value.pop("capture_receipt")
    value.pop("content_sha256")
    return value


def _mock_local_pair(monkeypatch):
    def local_only(sock, address):
        if address[0] not in {"127.0.0.1", "::1"}:
            raise RuntimeError("external network forbidden in compressed capture fixture")
        return _SOCKET_CONNECT(sock, address)
    monkeypatch.setattr(socket.socket, "connect", local_only)


@pytest.mark.parametrize("coding", ["gzip", "deflate"])
@pytest.mark.parametrize("mime", ["text/html", "application/pdf"])
def test_compressed_capture_public_original_and_zero_get_reuse(monkeypatch, coding, mime):
    import gzip
    import zlib
    import httpx
    from company_wiki.source_catalog.official_source_flow import capture_official_source
    from company_wiki.source_catalog.download_budget import AcquisitionBudget
    _mock_local_pair(monkeypatch)
    if mime == "application/pdf":
        import pymupdf as fitz
        with fitz.open() as doc:
            doc.new_page().insert_text((72,72), "Acme business update: new product awaits customer qualification.")
            body = doc.tobytes()
    else:
        body = b"<html><h1>Acme</h1><p>New product awaits customer qualification.</p></html>"
    wire = gzip.compress(body, mtime=0) if coding == "gzip" else zlib.compress(body)
    calls = []
    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield wire[:1]
            yield wire[1:]
    def provider(req):
        calls.append(str(req.url))
        return httpx.Response(200, headers={"content-type": mime, "content-encoding": coding,
            "content-length": str(len(wire))}, stream=Body())
    with owned_lake() as (_, catalog):
        b = AcquisitionBudget.from_limits(max_response_bytes=1048576, max_seconds=5, max_cost_usd="0")
        value = _capture_request(body, mime)
        out = capture_official_source(catalog, request=value, budget=b, transport=httpx.MockTransport(provider))
        reader = SourceVersionReader(catalog)
        rawref = out["source_ref"]
        ref = reader.query_ref(rawref["document_id"], rawref["source_id"], rawref["content_sha256"])
        assert reader.open_version(ref, purpose="source_export").data == body
        assert rawref["content_sha256"] == hashlib.sha256(body).hexdigest()
        assert rawref["byte_size"] == len(body)
        assert out["acquisition_usage"]["response_bytes"] == len(body)
        receipt = out["capture_receipt"]
        assert receipt["http_observation"]["content_encoding"] == coding
        assert receipt["http_observation"]["wire_content_length"] == len(wire)
        assert receipt["http_wire_bytes"] == len(wire) and receipt["http_wire_usage_complete"]
        assert b.wire_response_bytes_used == len(wire)
        value["expected_content_sha256"] = rawref["content_sha256"]
        again = capture_official_source(catalog, request=value, transport=httpx.MockTransport(provider))
        assert again["source_ref"] == rawref and again["download_events"] == 0
        assert again["acquisition_usage"]["response_bytes"] == 0 and len(calls) == 1


def test_encoding_header_refusal_preserves_actual_headers_and_no_canonical_original(monkeypatch):
    import httpx
    from company_wiki.source_catalog.official_source_flow import capture_official_source
    from company_wiki.source_catalog.bounded_http import ProviderBudgetStop
    _mock_local_pair(monkeypatch)
    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            raise AssertionError("unsupported body must not be read")
            yield b"unread"
    with owned_lake() as (root, catalog):
        def provider(req):
            return httpx.Response(200, headers={"content-type": "text/html", "content-encoding": "br"},
                stream=Body())
        with pytest.raises(ProviderBudgetStop) as caught:
            capture_official_source(catalog, request=_capture_request(b""), transport=httpx.MockTransport(provider))
        error = caught.value
        assert error.error_code == "unsupported_content_encoding"
        assert error.http_observation == {"status_code":200, "mime_type":"text/html", "content_encoding":"br",
                                          "wire_content_length":None}
        assert error.capture_receipt["http_observation"] == error.http_observation
        assert error.capture_receipt["http_status"] == 200
        assert error.http_wire_bytes == 0 and not error.acquisition_usage_complete
        assert not list((root/"companies").rglob("*.html"))
        assert error.capture_id  # Failure remains replayable; never adopted as original.


@pytest.mark.parametrize("failure", ["mime", "sha", "storage"])
def test_public_cli_keeps_completed_capture_http_diagnostics_on_import_refusal(monkeypatch, capsys, failure):
    import gzip
    import httpx
    from company_wiki.source_catalog import official_source_cli, official_source_command
    from company_wiki.source_catalog.official_source_flow import capture_official_source
    from company_wiki.source_catalog.canonical_writer import CanonicalSourceWriter, CanonicalImportError
    _mock_local_pair(monkeypatch)
    body = b"<html><body>Acme new product awaits customer qualification.</body></html>"
    wire = gzip.compress(body, mtime=0)
    with owned_lake() as (root, catalog):
        class EncodedBody(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield wire
        def provider(req):
            return httpx.Response(200, headers={"content-type": "text/html", "content-encoding": "gzip",
                "content-length": str(len(wire)), "authorization": "secret-header-never-project"},
                stream=EncodedBody())
        def capture(current, **kwargs):
            return capture_official_source(current, transport=httpx.MockTransport(provider), **kwargs)
        monkeypatch.setattr(official_source_command, "load_catalog_config", lambda *a, **k: catalog.config)
        monkeypatch.setattr(official_source_command, "capture_official_source", capture)
        if failure == "storage":
            def refuse(*args, **kwargs):
                raise CanonicalImportError("fixture_storage_refused")
            monkeypatch.setattr(CanonicalSourceWriter, "import_original_staged", refuse)
        req = _capture_request(body, "application/pdf" if failure == "mime" else "text/html")
        if failure == "sha":
            req["expected_content_sha256"] = "0" * 64
        path = root / "request.json"
        path.write_text(json.dumps(req), encoding="utf-8")
        assert official_source_cli.main(["--config", str(root / "fixture.yaml"), "--project-root", str(root),
                         "--operation", "capture", "--request", str(path)]) == 2
        encoded_error = capsys.readouterr().err
        out = json.loads(encoded_error)
        assert out["error_code"] in {"mime_mismatch", "source_sha_mismatch", "official_source_CanonicalImportError"}
        assert out["http_observation"] == {"status_code": 200, "mime_type": "text/html",
            "content_encoding": "gzip", "wire_content_length": len(wire)}
        assert out["http_wire_bytes"] == len(wire) and out["http_wire_usage_complete"]
        assert out["acquisition_usage_complete"] and out["provider_started"]
        assert out["acquisition_usage"]["response_bytes"] == len(body)
        assert not list((root / "companies").rglob("*.html"))
        assert "secret-header-never-project" not in encoded_error and str(root) not in encoded_error



def test_official_import_cannot_reattribute_same_sha_after_racing_discovery(monkeypatch):
    data = b"<html><h1>Business update</h1><p>Added a distribution center.</p></html>"
    reached, resume = Event(), Event()
    register = CanonicalSourceWriter.import_original_staged

    def stagger(writer, *, request, **options):
        if request.entity == "Rival":
            reached.set()
            if not resume.wait(timeout=8):
                raise AssertionError("fixture did not resume the rival import")
        return register(writer, request=request, **options)

    with owned_lake() as (root, catalog):
        def rival():
            competing_catalog = SourceCatalog(catalog.config)
            try:
                return _import(competing_catalog, data, entity="Rival")
            finally:
                competing_catalog.close()

        monkeypatch.setattr(CanonicalSourceWriter, "import_original_staged", stagger)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(rival)
            try:
                assert reached.wait(timeout=8)
                accepted = _import(catalog, data, entity="Acme")
            finally:
                resume.set()
            with pytest.raises(OfficialSourceError, match="source_identity_conflict") as refused:
                future.result(timeout=8)
        assert any(row["capture_id"] == refused.value.capture_id for row in list_retained_official_captures(catalog))
        ref = SourceRef(**accepted["source_ref"])
        reader = SourceVersionReader(catalog)
        assert reader.describe_version(ref)["display_name"] == "Acme"
        assert reader.open_version(ref, purpose="source_export").data == data
        again = _import(catalog, data, entity="Acme")
        assert again["status"] == "deduplicated" and again["source_ref"] == accepted["source_ref"]
        assert len(list((root / "companies").rglob("*.html"))) == 1


def test_official_facts_failure_rolls_back_registration_and_same_capture_resumes():
    data = b"<html><h1>Acme business update</h1><p>Added a distribution center.</p></html>"
    with owned_lake() as (root, catalog):
        with catalog.store.transaction() as connection:
            connection.execute("""
                CREATE TRIGGER probe_official_facts_failure
                BEFORE INSERT ON source_metadata_assertions
                BEGIN SELECT RAISE(ABORT, 'probe official fact failure'); END
            """)
        with pytest.raises(sqlite3.IntegrityError, match="probe official fact failure") as refused:
            _import(catalog, data)
        assert catalog.reader.fetchone("SELECT COUNT(*) FROM documents")[0] == 0
        assert catalog.reader.fetchone("SELECT COUNT(*) FROM source_metadata_assertions")[0] == 0
        capture_id = refused.value.capture_id
        assert any(row["capture_id"] == capture_id for row in list_retained_official_captures(catalog))
        originals = list((root / "companies").rglob("*.html"))
        assert len(originals) == 1 and originals[0].read_bytes() == data

        with catalog.store.transaction() as connection:
            connection.execute("DROP TRIGGER probe_official_facts_failure")
        result = recover_official_source(catalog, capture_id=capture_id)
        ref = SourceRef(**result["source_ref"])
        reader = SourceVersionReader(catalog)
        assert result["download_events"] == 0
        assert reader.describe_version(ref)["display_name"] == "Acme"
        assert reader.open_version(ref, purpose="source_export").data == data
        assert not list_retained_official_captures(catalog)
        assert list((root / "companies").rglob("*.html")) == originals



def test_official_capture_rechecks_withdrawal_when_its_facts_are_committed(monkeypatch):
    from company_wiki.source_catalog.store import retire_document

    data = b"<html><h1>Acme business update</h1><p>Opened a new laboratory.</p></html>"
    with owned_lake() as (_, catalog):
        first = _import(catalog, data)
        facts_query = "SELECT COUNT(*) FROM source_metadata_assertions"
        count = catalog.reader.fetchone(facts_query)[0]
        find_original = CanonicalSourceWriter._existing_original

        def concurrent_withdrawal(writer, sha):
            path = find_original(writer, sha)
            assert path is not None
            retire_document(
                catalog.store, document_id=first["source_ref"]["document_id"],
                reason="issuer withdrew original", created_by="source-publisher",
            )
            return path

        competing = request(data)
        competing["source"]["title"] = "Acme business update, new capture title"
        monkeypatch.setattr(CanonicalSourceWriter, "_existing_original", concurrent_withdrawal)
        with pytest.raises(OfficialSourceError, match="retirement_not_metadata_only"):
            import_official_source(catalog, original=data, request=competing)
        assert catalog.reader.fetchone(facts_query)[0] == count
        version = catalog.reader.exact_source_version(first["source_ref"]["document_id"])
        assert version["source_status"] == "retired"


def test_explicit_source_correction_can_still_repair_a_wrong_issuer():
    data = b"<html><h1>Business update</h1><p>Acme opened a new laboratory.</p></html>"
    with owned_lake() as (root, catalog):
        captured = _import(catalog, data, entity="Rival")
        ref = SourceRef(**captured["source_ref"])
        files_before = {path: path.read_bytes() for path in (root / "companies").rglob("*") if path.is_file()}
        corrected = catalog.record_source_facts(
            ref=ref, facts={"entity": "Acme"},
            evidence={"entity": {"locator": "html:/p[1]", "value": "Acme"}},
        )
        assert corrected["status"] == "recorded"
        assert SourceVersionReader(catalog).describe_version(ref)["display_name"] == "Acme"
        assert {path: path.read_bytes() for path in files_before} == files_before


@pytest.mark.parametrize("codec,content_type,expected_hint,visible", [
    ("gb18030", "text/html; charset=gbk", "gbk", "海外业务扩大"),
    ("utf-8-sig", "text/html; charset=windows-1252", "cp1252", "海外业务扩大"),
    ("utf-8", "text/html; charset=unknown-charset", None, "海外业务扩大"),
    ("utf-8", "text/html", None, "海外业务扩大"),
])
def test_official_http_only_charset_survives_cold_processed_read_and_reuse(
    monkeypatch, codec, content_type, expected_hint, visible,
):
    import httpx
    from company_wiki.source_catalog.official_source_flow import capture_official_source
    from company_wiki.source_catalog.processed_document import read_processed_document

    _mock_local_pair(monkeypatch)
    body = f"<html><head><title>Acme</title></head><body><p>{visible}</p></body></html>".encode(codec)
    requests = []
    def provider(request):
        requests.append(request.url)
        return httpx.Response(200, headers={
            "Content-Type": content_type, "X-Unrelated-Header": "unrelated-value",
        }, content=body)

    with owned_lake() as (root, writer):
        capture_request = _capture_request(body)
        out = capture_official_source(writer, request=capture_request, transport=httpx.MockTransport(provider))
        ref = SourceRef.from_dict(out["source_ref"])
        assert ref.mime_type == "text/html" and ref.content_sha256 == hashlib.sha256(body).hexdigest()
        assert ref.byte_size == len(body) and out["download_events"] == 1 and len(requests) == 1
        writer.close()

        reader_catalog = SourceCatalog(writer.config)
        try:
            reader = SourceVersionReader(reader_catalog)
            def projection():
                return read_processed_document(reader, {
                    "schema_version": "company-wiki-processed-document/1",
                    "source_ref": ref.to_dict(),
                })
            result = projection()
            assert any(item["content"] == visible for item in result["units"])
            hint = reader.describe_processing_version(ref).html_transport_charset
            assert hint == expected_hint
            assert reader.open_version(ref, purpose="source_export").data == body
            assert all("unrelated-value" not in p.read_text(encoding="utf8")
                       for p in (root / "companies").rglob("*.source.json"))

            capture_request["expected_content_sha256"] = ref.content_sha256
            def must_not_fetch(_request):
                raise AssertionError("known original must not download again")
            again = capture_official_source(reader_catalog, request=capture_request,
                                           transport=httpx.MockTransport(must_not_fetch))
            assert again["source_ref"] == ref.to_dict() and again["download_events"] == 0
            assert again["acquisition_usage"]["response_bytes"] == 0
            assert projection() == result

        finally:
            reader_catalog.close()


def test_official_http_charset_survives_retained_capture_recovery(monkeypatch):
    import httpx
    from company_wiki.source_catalog.official_source_flow import capture_official_source
    from company_wiki.source_catalog.processed_document import read_processed_document

    _mock_local_pair(monkeypatch)
    visible = "\u6d77\u5916\u5ba2\u6237\u5f00\u59cb\u8bd5\u7528\u65b0\u4ea7\u54c1"
    body = f"<html><body><p>{visible}</p></body></html>".encode("gb18030")
    def provider(_request):
        return httpx.Response(200, headers={"Content-Type": "text/html; charset=gb18030"}, content=body)
    def fail_import(*args, **kwargs):
        raise OSError("simulated temporary storage failure")

    with owned_lake() as (_, writer):
        with monkeypatch.context() as interrupted:
            interrupted.setattr(CanonicalSourceWriter, "import_original_staged", fail_import)
            with pytest.raises(OSError, match="simulated temporary storage failure") as first:
                capture_official_source(writer, request=_capture_request(body), transport=httpx.MockTransport(provider))
            capture_id = first.value.capture_id
        writer.close()
        new_catalog = SourceCatalog(writer.config)
        try:
            restored = recover_official_source(new_catalog, capture_id=capture_id)
            assert restored["download_events"] == restored["acquisition_usage"]["response_bytes"] == 0
            ref = SourceRef.from_dict(restored["source_ref"])
            reader = SourceVersionReader(new_catalog)
            assert reader.describe_processing_version(ref).html_transport_charset == "gb18030"
            result = read_processed_document(reader, {
                "schema_version": "company-wiki-processed-document/1",
                "source_ref": ref.to_dict(),
            })
            assert any(item["content"] == visible for item in result["units"])
            assert reader.open_version(ref, purpose="source_export").data == body
        finally:
            new_catalog.close()



@pytest.mark.parametrize("kind", ["investor_call_transcript", "investor_relations"])
def test_local_incremental_html_read_binds_codec_to_source_and_cached_product(monkeypatch, kind):
    import httpx
    from company_wiki.source_catalog.incremental_read import IncrementalReadRequest, IncrementalReadService
    from company_wiki.source_catalog.official_source_flow import capture_official_source

    _mock_local_pair(monkeypatch)
    # UTF-8 and CP1252 both decode these exact bytes without an error, but differ
    # on the customer's name. Keep the language and all other inputs fixed.
    statement = "We expanded new product shipments to the Café Group."
    body = f"<html><body><p>Full Conference Call Transcript</p><p>CEO: {statement}</p></body></html>".encode()
    calls = []
    def provider(request):
        calls.append(request.url)
        return httpx.Response(200, headers={"Content-Type": "text/html; charset=windows-1252"}, content=body)

    with owned_lake() as (_, catalog):
        capture = _capture_request(body)
        capture["source"].update(document_kind=kind, language="en", title="Acme earnings call")
        receipt = capture_official_source(catalog, request=capture, transport=httpx.MockTransport(provider))
        ref = SourceRef.from_dict(receipt["source_ref"])
        reader = SourceVersionReader(catalog)
        service = IncrementalReadService(catalog=catalog)
        request = IncrementalReadRequest.from_dict({
            "schema_version": "cwp-incremental-read-request/1", "run_id": "local-charset",
            "reading_level": "local", "sources": [ref.to_dict()], "limits": None,
        })

        def product():
            response = service.read(request)
            item, = response.items
            assert item.state == "read" and response.usage["model_requests"] == 0
            return item, service.read_result_payload(item.result_ref)

        first, first_payload = product()
        assert first_payload["source_metadata"]["html_transport_charset"] == "cp1252"
        assert any("CafÃ©" in span["raw_text"] for span in first_payload["evidence_spans"])
        assert product()[0].reused

        # Replace only the fixture's persisted transport observation, including a
        # deliberately mismatched SHA first. The immutable source remains exact.
        def change_acquisition(**changes):
            with catalog.store.transaction() as connection:
                sql = "SELECT metadata_json FROM documents WHERE document_id=?"
                meta = json.loads(connection.execute(sql, (ref.document_id,)).fetchone()[0])
                meta["acquisition"].update(changes)
                connection.execute("UPDATE documents SET metadata_json=? WHERE document_id=?",
                                   (json.dumps(meta), ref.document_id))

        change_acquisition(content_sha256="0" * 64)
        assert reader.describe_processing_version(ref).html_transport_charset is None
        change_acquisition(content_sha256=ref.content_sha256, provenance_extensions={"html_transport_charset": "utf-8"})
        assert reader.describe_processing_version(ref).html_transport_charset == "utf-8"
        assert service.existing_product(request.sources[0], "local").result_ref is None
        second, second_payload = product()
        assert second.result_ref != first.result_ref and not second.reused
        assert any(statement in span["raw_text"] for span in second_payload["evidence_spans"])
        assert second_payload["source_metadata"]["html_transport_charset"] == "utf-8"
        assert service.read_result_payload(first.result_ref) == first_payload
        assert product()[0].result_ref == second.result_ref
        assert len(calls) == 1 and reader.open_version(ref).data == body


def test_local_import_capture_metadata_does_not_become_an_http_charset():
    text = "\u65b0\u54c1\u5df2\u91cf\u4ea7"
    body = f"<html><body><p>{text}</p></body></html>".encode("utf8")
    inferred = request(body)
    inferred["capture_receipt"]["html_transport_charset"] = "gbk"
    with owned_lake() as (_, catalog):
        original = import_official_source(catalog, original=body, request=inferred)
        ref = SourceRef.from_dict(original["source_ref"])
        assert SourceVersionReader(catalog).describe_processing_version(ref).html_transport_charset is None
