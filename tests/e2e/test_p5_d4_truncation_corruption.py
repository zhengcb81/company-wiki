"""D4: truncated, corrupt and malformed inputs are refused without collateral damage.

The upstream axis drives the product's own bounded HTTP transport in a real
child process against a real ``127.0.0.1:0`` ``ThreadingHTTPServer`` double: a
200 response whose body is shorter than its ``Content-Length``, an oversize
body, and a content coding that does not match the bytes.  The local axis
corrupts only *optional derived* state and a catalog database copy, proving R7:
a broken optional artifact never blocks independent verification of an immutable
original.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import uuid
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

from support.p5_e2e_harness import (
    ANNOUNCEMENT_COLLECT,
    CANONICAL_BROWSER,
    PROCESSED_DOCUMENT,
    SOURCE_CATALOG,
    SOURCE_READ,
    company_root,
    decode,
    json_stdout,
    loopback_server,
    p5_environment,
    respond_bytes,
    respond_truncated,
    run_module,
    seed_company_documents,
    sha256_bytes,
    snapshot_tree,
    source_refs_from_index,
    write_catalog_config,
)

pytestmark = [pytest.mark.e2e]

PROBE = Path(__file__).resolve().parent / "fixtures" / "p5_bounded_http_probe.py"
BODY = b"x" * 4096


def _probe(url: str, limit: int, cwd: Path, environment: dict[str, str]) -> dict[str, object]:
    done = subprocess.run(
        [sys.executable, "-B", str(PROBE), url, str(limit)],
        cwd=str(cwd),
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=180,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert done.returncode == 0, decode(done.stderr)
    return json.loads(decode(done.stdout).strip())


def test_a_complete_response_succeeds_through_the_bounded_transport(tmp_path: Path) -> None:
    def responder(handler: BaseHTTPRequestHandler) -> None:
        respond_bytes(handler, BODY, content_type="application/octet-stream")

    environment = p5_environment(tmp_path / "env")
    with loopback_server(responder) as server:
        result = _probe(server.url + "/payload", 1 << 20, tmp_path, environment)

    assert result["ok"] is True, result
    assert result["status"] == 200
    assert result["bytes"] == len(BODY)
    assert server.requests == ["/payload"]


def test_a_body_shorter_than_content_length_is_refused(tmp_path: Path) -> None:
    def responder(handler: BaseHTTPRequestHandler) -> None:
        respond_truncated(
            handler, BODY[:64], content_type="application/octet-stream", promised_extra=4096
        )

    environment = p5_environment(tmp_path / "env")
    with loopback_server(responder) as server:
        result = _probe(server.url + "/truncated", 1 << 20, tmp_path, environment)

    assert result["ok"] is False, result
    assert result["error_type"] in {"RemoteProtocolError", "ReadError", "ReadTimeout"}, result
    assert server.requests == ["/truncated"]


def test_an_http_200_mid_header_drop_is_refused(tmp_path: Path) -> None:
    def responder(handler: BaseHTTPRequestHandler) -> None:
        handler.connection.sendall(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\nX-Truncated"
        )
        handler.close_connection = True

    environment = p5_environment(tmp_path / "env")
    with loopback_server(responder) as server:
        result = _probe(server.url + "/mid-header", 1 << 20, tmp_path, environment)

    assert result["ok"] is False, result
    assert result["error_type"] in {"RemoteProtocolError", "ReadError", "ReadTimeout"}, result
    assert server.requests == ["/mid-header"]


def test_a_body_over_the_byte_budget_is_stopped(tmp_path: Path) -> None:
    def responder(handler: BaseHTTPRequestHandler) -> None:
        respond_bytes(handler, BODY, content_type="application/octet-stream")

    environment = p5_environment(tmp_path / "env")
    with loopback_server(responder) as server:
        result = _probe(server.url + "/oversize", 512, tmp_path, environment)

    assert result["ok"] is False, result
    assert result["error_type"] in {"ProviderBudgetStop", "AcquisitionBudgetExceeded"}, result
    assert server.requests == ["/oversize"]


def test_a_content_coding_that_does_not_match_the_bytes_is_refused(tmp_path: Path) -> None:
    def responder(handler: BaseHTTPRequestHandler) -> None:
        handler.send_response(200)
        handler.send_header("Content-Type", "application/octet-stream")
        handler.send_header("Content-Encoding", "gzip")
        handler.send_header("Content-Length", str(len(BODY)))
        handler.end_headers()
        handler.wfile.write(BODY)
        handler.wfile.flush()

    environment = p5_environment(tmp_path / "env")
    with loopback_server(responder) as server:
        result = _probe(server.url + "/bad-encoding", 1 << 20, tmp_path, environment)

    assert result["ok"] is False, result
    assert result["error_type"] is not None
    assert server.requests == ["/bad-encoding"]


def test_the_announcement_wire_contract_requires_https_on_the_default_port(tmp_path: Path) -> None:
    root = tmp_path / "announcements"
    (root / "companies" / "ACME").mkdir(parents=True)
    environment = p5_environment(tmp_path / "env")
    argv = [
        "--root", str(root), "--company", "ACME", "--entity-id", "ticker:ACME",
        "--title", "T", "--published-date", "2026-01-02",
    ]

    insecure = run_module(
        ANNOUNCEMENT_COLLECT, [*argv, "--url", "http://127.0.0.1/notice.pdf"],
        cwd=tmp_path, environment=environment,
    )
    assert insecure.returncode == 2, decode(insecure.stderr)
    assert "must use HTTPS" in decode(insecure.stderr)
    assert insecure.stdout.strip() == b""

    odd_port = run_module(
        ANNOUNCEMENT_COLLECT, [*argv, "--url", "https://127.0.0.1:8443/notice.pdf"],
        cwd=tmp_path, environment=environment,
    )
    assert odd_port.returncode == 2, decode(odd_port.stderr)
    assert "default HTTPS port" in decode(odd_port.stderr)
    assert snapshot_tree(root) == {}

    # The collector refuses any host outside the official exchange allowlist
    # before a byte is transferred, so truncation cannot be driven through it;
    # the truncated-body axis is covered above through the bounded transport.
    foreign = run_module(
        ANNOUNCEMENT_COLLECT, [*argv, "--url", "https://127.0.0.1/notice.pdf"],
        cwd=tmp_path, environment=environment,
    )
    assert foreign.returncode == 2, decode(foreign.stderr)
    assert "not an official SSE/SZSE domain" in decode(foreign.stderr)
    assert snapshot_tree(root) == {}


def test_an_oversize_request_is_blocked_before_parsing(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    write_catalog_config(project, company_root(project))
    config = project / "config" / "source_catalog.yaml"
    environment = p5_environment(tmp_path / "env")
    assert run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment).returncode == 0

    payload = json.dumps(
        {
            "schema_version": "company-wiki-canonical-document-browse-request/1",
            "canonical_entity_id": "ENT_" + str(uuid.uuid4()),
            "as_of": "2026-12-31T00:00:00Z",
            "padding": "x" * 70_000,
        }
    ).encode("utf-8")
    done = run_module(
        CANONICAL_BROWSER, ["--config", str(config)], cwd=project, environment=environment, stdin=payload
    )
    assert done.returncode == 2, decode(done.stderr)
    assert done.stdout.strip() == b""
    refusal = json.loads(decode(done.stderr).strip().splitlines()[-1])
    assert refusal["state"] == "blocked"
    assert refusal["reason"] == "invalid_request"


def test_a_request_that_is_not_utf8_is_blocked(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    write_catalog_config(project, company_root(project))
    config = project / "config" / "source_catalog.yaml"
    environment = p5_environment(tmp_path / "env")
    assert run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment).returncode == 0

    done = run_module(
        CANONICAL_BROWSER,
        ["--config", str(config)],
        cwd=project,
        environment=environment,
        stdin=b'{"schema_version": "\xff\xfe invalid utf-8"}',
    )
    assert done.returncode == 2, decode(done.stderr)
    refusal = json.loads(decode(done.stderr).strip().splitlines()[-1])
    assert refusal == {
        "schema_version": "company-wiki-canonical-document-browse/1",
        "state": "blocked",
        "reason": "invalid_request",
    }


def test_a_truncated_json_request_is_blocked(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    write_catalog_config(project, company_root(project))
    config = project / "config" / "source_catalog.yaml"
    environment = p5_environment(tmp_path / "env")
    assert run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment).returncode == 0

    done = run_module(
        CANONICAL_BROWSER,
        ["--config", str(config)],
        cwd=project,
        environment=environment,
        stdin=b'{"schema_version": "company-wiki-canonical-document-browse-request/1", "canon',
    )
    assert done.returncode == 2, decode(done.stderr)
    refusal = json.loads(decode(done.stderr).strip().splitlines()[-1])
    assert refusal["state"] == "blocked"


def test_corrupt_optional_derived_state_never_blocks_the_original(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    write_catalog_config(project, company_root(project))
    originals_relative = seed_company_documents(
        project, "ACME", {"annual-report-2025.md": "# ACME 2025\n\nRevenue was 123 million CNY.\n"}
    )
    config = project / "config" / "source_catalog.yaml"
    environment = p5_environment(tmp_path / "env")

    scan = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert scan.returncode == 0, decode(scan.stderr)
    originals = snapshot_tree(project / "companies")
    raw_path = next(iter(originals_relative.values()))
    raw_sha = sha256_bytes(raw_path.read_bytes())

    # Corrupt a real optional derived artifact that ``derived-audit`` actually reads
    # and parses (``reconciliation.py`` scans ``.source_catalog/derived/**/normalized.md``).
    derived_artifact = project / ".source_catalog" / "derived" / raw_sha[:2] / raw_sha / "normalized.md"
    derived_artifact.parent.mkdir(parents=True, exist_ok=True)
    derived_artifact.write_text("---\n[unclosed: yaml\n---\ncorrupted derived body\n", encoding="utf-8", newline="\n")

    audit = run_module(
        SOURCE_CATALOG, ["--config", str(config), "derived-audit"], cwd=project, environment=environment
    )
    assert audit.returncode == 0, decode(audit.stderr)
    audit_report = json_stdout(audit)
    assert audit_report["total"] == 1, audit_report
    assert audit_report["missing_frontmatter"] == 1, audit_report
    assert audit_report["rows"][0]["verdict"] == "missing_frontmatter", audit_report
    assert audit_report["rows"][0]["reason"] == "cannot_parse_yaml", audit_report

    # Independent verification and reading of the immutable original remain unblocked (R7).
    rescanned = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert rescanned.returncode == 0, decode(rescanned.stderr)
    assert json_stdout(rescanned)["errors"] == 0

    refs = source_refs_from_index(config, cwd=project, environment=environment, entity="ticker:ACME")
    assert [ref["content_sha256"] for ref in refs] == [raw_sha]
    read = run_module(
        SOURCE_READ,
        [
            "--config", str(config), "--document-id", refs[0]["document_id"],
            "--source-id", refs[0]["source_id"], "--content-sha256", refs[0]["content_sha256"],
        ],
        cwd=project,
        environment=environment,
    )
    assert read.returncode == 0, decode(read.stderr)
    assert sha256_bytes(read.stdout) == raw_sha
    assert snapshot_tree(project / "companies") == originals


def test_a_truncated_pdf_is_handled_safely_by_normalization(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    write_catalog_config(project, company_root(project))
    pdf_dir = project / "companies" / "ACME"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    truncated_pdf = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
    (pdf_dir / "truncated-filing.pdf").write_bytes(truncated_pdf)
    raw_sha = sha256_bytes(truncated_pdf)
    originals = snapshot_tree(project / "companies")
    config = project / "config" / "source_catalog.yaml"
    environment = p5_environment(tmp_path / "env")

    scan = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert scan.returncode == 0, decode(scan.stderr)
    refs = source_refs_from_index(config, cwd=project, environment=environment, entity="ticker:ACME")
    assert len(refs) == 1
    ref = refs[0]
    assert ref["mime_type"] == "application/pdf"
    assert ref["content_sha256"] == raw_sha

    parsed = run_module(
        PROCESSED_DOCUMENT,
        ["--config", str(config)],
        cwd=project,
        environment=environment,
        stdin=json.dumps(
            {"schema_version": "company-wiki-processed-document/1", "source_ref": ref}
        ).encode("utf-8"),
    )
    assert "Traceback" not in decode(parsed.stderr)
    if parsed.returncode == 0:
        envelope = json_stdout(parsed)
        assert envelope["schema_version"] == "company-wiki-processed-document/1"
        assert envelope["units"] == []
        assert envelope["quality"]["quality_flags"] or envelope["status"] != "complete", envelope
    else:
        assert parsed.returncode == 2, decode(parsed.stderr)
        refusal = json.loads(decode(parsed.stderr).strip().splitlines()[-1])
        assert refusal["schema_version"] == "company-wiki-processed-document/1"
        assert refusal["status"] in {"unavailable", "blocked", "unreadable", "parse_failed"}, refusal

    # The truncated raw original itself remains untouched and byte-verifiable.
    read = run_module(
        SOURCE_READ,
        [
            "--config", str(config), "--document-id", ref["document_id"],
            "--source-id", ref["source_id"], "--content-sha256", ref["content_sha256"],
        ],
        cwd=project,
        environment=environment,
    )
    assert read.returncode == 0, decode(read.stderr)
    assert read.stdout == truncated_pdf
    assert snapshot_tree(project / "companies") == originals


def test_a_truncated_catalog_database_is_reported_as_unavailable(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    write_catalog_config(project, company_root(project))
    seed_company_documents(
        project, "ACME", {"annual-report-2025.md": "# ACME 2025\n\nRevenue was 123 million CNY.\n"}
    )
    config = project / "config" / "source_catalog.yaml"
    environment = p5_environment(tmp_path / "env")
    assert run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment).returncode == 0
    refs = source_refs_from_index(config, cwd=project, environment=environment, entity="ticker:ACME")

    broken = tmp_path / "broken"
    shutil.copytree(project, broken)
    (broken / ".source_catalog" / "catalog.sqlite3").write_bytes(b"SQLite format 3\x00truncated")
    for sidecar in (broken / ".source_catalog").glob("catalog.sqlite3-*"):
        sidecar.unlink()
    broken_config = broken / "config" / "source_catalog.yaml"
    originals = snapshot_tree(broken / "companies")

    read = run_module(
        SOURCE_READ,
        [
            "--config", str(broken_config), "--document-id", refs[0]["document_id"],
            "--source-id", refs[0]["source_id"], "--content-sha256", refs[0]["content_sha256"],
        ],
        cwd=broken,
        environment=environment,
    )
    assert read.returncode == 2, decode(read.stderr)
    assert "Traceback" not in decode(read.stderr)
    receipt = json.loads(decode(read.stderr).strip().splitlines()[-1])
    assert receipt["status"] == "unavailable"
    assert snapshot_tree(broken / "companies") == originals
