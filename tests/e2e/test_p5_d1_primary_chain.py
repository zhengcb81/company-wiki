"""D1: the primary chain and its exact wire protocol, driven by real CLI processes.

Scan and immutable registration (SHA-256 + manifest) -> normalized parsing with
located units -> the read-only query surfaces (``source-export-v2``,
``source-query``, ``source-read``, ``canonical-browser``).  Every step is a real
child process against an isolated ``tmp_path`` catalog, and the raw originals are
compared byte-for-byte before and after the whole chain.
"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

import pytest

from company_wiki.source_contract import EvidenceCoordinates, EvidenceSpan, ParseStatus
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
SW_PROOF_CLI = Path(__file__).resolve().parent / "fixtures" / "p5_sw_proof_cli.py"
ENT_ACME = "ENT_3f2a9c81-1111-4c01-9a01-00000000ac01"
LST_ACME = "LST_3f2a9c81-1111-4c01-9a01-000000000001"
ACME_CIK = "87654321"
ACME_TEN_K_HTML = (
    "<html><head><title>ACME Corp Form 10-K 2025</title></head><body>"
    '<script type="application/json" id="primary-dei">'
    '{"EntityCentralIndexKey": "000087654321",'
    '"DocumentFiscalYearFocus": "2025",'
    '"DocumentFiscalPeriodFocus": "FY",'
    '"DocumentType": "10-K",'
    '"DocumentPeriodEndDate": "2025-12-31"}'
    "</script><p>ACME CORP fiscal 2025 annual report.</p></body></html>"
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


def _project(tmp_path: Path, *, with_sidecar: bool = False) -> tuple[Path, dict[str, str]]:
    project = tmp_path / "project"
    project.mkdir()
    write_catalog_config(project, company_root(project))
    written = seed_company_documents(
        project, "ACME", {"annual-report-2025.txt": ANNUAL, "board-notice.md": NOTICE}
    )
    if with_sidecar:
        annual_path = written["ACME/annual-report-2025.txt"]
        annual_sidecar = {
            "schema_version": "1.0",
            "canonical_entity_id": "ticker:ACME",
            "display_name": "ACME",
            "market": "US",
            "security_id": "ACME",
            "document_kind": "annual_report",
            "source_title": "ACME 2025 annual report",
            "fiscal_year": 2025,
            "period_end": "2025-12-31",
            "filing_date": "2026-02-20",
            "form_type": "10-K",
            "provider": "sec",
            "provider_document_id": "acme-2025-10k",
            "source_url": "https://www.sec.gov/Archives/edgar/data/87654321/acme-2025.htm",
            "content_sha256": sha256_bytes(annual_path.read_bytes()),
            "retrieved_at": "2026-02-21T00:00:00Z",
            "collector_name": "sec_edgar",
            "collector_version": "1.0",
        }
        (annual_path.parent / f"{annual_path.name}.source.json").write_text(
            json.dumps(annual_sidecar, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
        )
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
        assert ref["mime_type"] in {"text/plain", "text/markdown"}

    registered = {ref["content_sha256"] for ref in refs}
    raw = {
        sha256_bytes((project / "companies" / relative).read_bytes())
        for relative in ("ACME/annual-report-2025.txt", "ACME/board-notice.md")
    }
    assert registered == raw

    evidence_spans: list[dict[str, object]] = []
    annual_sha = sha256_bytes(ANNUAL.encode("utf-8"))
    quote = "Revenue for fiscal 2025 was 123 million CNY, up 12 percent year on year."
    quote_start = ANNUAL.index(quote)
    quote_end = quote_start + len(quote)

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
        if ref["content_sha256"] == annual_sha:
            span = EvidenceSpan.create(
                source_id=ref["source_id"],
                coordinates=EvidenceCoordinates(char_start=quote_start, char_end=quote_end),
                raw_text=quote,
                structured_value=None,
                parser_name=envelope["parser"]["name"],
                parser_version=envelope["parser"]["version"],
                parse_status=ParseStatus.PARSED,
                quality_flags=(),
            )
            evidence_spans.append(span.to_dict())

    assert len(evidence_spans) == 1
    export = run_module(
        SOURCE_EXPORT_V2,
        ["--config", str(config)],
        cwd=project,
        environment=environment,
        stdin=json.dumps(
            {"schema_version": "2.0", "source_refs": refs, "evidence_spans": evidence_spans}
        ).encode("utf-8"),
    )
    assert export.returncode == 0, decode(export.stderr)
    bundle = json_stdout(export)
    assert set(bundle) == EXPORT_KEYS, sorted(set(bundle) ^ EXPORT_KEYS)
    assert bundle["schema_version"] == "2.0.0"
    assert bundle["source_manifest_schema_version"] == "2.0.0"
    assert bundle["evidence_span_schema_version"] == "1.0.0"
    assert bundle["counts"]["source_manifests"] == 2
    assert bundle["counts"]["evidence_spans"] > 0
    assert bundle["counts"]["evidence_spans"] == len(evidence_spans)
    assert bundle["export_id"] == "urn:company-wiki:source-export:sha256:" + bundle["bundle_sha256"]
    assert {item["content_sha256"] for item in bundle["manifests"]} == registered
    assert len(bundle["evidence_spans"]) == 1
    assert bundle["evidence_spans"][0]["raw_text"] == quote
    assert bundle["evidence_spans"][0]["source_id"] == "urn:company-wiki:source:sha256:" + annual_sha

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
    project, environment = _project(tmp_path, with_sidecar=True)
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
    assert answered["status"] == "found", answered
    assert len(answered["matches"]) >= 1, answered
    for match in answered["matches"]:
        assert set(match) == SOURCE_REF_KEYS, sorted(set(match) ^ SOURCE_REF_KEYS)
    expected_annual_sha = sha256_bytes((project / "companies" / "ACME" / "annual-report-2025.txt").read_bytes())
    assert expected_annual_sha in {item["content_sha256"] for item in answered["matches"]}, answered

    assert snapshot_tree(project / "companies") == originals


def test_canonical_browser_stays_in_band_on_an_empty_projection(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    write_catalog_config(project, company_root(project))
    written = seed_company_documents(project, "ACME", {"acme-2025-10k.html": ACME_TEN_K_HTML})
    filing_path = written["ACME/acme-2025-10k.html"]
    filing_sha = sha256_bytes(filing_path.read_bytes())
    filing_urn = "urn:company-wiki:source:sha256:" + filing_sha
    sidecar = {
        "schema_version": "1.0",
        "canonical_entity_id": ENT_ACME,
        "display_name": "ACME Corp",
        "market": "US",
        "security_id": "ACME",
        "document_kind": "annual_report",
        "source_title": "ACME Corp Form 10-K 2025",
        "fiscal_year": 2025,
        "period_end": "2025-12-31",
        "filing_date": "2026-02-27",
        "form_type": "10-K",
        "provider": "sec",
        "provider_document_id": "0000876543-26-000001",
        "source_url": "https://www.sec.gov/Archives/edgar/data/87654321/000087654326000001/acme-2025.htm",
        "content_sha256": filing_sha,
        "retrieved_at": "2026-02-28T00:00:00Z",
        "collector_name": "sec_edgar",
        "collector_version": "1.0",
    }
    (filing_path.parent / f"{filing_path.name}.source.json").write_text(
        json.dumps(sidecar, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    config = project / "config" / "source_catalog.yaml"
    environment = p5_environment(tmp_path / "env")
    originals = snapshot_tree(project / "companies")

    scan = run_module(SOURCE_CATALOG, ["--config", str(config), "scan"], cwd=project, environment=environment)
    assert scan.returncode == 0, decode(scan.stderr)
    assert json_stdout(scan)["errors"] == 0

    refs = source_refs_from_index(config, cwd=project, environment=environment, entity=ENT_ACME)
    assert len(refs) == 1, refs
    filing_ref = refs[0]
    method = "sec-primary-dei/1"
    issuer_base = {
        "content_sha256": filing_sha,
        "extraction_method": method,
        "primary_cik": ACME_CIK,
        "issuer_record_id": "US:" + ACME_CIK,
    }
    facts_request = {
        "source_ref": filing_ref,
        "facts": {
            "document_kind": "annual_report",
            "entity": "ACME CORP",
            "market": "US",
            "security_id": "ACME",
            "fiscal_year": 2025,
            "fiscal_period": "FY",
            "form_type": "10-K",
            "period_end": "2025-12-31",
            "title": "ACME Corp Form 10-K 2025",
        },
        "evidence": {
            "document_kind": {
                "content_sha256": filing_sha,
                "extraction_method": method,
                "locator": "primary-dei:/DocumentType",
                "value": "annual_report",
            },
            "entity": {**issuer_base, "locator": "primary-dei:/EntityCentralIndexKey", "value": "ACME CORP"},
            "market": {**issuer_base, "locator": "primary-dei:/EntityCentralIndexKey", "value": "US"},
            "security_id": {**issuer_base, "locator": "primary-dei:/EntityCentralIndexKey", "value": "ACME"},
            "fiscal_year": {
                "content_sha256": filing_sha,
                "extraction_method": method,
                "locator": "primary-dei:/DocumentFiscalYearFocus",
                "value": 2025,
            },
            "fiscal_period": {
                "content_sha256": filing_sha,
                "extraction_method": method,
                "locator": "primary-dei:/DocumentFiscalPeriodFocus",
                "value": "FY",
            },
            "form_type": {
                "content_sha256": filing_sha,
                "extraction_method": method,
                "locator": "primary-dei:/DocumentType",
                "value": "10-K",
            },
            "period_end": {
                "content_sha256": filing_sha,
                "extraction_method": method,
                "locator": "primary-dei:/DocumentPeriodEndDate",
                "value": "2025-12-31",
            },
            "title": {
                "content_sha256": filing_sha,
                "extraction_method": method,
                "locator": "html:/html/head/title",
                "value": "ACME Corp Form 10-K 2025",
            },
        },
    }
    facts_path = tmp_path / "source-facts.json"
    facts_path.write_text(json.dumps(facts_request, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    recorded = run_module(
        SOURCE_CATALOG,
        ["--config", str(config), "source-facts", "--request", str(facts_path)],
        cwd=project,
        environment=environment,
    )
    assert recorded.returncode == 0, decode(recorded.stderr)
    assert json_stdout(recorded)["status"] == "recorded"

    sw_root = tmp_path / "sw_root"
    sw_root.mkdir()
    entities_payload = {
        ENT_ACME: {
            "selected_listing_id": LST_ACME,
            "identity_revision": 1,
            "owner_package": {
                "schema_version": "2.2.0",
                "object_type": "entity",
                "payload": {
                    "entity_id": ENT_ACME,
                    "canonical_name": "ACME Corp",
                    "identity_revision": 1,
                    "verified_issuer_receipt_id": "rcpt-acme-1",
                    "listings": [
                        {
                            "listing_id": LST_ACME,
                            "market": "US",
                            "exchange_mic": "XNAS",
                            "ticker": "ACME",
                            "security_id": "US:ACME",
                            "listing_status": "active",
                            "source_binding_ref": "bind-acme-1",
                        }
                    ],
                },
                "trusted_context": {
                    "market_registry": {"US": {"market": "US"}},
                    "identity_receipts": {
                        "rcpt-acme-1": {
                            "receipt_id": "rcpt-acme-1",
                            "entity_id": ENT_ACME,
                            "identity_revision": 1,
                            "kind": "verified_issuer",
                            "effective_status": "active",
                            "issuer_identifiers": {"sec_cik": ACME_CIK},
                        }
                    },
                    "source_bindings": {
                        "bind-acme-1": {
                            "listing_id": LST_ACME,
                            "security_id": "US:ACME",
                            "market": "US",
                            "entity_id": ENT_ACME,
                            "status": "active",
                            "source_namespace": "cwp_source_export_v2",
                            "source_record_id": filing_urn,
                        }
                    },
                },
            },
        }
    }
    (sw_root / "entities.json").write_text(
        json.dumps(entities_payload, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    sw_args = [
        "--config", str(config),
        "--sw-python", sys.executable,
        "--sw-cli", str(SW_PROOF_CLI),
        "--sw-root", str(sw_root),
    ]

    # 1. Real ingested entity must return "available" with exact entity data.
    present_req = {
        "schema_version": "company-wiki-canonical-document-browse-request/1",
        "canonical_entity_id": ENT_ACME,
        "as_of": "2026-12-31T00:00:00Z",
    }
    present_done = run_module(
        CANONICAL_BROWSER, sw_args, cwd=project, environment=environment,
        stdin=json.dumps(present_req).encode("utf-8"),
    )
    assert present_done.returncode == 0, decode(present_done.stderr)
    present_resp = json_stdout(present_done)
    assert present_resp["schema_version"] == "company-wiki-canonical-document-browse/1"
    assert present_resp["state"] == "available", present_resp
    assert len(present_resp["items"]) == 1, present_resp
    assert present_resp["items"][0]["source_ref"]["source_id"] == filing_urn
    assert present_resp["items"][0]["source_ref"]["content_sha256"] == filing_sha

    # 2. Nonexistent entity must NEVER return "available"; must be empty/not_found.
    absent_entity = "ENT_" + str(uuid.uuid4())
    absent_req = {
        "schema_version": "company-wiki-canonical-document-browse-request/1",
        "canonical_entity_id": absent_entity,
        "as_of": "2026-12-31T00:00:00Z",
    }
    absent_done = run_module(
        CANONICAL_BROWSER, sw_args, cwd=project, environment=environment,
        stdin=json.dumps(absent_req).encode("utf-8"),
    )
    assert absent_done.returncode == 0, decode(absent_done.stderr)
    absent_resp = json_stdout(absent_done)
    assert absent_resp["schema_version"] == "company-wiki-canonical-document-browse/1"
    assert absent_resp["state"] in {"empty", "not_found"}, absent_resp
    assert absent_resp["items"] == [], absent_resp
    assert "page" in absent_resp and "catalog_revision" in absent_resp

    # Read-only surface: the originals and the catalog are untouched.
    assert snapshot_tree(project / "companies") == originals
    assert (project / ".source_catalog" / "catalog.sqlite3").is_file()
