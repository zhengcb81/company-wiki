"""D1: the primary chain and its exact wire protocol, driven by real CLI processes.

Scan and immutable registration (SHA-256 + manifest) -> normalized parsing with
located units -> the read-only query surfaces (``source-export-v2``,
``source-query``, ``source-read``, ``canonical-browser``).  Every step is a real
child process against an isolated ``tmp_path`` catalog, and the raw originals are
compared byte-for-byte before and after the whole chain.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from support.p5_e2e_harness import (
    CANONICAL_BROWSER,
    PROCESSED_DOCUMENT,
    SOURCE_CATALOG,
    SOURCE_EXPORT_V2,
    SOURCE_QUERY,
    SOURCE_READ,
    company_root,
    decode,
    json_stdout,
    p5_environment,
    run_module,
    seed_company_documents,
    sha256_bytes,
    snapshot_tree,
    source_refs_from_index,
    write_catalog_config,
)

pytestmark = [pytest.mark.e2e]

ANNUAL = (
    "# ACME 2025 annual report\n\n"
    "Revenue for fiscal 2025 was 123 million CNY, up 12 percent year on year.\n\n"
    "Gross margin improved to 41 percent on a richer product mix.\n"
)
NOTICE = (
    "# ACME board notice\n\n"
    "The board scheduled the 2026 annual general meeting for 20 March 2026.\n"
)

SCAN_KEYS = frozenset(
    {
        "dry_run",
        "error_details",
        "errors",
        "files_excluded",
        "files_hashed",
        "files_reused",
        "files_seen",
        "known_quarantined",
        "locations_active",
        "locations_missing",
        "new_errors",
        "policy_excluded",
        "run_id",
        "strategy",
    }
)
STATUS_KEYS = frozenset(
    {
        "active_locations",
        "documents",
        "evidence_spans",
        "llm_summary_artifacts",
        "missing_locations",
        "normalized_artifacts",
        "sources",
        "summary_artifacts",
    }
)
EXPORT_KEYS = frozenset(
    {
        "bundle_sha256",
        "counts",
        "evidence_span_schema_version",
        "evidence_spans",
        "export_id",
        "manifests",
        "schema_version",
        "source_manifest_schema_version",
    }
)
PROCESSED_KEYS = frozenset(
    {"continuation", "manifest", "parser", "quality", "schema_version", "source_ref", "status", "units"}
)
SOURCE_REF_KEYS = frozenset(
    {"schema_version", "document_id", "source_id", "content_sha256", "byte_size", "mime_type"}
)


def _project(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    project = tmp_path / "project"
    project.mkdir()
    write_catalog_config(project, company_root(project))
    seed_company_documents(project, "ACME", {"annual-report-2025.md": ANNUAL, "board-notice.md": NOTICE})
    environment = p5_environment(tmp_path / "env")
    return project, environment


def test_primary_chain_round_trip_preserves_every_original(tmp_path: Path) -> None:
    project, environment = _project(tmp_path)
    config = project / "config" / "source_catalog.yaml"
    originals = snapshot_tree(project / "companies")

    scan = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert scan.returncode == 0, decode(scan.stderr)
    report = json_stdout(scan)
    assert set(report) == SCAN_KEYS, sorted(set(report) ^ SCAN_KEYS)
    assert report["errors"] == 0, report["error_details"]
    assert report["files_seen"] == 2
    assert report["files_hashed"] == 2
    assert report["locations_active"] == 2
    assert report["dry_run"] is False
    assert report["strategy"] == {"company_raw": "legacy"}

    status = run_module(SOURCE_CATALOG, ["--config", str(config), "status"], cwd=project, environment=environment)
    assert status.returncode == 0, decode(status.stderr)
    counts = json_stdout(status)
    assert set(counts) == STATUS_KEYS, sorted(set(counts) ^ STATUS_KEYS)
    assert counts["sources"] == 2
    assert counts["documents"] == 2
    assert counts["active_locations"] == 2
    assert counts["missing_locations"] == 0
    assert counts["evidence_spans"] == 0

    catalog = project / ".source_catalog"
    assert (catalog / "catalog.sqlite3").is_file()
    # Registration must not rewrite the raw tree in any way.
    assert snapshot_tree(project / "companies") == originals

    refs = source_refs_from_index(config, cwd=project, environment=environment, entity="ticker:ACME")
    assert len(refs) == 2, refs
    for ref in refs:
        assert set(ref) == SOURCE_REF_KEYS, sorted(set(ref) ^ SOURCE_REF_KEYS)
        assert ref["schema_version"] == "2.0"
        assert ref["source_id"] == "urn:company-wiki:source:sha256:" + ref["content_sha256"]
        assert ref["document_id"] == "urn:company-wiki:document:sha256:" + ref["content_sha256"]
        assert ref["mime_type"] == "text/markdown"

    registered = {ref["content_sha256"] for ref in refs}
    raw = {
        sha256_bytes((project / "companies" / relative).read_bytes())
        for relative in ("ACME/annual-report-2025.md", "ACME/board-notice.md")
    }
    assert registered == raw

    for ref in refs:
        parsed = run_module(
            PROCESSED_DOCUMENT,
            ["--config", str(config)],
            cwd=project,
            environment=environment,
            stdin=json.dumps(
                {"schema_version": "company-wiki-processed-document/1", "source_ref": ref}
            ).encode("utf-8"),
        )
        assert parsed.returncode == 0, decode(parsed.stderr)
        envelope = json_stdout(parsed)
        assert set(envelope) == PROCESSED_KEYS, sorted(set(envelope) ^ PROCESSED_KEYS)
        assert envelope["schema_version"] == "company-wiki-processed-document/1"
        assert envelope["status"] == "complete"
        assert envelope["source_ref"] == ref
        assert envelope["parser"]["name"] and envelope["parser"]["version"]
        units = envelope["units"]
        assert units, "normalized parsing must yield located units"
        for unit in units:
            assert unit["unit_id"].startswith("urn:company-wiki:")
            assert unit["locator"].startswith("loc:v1/"), unit["locator"]
            assert isinstance(unit["content"], str) and unit["content"].strip()
        assert isinstance(envelope["quality"]["quality_flags"], list)

    export = run_module(
        SOURCE_EXPORT_V2,
        ["--config", str(config)],
        cwd=project,
        environment=environment,
        stdin=json.dumps({"schema_version": "2.0", "source_refs": refs, "evidence_spans": []}).encode("utf-8"),
    )
    assert export.returncode == 0, decode(export.stderr)
    bundle = json_stdout(export)
    assert set(bundle) == EXPORT_KEYS, sorted(set(bundle) ^ EXPORT_KEYS)
    assert bundle["schema_version"] == "2.0.0"
    assert bundle["source_manifest_schema_version"] == "2.0.0"
    assert bundle["evidence_span_schema_version"] == "1.0.0"
    assert bundle["counts"] == {"source_manifests": 2, "evidence_spans": 0}
    assert bundle["export_id"] == "urn:company-wiki:source-export:sha256:" + bundle["bundle_sha256"]
    assert {item["content_sha256"] for item in bundle["manifests"]} == registered
    assert bundle["evidence_spans"] == []

    for ref in refs:
        read = run_module(
            SOURCE_READ,
            [
                "--config",
                str(config),
                "--document-id",
                ref["document_id"],
                "--source-id",
                ref["source_id"],
                "--content-sha256",
                ref["content_sha256"],
            ],
            cwd=project,
            environment=environment,
        )
        assert read.returncode == 0, decode(read.stderr)
        receipts = [line for line in decode(read.stderr).splitlines() if line.strip()]
        assert len(receipts) == 1, decode(read.stderr)
        receipt = json.loads(receipts[0])
        assert receipt["schema_version"] == "2.1"
        assert receipt["status"] == "ok"
        assert receipt["content_sha256"] == ref["content_sha256"]
        assert receipt["byte_size"] == ref["byte_size"] == len(read.stdout)
        assert sha256_bytes(read.stdout) == ref["content_sha256"]
        assert receipt["document_id"] == ref["document_id"]
        assert receipt["source_id"] == ref["source_id"]

    assert snapshot_tree(project / "companies") == originals


def test_source_query_is_read_only_and_names_absence(tmp_path: Path) -> None:
    project, environment = _project(tmp_path)
    config = project / "config" / "source_catalog.yaml"
    originals = snapshot_tree(project / "companies")

    scan = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert scan.returncode == 0, decode(scan.stderr)

    request = {
        "schema_version": "1.0",
        "entity": "ticker:ABSENT",
        "document_kind": "annual_report",
        "as_of_date": "2026-12-31",
    }
    absent = run_module(
        SOURCE_QUERY,
        ["--config", str(config)],
        cwd=project,
        environment=environment,
        stdin=json.dumps(request).encode("utf-8"),
    )
    assert absent.returncode == 0, decode(absent.stderr)
    payload = json_stdout(absent)
    assert payload["schema_version"] == "2.0"
    assert payload["status"] == "not_found"
    assert payload["matches"] == []
    assert payload["candidates"] == []
    assert payload["request_id"].startswith("urn:company-wiki:")
    assert len(payload["source_read_policy_sha256"]) == 64

    present = dict(request, entity="ticker:ACME")
    found = run_module(
        SOURCE_QUERY,
        ["--config", str(config)],
        cwd=project,
        environment=environment,
        stdin=json.dumps(present).encode("utf-8"),
    )
    assert found.returncode == 0, decode(found.stderr)
    answered = json_stdout(found)
    assert answered["status"] in {"found", "not_found", "unknown_publication"}, answered["status"]
    assert isinstance(answered["matches"], list)
    for match in answered["matches"]:
        assert set(match) == SOURCE_REF_KEYS, sorted(set(match) ^ SOURCE_REF_KEYS)
    if answered["status"] == "found":
        assert {item["content_sha256"] for item in answered["matches"]} <= {
            sha256_bytes(path.read_bytes()) for path in (project / "companies").rglob("*.md")
        }

    assert snapshot_tree(project / "companies") == originals


def test_canonical_browser_stays_in_band_on_an_empty_projection(tmp_path: Path) -> None:
    project, environment = _project(tmp_path)
    config = project / "config" / "source_catalog.yaml"
    originals = snapshot_tree(project / "companies")

    scan = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert scan.returncode == 0, decode(scan.stderr)

    entity = "ENT_" + str(uuid.uuid4())
    request = {
        "schema_version": "company-wiki-canonical-document-browse-request/1",
        "canonical_entity_id": entity,
        "as_of": "2026-12-31T00:00:00Z",
    }
    done = run_module(
        CANONICAL_BROWSER,
        ["--config", str(config)],
        cwd=project,
        environment=environment,
        stdin=json.dumps(request).encode("utf-8"),
    )
    assert done.returncode == 0, decode(done.stderr)
    response = json_stdout(done)
    assert response["schema_version"] == "company-wiki-canonical-document-browse/1"
    assert response["state"] in {"available", "empty", "partial", "stale", "unsupported"}
    assert isinstance(response["reason_codes"], list)
    assert isinstance(response["items"], list)
    assert "page" in response and "catalog_revision" in response
    # Read-only surface: the originals and the catalog are untouched.
    assert snapshot_tree(project / "companies") == originals
    assert (project / ".source_catalog" / "catalog.sqlite3").is_file()
