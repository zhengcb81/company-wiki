"""Contract tests for the strictly read-only ``company_wiki.public_read`` facade.

Covers:
- strict read-only public API surface (no write/download/delete/LLM methods);
- ``browse_documents``, ``get_document``, ``find_version_by_source_ref``
  (O(1) indexed hit/miss and CLI ``BY_SOURCE_REF_REQUEST_SCHEMA`` roundtrip);
- ``open_original_range(version_id, start, end)``: exact byte slice,
  O(1) ``seek(start)`` + bounded ``read(length)``, ``range_not_satisfiable``,
  ``../`` path-traversal refusal, and symlink/junction escape refusal;
- ``get_extraction`` over a real persisted narrative bundle;
- ``query_statements`` strict ``reuse_only`` enforcement;
- multi-company ``PublicCanonicalBrowser`` regressions:
  1. 2 CN companies (``600000`` & ``600001``) in both SHA sort orders without
     ``_cn_target_security`` poisoning;
  2. 1 US company (``CIK=111111``) + 2 CN companies: unindexed US company
     (``CIK=999999``) returns ``unknown`` (``verified_issuer_proof_unverified``),
     never ``conflict``, and never opens/parses CN PDFs;
  3. explicit ``source_urns`` pointing to a mismatched issuer, conflicting
     multi-URN anchors, and a single filing carrying contradictory keys all
     still fail-close with ``conflict``.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

import company_wiki.public_read as public_read_module
from company_wiki.public_read import (
    BY_SOURCE_REF_REQUEST_SCHEMA,
    CatalogReadClient,
    CatalogReadError,
)
from company_wiki.source_catalog import CatalogConfig, RootSpec, SourceCatalog
from company_wiki.source_catalog.assertion_service import record_source_facts
from company_wiki.source_catalog.bounded_http import BudgetedHTTPTransport
from company_wiki.source_catalog.canonical_writer import CanonicalSourceWriter
from company_wiki.source_catalog.document_browse_projection import document_version_id
from company_wiki.source_catalog.financial_statements.contracts import (
    STATEMENTS_REQUEST_SCHEMA_VERSION,
    StatementsRequest,
)
from company_wiki.source_catalog.financial_statements.service import (
    FinancialStatementsService,
)
from company_wiki.source_catalog.financial_statements.sina_provider import (
    SinaStatementsProvider,
)
from company_wiki.source_catalog.public_canonical_browser import (
    REQUEST_SCHEMA as CANONICAL_REQUEST_SCHEMA,
    VERIFIED_ISSUER_PROOF_SCHEMA,
    PublicCanonicalBrowser,
)
from company_wiki.source_catalog.public_document_browser import (
    BROWSE_REQUEST_SCHEMA,
    REOPEN_REQUEST_SCHEMA,
)
from company_wiki.source_catalog.security_identity import (
    SecurityMasterStore,
    SecurityRecord,
)
from company_wiki.source_catalog.source_reader import SourceReadError, SourceRef
from support.narrative_transport_fixture import published_fixture

REPO = Path(__file__).resolve().parents[2]
SINA_CAPTURE_DIR = REPO / "tests" / "fixtures" / "sina_statements"

ENT_US_A = "ENT_3f2a9c81-1111-4c01-9a01-000000001111"
ENT_US_UNINDEXED = "ENT_3f2a9c81-9999-4c09-9a09-000000009999"
ENT_CN_A = "ENT_3f2a9c81-6000-4c06-9a06-000000600000"
ENT_CN_B = "ENT_3f2a9c81-6001-4c06-9a06-000000600001"
AS_OF = "2026-10-30T00:00:00Z"

CIK_INDEXED = "111111"
CIK_UNINDEXED = "999999"
USCC_CN_A = "913101157626272806"
USCC_CN_B = "914403001922038216"

EXPECTED_CLIENT_METHODS = frozenset({
    "browse_documents",
    "get_document",
    "find_version_by_source_ref",
    "open_original_range",
    "get_extraction",
    "query_statements",
    "version_id_for_source_ref",
})

FORBIDDEN_SURFACE_TOKENS = (
    "write", "download", "delete", "remove", "llm", "model", "ocr",
    "import", "refresh", "register", "mutate", "ingest", "scan",
    "fetch", "upsert", "insert", "update", "put", "post", "drop",
    "commit", "save", "store", "writer",
)


def _sha(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _source_urn(body: bytes) -> str:
    return "urn:company-wiki:source:sha256:" + _sha(body)


def _document_urn(body: bytes) -> str:
    return "urn:company-wiki:document:sha256:" + _sha(body)


def _write_doc(directory: Path, name: str, body: bytes, sidecar: dict[str, Any]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / name
    target.write_bytes(body)
    (directory / f"{name}.source.json").write_text(
        json.dumps(sidecar, ensure_ascii=False), encoding="utf-8",
    )
    return target


def _write_config(tmp_path: Path) -> Path:
    config_path = tmp_path / "source_catalog.yaml"
    config_path.write_text(json.dumps({
        "schema_version": "1.0",
        "catalog_dir": str(tmp_path / ".source_catalog"),
        "reusable_root_kinds": ["company_raw"],
        "roots": [{
            "root_id": "company_raw",
            "kind": "company_raw",
            "path": str(tmp_path / "companies"),
            "priority": 10,
            "adapter_id": "company_raw_v1",
            "read_only": True,
            "reusable_for_filing": True,
        }],
    }), encoding="utf-8")
    return config_path


def _catalog_config(tmp_path: Path) -> CatalogConfig:
    return CatalogConfig(
        project_root=tmp_path,
        catalog_dir=tmp_path / ".source_catalog",
        roots=(
            RootSpec(
                "company_raw",
                tmp_path / "companies",
                "company_raw",
                priority=10,
                adapter_id="company_raw_v1",
                read_only=False,
                reusable_for_filing=True,
                canonical_write_target="companies",
            ),
        ),
        reusable_root_kinds=("company_raw",),
    )


def _us_html(cik: str, company: str, title: str) -> bytes:
    padded = cik.zfill(10)
    return (
        f"<html><head><title>{title}</title></head><body>"
        '<script type="application/json" id="primary-dei">'
        f'{{"EntityCentralIndexKey": "{padded}",'
        '"DocumentFiscalYearFocus": "2025",'
        '"DocumentFiscalPeriodFocus": "FY",'
        '"DocumentType": "10-K",'
        '"DocumentPeriodEndDate": "2025-12-31"}'
        f"</script><p>{company} annual report.</p></body></html>"
    ).encode("utf-8")


def _us_sidecar(
    entity: str, display: str, security: str, provider_id: str, title: str,
    *, source_url: str | None = None,
) -> dict[str, Any]:
    sidecar: dict[str, Any] = {
        "schema_version": "1.0",
        "canonical_entity_id": entity,
        "display_name": display,
        "market": "US",
        "security_id": security,
        "document_kind": "annual_report",
        "filing_date": "2026-02-27",
        "form_type": "10-K",
        "provider": "test",
        "provider_document_id": provider_id,
        "language": "en",
        "fiscal_year": 2025,
        "period_end": "2025-12-31",
        "title": title,
    }
    if source_url is not None:
        sidecar["source_url"] = source_url
    return sidecar


def _cn_sidecar(entity: str, display: str, security: str, provider_id: str) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "canonical_entity_id": entity,
        "display_name": display,
        "market": "CN",
        "security_id": security,
        "document_kind": "annual_report",
        "filing_date": "2026-03-30",
        "form_type": "FY",
        "provider": "test",
        "provider_document_id": provider_id,
        "language": "zh",
        "fiscal_year": 2025,
        "period_end": "2025-12-31",
        "title": f"{display} 2025 Annual Report",
    }


def _record_dei_facts(
    catalog: SourceCatalog, body: bytes, entity: str, security: str, cik: str, title: str,
) -> None:
    sha = _sha(body)
    facts = {
        "entity": entity,
        "market": "US",
        "security_id": security,
        "document_kind": "annual_report",
        "fiscal_year": 2025,
        "fiscal_period": "FY",
        "form_type": "10-K",
        "period_end": "2025-12-31",
        "title": title,
    }
    method = "sec-primary-dei/1"
    issuer_base = {
        "content_sha256": sha,
        "extraction_method": method,
        "primary_cik": cik,
        "issuer_record_id": "US:" + cik,
    }
    evidence = {
        "document_kind": {
            "content_sha256": sha, "extraction_method": method,
            "locator": "primary-dei:/DocumentType", "value": "annual_report",
        },
        "entity": {
            **issuer_base, "locator": "primary-dei:/EntityCentralIndexKey", "value": entity,
        },
        "market": {
            **issuer_base, "locator": "primary-dei:/EntityCentralIndexKey", "value": "US",
        },
        "security_id": {
            **issuer_base, "locator": "primary-dei:/EntityCentralIndexKey", "value": security,
        },
        "fiscal_year": {
            "content_sha256": sha, "extraction_method": method,
            "locator": "primary-dei:/DocumentFiscalYearFocus", "value": 2025,
        },
        "fiscal_period": {
            "content_sha256": sha, "extraction_method": method,
            "locator": "primary-dei:/DocumentFiscalPeriodFocus", "value": "FY",
        },
        "form_type": {
            "content_sha256": sha, "extraction_method": method,
            "locator": "primary-dei:/DocumentType", "value": "10-K",
        },
        "period_end": {
            "content_sha256": sha, "extraction_method": method,
            "locator": "primary-dei:/DocumentPeriodEndDate", "value": "2025-12-31",
        },
        "title": {
            "content_sha256": sha, "extraction_method": method,
            "locator": "html:/html/head/title", "value": title,
        },
    }
    ref = SourceRef(
        document_id=_document_urn(body),
        source_id=_source_urn(body),
        content_sha256=sha,
        byte_size=len(body),
        mime_type="text/html",
        schema_version="2.0",
    )
    result = record_source_facts(catalog, ref=ref, facts=facts, evidence=evidence)
    assert result["status"] == "recorded", result


def _record_cn_facts(catalog: SourceCatalog, body: bytes, entity: str, security: str) -> None:
    facts = {
        "entity": entity,
        "market": "CN",
        "security_id": security,
        "document_kind": "annual_report",
        "fiscal_year": 2025,
        "period_end": "2025-12-31",
    }
    evidence = {key: {"locator": "sidecar:" + key, "value": value} for key, value in facts.items()}
    ref = SourceRef(
        document_id=_document_urn(body),
        source_id=_source_urn(body),
        content_sha256=_sha(body),
        byte_size=len(body),
        mime_type="application/pdf",
        schema_version="2.0",
    )
    result = record_source_facts(catalog, ref=ref, facts=facts, evidence=evidence)
    assert result["status"] == "recorded", result


def _canonical_request(entity: str = ENT_US_A, **overrides: Any) -> dict[str, Any]:
    request: dict[str, Any] = {
        "schema_version": CANONICAL_REQUEST_SCHEMA,
        "canonical_entity_id": entity,
        "listing_id": None,
        "analysis_subject_id": None,
        "as_of": AS_OF,
        "document_kinds": None,
        "fiscal_years": None,
        "language": None,
        "limit": None,
        "cursor": None,
        "proof_snapshot_id": None,
    }
    request.update(overrides)
    return request


def _issuer_proof(
    *,
    entity: str = ENT_US_A,
    cik: str | None = None,
    uscc: str | None = None,
    hk_code: str | None = None,
    hk_name: str | None = None,
    source_urns: tuple[str, ...] = (),
) -> dict[str, Any]:
    proof: dict[str, Any] = {
        "schema_version": VERIFIED_ISSUER_PROOF_SCHEMA,
        "entity_id": entity,
        "selected_listing_id": None,
        "as_of": AS_OF,
        "identity_revision": 1,
        "receipt_sha256": "a" * 64,
        "library_revision": "not_provided_no_global_revision",
        "cik": cik,
        "uscc": uscc,
        "hk_code": hk_code,
        "source_urns": list(source_urns),
    }
    if hk_code is not None:
        proof["hk_name"] = hk_name or "Example Holdings Limited"
    return proof


def _snapshot_files(root: Path) -> dict[str, tuple[str, int]]:
    result: dict[str, tuple[str, int]] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.name.endswith("-shm"):
            data = path.read_bytes()
            result[str(path)] = (_sha(data), len(data))
    return result


def _ordered_cn_bodies(first_is_a: bool) -> tuple[bytes, bytes]:
    """Build two CN PDF payloads with deterministic SHA-256 sort order."""
    base_a = b"%PDF-1.4 CN-COMPANY-600000-ANNUAL-2025-"
    base_b = b"%PDF-1.4 CN-COMPANY-600001-ANNUAL-2025-"
    for nonce in range(64):
        body_a = base_a + f"a{nonce}".encode("ascii")
        body_b = base_b + f"b{nonce}".encode("ascii")
        if first_is_a and _sha(body_a) < _sha(body_b):
            return body_a, body_b
        if not first_is_a and _sha(body_b) < _sha(body_a):
            return body_a, body_b
    raise AssertionError("failed to find deterministic SHA pair")


# --- 1. Strictly read-only public API surface --------------------------------


def test_public_read_api_surface_is_strictly_read_only() -> None:
    assert public_read_module.__all__ == [
        "BY_SOURCE_REF_REQUEST_SCHEMA",
        "CatalogReadClient",
        "CatalogReadError",
    ]
    public_members = {
        name for name in dir(CatalogReadClient) if not name.startswith("_")
    }
    assert public_members == EXPECTED_CLIENT_METHODS
    for member in public_members:
        lowered = member.lower()
        assert not any(token in lowered for token in FORBIDDEN_SURFACE_TOKENS), member
    assert CatalogReadClient.__slots__ == ("_config",)

    with pytest.raises(CatalogReadError) as empty_path:
        CatalogReadClient("   ")
    assert empty_path.value.status == "blocked"
    assert empty_path.value.reason == "invalid_config_path"


# --- 2. browse_documents, get_document, find_version_by_source_ref + CLI -----


def test_browse_get_and_indexed_find_version_with_cli_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    us_body = _us_html(CIK_INDEXED, "ALPHA INC", "ALPHA Form 10-K 2025")
    _write_doc(
        tmp_path / "companies" / "ALPHA" / "raw" / "annual",
        "alpha_10k_2025.html",
        us_body,
        _us_sidecar(ENT_US_A, "ALPHA INC", "ALPH", "alpha-10k-25", "ALPHA Form 10-K 2025"),
    )
    config_path = _write_config(tmp_path)
    catalog = SourceCatalog(_catalog_config(tmp_path))
    try:
        catalog.scan()
        _record_dei_facts(
            catalog, us_body, "ALPHA INC", "ALPH", CIK_INDEXED, "ALPHA Form 10-K 2025",
        )
    finally:
        catalog.close()

    before = _snapshot_files(tmp_path)
    client = CatalogReadClient(config_path)

    browsed = client.browse_documents({
        "schema_version": BROWSE_REQUEST_SCHEMA,
        "canonical_entity_id": ENT_US_A,
    })
    assert browsed["state"] == "available"
    assert len(browsed["items"]) == 1
    item = browsed["items"][0]
    version_id = item["document_version_id"]
    source_ref = item["source_ref"]

    # Reopen through both get_document and browse_documents(REOPEN_REQUEST_SCHEMA).
    reopened = client.get_document(version_id)
    assert reopened["state"] == "available"
    assert reopened["document"] == item
    assert client.browse_documents({
        "schema_version": REOPEN_REQUEST_SCHEMA,
        "document_version_id": version_id,
    }) == reopened

    # Canonical browse works via both explicit proof arg and embedded payload.
    proof = _issuer_proof(entity=ENT_US_A, cik=CIK_INDEXED)
    canonical_arg = client.browse_documents(_canonical_request(ENT_US_A), verified_issuer_proof=proof)
    canonical_inline = client.browse_documents({
        **_canonical_request(ENT_US_A),
        "verified_issuer_proof": proof,
    })
    assert canonical_arg["binding"]["status"] == "verified"
    assert [row["source_ref"]["content_sha256"] for row in canonical_arg["items"]] == [_sha(us_body)]
    assert canonical_inline["items"] == canonical_arg["items"]

    # Invalid requests and malformed/missing version IDs fail cleanly.
    with pytest.raises(CatalogReadError) as bad_schema:
        client.browse_documents({"schema_version": "unknown-schema/99"})
    assert bad_schema.value.status == "blocked"
    assert bad_schema.value.reason == "unsupported_request_version"

    with pytest.raises(CatalogReadError) as bad_vid:
        client.get_document("not-a-version-id")
    assert bad_vid.value.status == "blocked"
    assert bad_vid.value.reason == "invalid_document_version_id"

    missing_vid = document_version_id(
        "urn:company-wiki:document:sha256:" + "0" * 64,
        "urn:company-wiki:source:sha256:" + "0" * 64,
        "0" * 64,
    )
    assert client.get_document(missing_vid)["state"] == "not_found"

    # O(1) indexed lookup: forbid full-catalog scans on SourceCatalog.
    def _forbid_full_scan(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("find_version_by_source_ref must use indexed O(1) lookup")

    monkeypatch.setattr(SourceCatalog, "iter_original_version_identities", _forbid_full_scan)
    monkeypatch.setattr(SourceCatalog, "browse_entity_records", _forbid_full_scan)

    found_triple = client.find_version_by_source_ref(
        source_ref["document_id"], source_ref["source_id"], source_ref["content_sha256"],
    )
    found_mapping = client.find_version_by_source_ref(source_ref)
    assert found_triple == item
    assert found_mapping == item
    assert client.version_id_for_source_ref(source_ref) == version_id

    with pytest.raises(CatalogReadError) as miss:
        client.find_version_by_source_ref(
            "urn:company-wiki:document:sha256:" + "f" * 64,
            "urn:company-wiki:source:sha256:" + "f" * 64,
            "f" * 64,
        )
    assert miss.value.status in {"not_indexed", "not_found"}

    # CLI BY_SOURCE_REF_REQUEST_SCHEMA roundtrip (hit and miss).
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO / "src")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    cli_cmd = [
        sys.executable, "-B", "-m",
        "company_wiki.source_catalog.public_document_browser_cli",
        "--config", str(config_path),
    ]
    cli_hit = subprocess.run(
        cli_cmd,
        input=json.dumps({
            "schema_version": BY_SOURCE_REF_REQUEST_SCHEMA,
            "document_id": source_ref["document_id"],
            "source_id": source_ref["source_id"],
            "content_sha256": source_ref["content_sha256"],
        }).encode("utf-8"),
        capture_output=True, cwd=str(tmp_path), env=env, timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert cli_hit.returncode == 0, cli_hit.stderr.decode("utf-8", "replace")
    cli_payload = json.loads(cli_hit.stdout.decode("utf-8"))
    assert cli_payload == item
    assert str(tmp_path) not in cli_hit.stdout.decode("utf-8")

    cli_miss = subprocess.run(
        cli_cmd,
        input=json.dumps({
            "schema_version": BY_SOURCE_REF_REQUEST_SCHEMA,
            "document_id": "urn:company-wiki:document:sha256:" + "e" * 64,
            "source_id": "urn:company-wiki:source:sha256:" + "e" * 64,
            "content_sha256": "e" * 64,
        }).encode("utf-8"),
        capture_output=True, cwd=str(tmp_path), env=env, timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert cli_miss.returncode == 2
    assert cli_miss.stdout == b""
    err_json = json.loads(cli_miss.stderr.decode("utf-8").splitlines()[-1])
    assert err_json["state"] == "blocked"

    # Zero mutations anywhere under tmp_path across every read.
    assert _snapshot_files(tmp_path) == before


# --- 3. open_original_range: slice, O(1) seek/read, bounds, traversal, link --


def test_open_original_range_exact_slice_o1_seek_and_bounds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = b"%PDF-1.4 " + bytes((index * 37 + 11) % 256 for index in range(65_527))
    assert len(body) == 65_536
    original = _write_doc(
        tmp_path / "companies" / "RANGECO" / "raw",
        "filing.pdf",
        body,
        _cn_sidecar(ENT_CN_A, "RANGECO", "600000", "range-1"),
    )
    config_path = _write_config(tmp_path)
    catalog = SourceCatalog(_catalog_config(tmp_path))
    try:
        catalog.scan()
    finally:
        catalog.close()

    client = CatalogReadClient(config_path)
    item = client.find_version_by_source_ref(
        _document_urn(body), _source_urn(body), _sha(body),
    )
    version_id = item["document_version_id"]
    source_ref = item["source_ref"]

    # Boundary slices through both version_id and SourceRef mapping.
    assert client.open_original_range(version_id, 0, 0) == body[0:1]
    assert client.open_original_range(source_ref, len(body) - 1, len(body) - 1) == body[-1:]

    # Spy on Path.open to verify O(1) seek(start) + bounded read(end - start + 1).
    real_open = Path.open
    seeks: list[tuple[Any, ...]] = []
    reads: list[tuple[Any, ...]] = []
    bytes_read = 0
    resolved_target = original.resolve()

    class _SpyHandle:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def __enter__(self) -> "_SpyHandle":
            return self

        def __exit__(self, *exc: Any) -> Any:
            return self._inner.__exit__(*exc)

        def seek(self, offset: int, whence: int = 0) -> int:
            seeks.append((offset, whence))
            return self._inner.seek(offset, whence)

        def read(self, size: int = -1) -> bytes:
            nonlocal bytes_read
            reads.append((size,))
            chunk = self._inner.read(size)
            bytes_read += len(chunk)
            return chunk

    def _spy_open(self: Path, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        handle = real_open(self, mode, *args, **kwargs)
        if "b" in mode and self.resolve() == resolved_target:
            return _SpyHandle(handle)
        return handle

    monkeypatch.setattr(Path, "open", _spy_open)
    start, end = 40_000, 40_127
    expected_len = end - start + 1
    sliced = client.open_original_range(version_id, start, end)
    assert sliced == body[start : end + 1]
    assert seeks == [(start, 0)]
    assert reads == [(expected_len,)]
    assert bytes_read == expected_len

    # Out-of-range refusals.
    for bad_start, bad_end in ((0, len(body)), (len(body), len(body) + 10)):
        with pytest.raises(CatalogReadError) as oob:
            client.open_original_range(version_id, bad_start, bad_end)
        assert oob.value.status == "blocked"
        assert oob.value.reason == "range_not_satisfiable"

    # Malformed range arguments.
    for bad_start, bad_end in ((-1, 5), (10, 5), (True, 5), (0, False)):
        with pytest.raises(CatalogReadError) as invalid:
            client.open_original_range(version_id, bad_start, bad_end)  # type: ignore[arg-type]
        assert invalid.value.status == "blocked"
        assert invalid.value.reason == "invalid_range"


def test_open_original_range_refuses_path_traversal_and_symlink_junction_escape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = b"%PDF-1.4 " + b"0123456789ABCDEF" * 4
    _write_doc(
        tmp_path / "companies" / "SAFE" / "raw",
        "safe.pdf",
        body,
        _cn_sidecar(ENT_CN_A, "SAFE", "600000", "safe-1"),
    )
    outside_dir = tmp_path / "outside_owner"
    outside_dir.mkdir()
    outside_file = outside_dir / "secret.pdf"
    outside_bytes = b"%PDF-1.4 " + b"SECRET-OUTSIDE!!" * 4
    assert len(outside_bytes) == len(body)
    outside_file.write_bytes(outside_bytes)

    config_path = _write_config(tmp_path)
    catalog = SourceCatalog(_catalog_config(tmp_path))
    try:
        catalog.scan()
        version_id = document_version_id(_document_urn(body), _source_urn(body), _sha(body))
        client = CatalogReadClient(config_path)

        # Spy to guarantee outside_file is NEVER opened.
        real_open = Path.open
        outside_resolved = outside_file.resolve()

        def _guard_outside_open(self: Path, *args: Any, **kwargs: Any) -> Any:
            if self.resolve() == outside_resolved:
                raise AssertionError("outside file must never be opened")
            return real_open(self, *args, **kwargs)

        monkeypatch.setattr(Path, "open", _guard_outside_open)

        # 1) Relative path traversal (`../`) in catalog location row.
        with catalog.store.transaction() as connection:
            connection.execute(
                "UPDATE locations SET relative_path=?, absolute_path=? WHERE role='original_primary'",
                ("../outside_owner/secret.pdf", str(outside_file)),
            )
        with pytest.raises(CatalogReadError) as traversal:
            client.open_original_range(version_id, 0, 15)
        assert traversal.value.status == "unavailable"
        assert traversal.value.reason == "no_verified_location"
        assert isinstance(traversal.value.__cause__, SourceReadError)
        assert traversal.value.__cause__.detail == "invalid_relative_path"
        assert str(outside_file) not in str(traversal.value)

        # 2) Directory junction (Windows) or symlink (POSIX) escape inside root.
        escape_link = tmp_path / "companies" / "escape_link"
        if os.name == "nt":
            subprocess.run(
                [
                    "cmd.exe", "/d", "/c", "mklink", "/J",
                    escape_link.name, os.path.relpath(outside_dir, escape_link.parent),
                ],
                cwd=escape_link.parent,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                check=True,
                timeout=15,
                env={
                    key: value for key, value in os.environ.items()
                    if key.upper() in {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "COMSPEC"}
                },
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        else:
            try:
                escape_link.symlink_to(outside_dir, target_is_directory=True)
            except OSError:
                pytest.skip("host denied symlink creation")
        try:
            assert escape_link.resolve() == outside_dir.resolve()
            with catalog.store.transaction() as connection:
                connection.execute(
                    "UPDATE locations SET relative_path=?, absolute_path=? WHERE role='original_primary'",
                    ("escape_link/secret.pdf", str(escape_link / "secret.pdf")),
                )
            with pytest.raises(CatalogReadError) as escape:
                client.open_original_range(version_id, 0, 15)
            assert escape.value.status == "unavailable"
            assert escape.value.reason == "no_verified_location"
            assert isinstance(escape.value.__cause__, SourceReadError)
            assert escape.value.__cause__.detail == "artifact_path_outside_allowed_root"
            assert str(outside_file) not in str(escape.value)
        finally:
            if os.name == "nt":
                escape_link.rmdir()
            else:
                escape_link.unlink()
    finally:
        catalog.close()


# --- 4. get_extraction -------------------------------------------------------


def test_get_extraction_returns_persisted_bundle_and_refuses_invalid_ids(tmp_path: Path) -> None:
    with published_fixture(tmp_path, kind="txt") as fixture:
        db_path = fixture.catalog.store.database_path
        before_db = _sha(db_path.read_bytes())

        client = CatalogReadClient(fixture.config_path)
        source_ref = fixture.source_ref.to_dict()
        version_id = client.version_id_for_source_ref(source_ref)

        extracted = client.get_extraction(version_id)
        assert extracted["schema_version"] == "company-wiki-public-extraction/1"
        assert extracted["document_version_id"] == version_id
        assert extracted["source_ref"] == source_ref
        assert extracted["bundle"] == json.loads(fixture.payload.decode("utf-8"))
        assert extracted["bundle_byte_size"] == len(fixture.payload)
        assert extracted["reference_receipt"]["status"] == "metadata_only"
        assert extracted["receipt"]["replay_status"] == "verified"
        assert str(fixture.root) not in json.dumps(extracted, ensure_ascii=False)
        assert _sha(db_path.read_bytes()) == before_db

        with pytest.raises(CatalogReadError) as bad:
            client.get_extraction("bad-id")
        assert bad.value.status == "blocked"
        assert bad.value.reason == "invalid_document_version_id"

        missing_vid = document_version_id(
            "urn:company-wiki:document:sha256:" + "1" * 64,
            "urn:company-wiki:source:sha256:" + "1" * 64,
            "1" * 64,
        )
        with pytest.raises(CatalogReadError) as missing:
            client.get_extraction(missing_vid)
        assert missing.value.status == "not_found"
        assert missing.value.reason == "document_version_not_indexed"


# --- 5. query_statements strict reuse_only enforcement -----------------------


def test_query_statements_enforces_strict_reuse_only(tmp_path: Path) -> None:
    project = tmp_path / "project"
    companies = project / "companies"
    companies.mkdir(parents=True)
    config_path = _write_config(project)

    pages = {
        page: gzip.decompress(
            (SINA_CAPTURE_DIR / f"sh688012-lrb-type0-page{page}-num10.json.gz").read_bytes()
        )
        for page in range(1, 5)
    }

    def _handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params.get("page", "1"))
        body = pages.get(page)
        if body is None:
            return httpx.Response(200, json={"result": {"status": {"code": 0}, "data": None}})
        return httpx.Response(200, content=body)

    catalog = SourceCatalog(_catalog_config(project))
    try:
        catalog.scan()
        store = SecurityMasterStore(catalog.config.catalog_dir / "security_master")
        store.write_market(
            "CN",
            (
                SecurityRecord(
                    canonical_name="中微公司",
                    market="CN",
                    exchange="SSE",
                    ticker="688012",
                    security_id="688012",
                    aliases=("中微",),
                    active=True,
                    source_name="cninfo",
                    source_url="https://www.cninfo.com.cn/",
                    source_record_id="9900033375",
                    identifiers={},
                ),
            ),
            retrieved_at="2026-10-25T00:00:00Z",
            sources=("cninfo",),
        )
        provider = SinaStatementsProvider(
            http_client_factory=lambda budget: httpx.Client(
                transport=BudgetedHTTPTransport(httpx.MockTransport(_handler), budget)
            )
        )
        service = FinancialStatementsService(
            catalog=catalog,
            writer=CanonicalSourceWriter(catalog),
            provider=provider,
        )
        seed_response = service.handle_request(StatementsRequest.from_payload({
            "schema_version": STATEMENTS_REQUEST_SCHEMA_VERSION,
            "company_query": "中微公司",
            "market": "CN",
            "statements": ["income_statement"],
            "report_types": ["annual", "semi_annual", "q1", "q3"],
            "period_end_from": "2016-01-01",
            "period_end_to": "2026-06-30",
            "knowledge_mode": "current_snapshot",
            "as_of_date": "2026-10-25",
            "intent": "fetch_if_missing",
            "acquisition_limits": {
                "max_bytes": 8_000_000,
                "timeout_seconds": 60,
                "max_cost_usd": "0.00",
            },
        }))
        assert seed_response["status"] == "complete"
    finally:
        catalog.close()

    base_request: dict[str, Any] = {
        "schema_version": STATEMENTS_REQUEST_SCHEMA_VERSION,
        "company_query": "中微公司",
        "market": "CN",
        "statements": ["income_statement"],
        "report_types": ["annual", "semi_annual", "q1", "q3"],
        "period_end_from": "2016-01-01",
        "period_end_to": "2026-06-30",
        "knowledge_mode": "current_snapshot",
        "as_of_date": "2026-10-25",
    }
    valid_limits = {
        "max_bytes": 8_000_000,
        "timeout_seconds": 60,
        "max_cost_usd": "0.00",
    }
    before = _snapshot_files(project)
    client = CatalogReadClient(config_path)

    # 1) Omitted intent safely defaults to reuse_only (zero HTTP, zero writes).
    omitted_no_limits = client.query_statements(base_request)
    assert omitted_no_limits["status"] == "complete"
    assert omitted_no_limits["request"]["intent"] == "reuse_only"
    assert omitted_no_limits["usage"]["http_requests"] == 0
    assert omitted_no_limits["statements"][0]["reports"]
    assert _snapshot_files(project) == before

    omitted_with_limits = client.query_statements({
        **base_request,
        "acquisition_limits": valid_limits,
    })
    assert omitted_with_limits["status"] == "complete"
    assert omitted_with_limits["request"]["intent"] == "reuse_only"
    assert omitted_with_limits["usage"]["http_requests"] == 0
    assert omitted_with_limits["statements"][0]["reports"]
    assert _snapshot_files(project) == before

    # 2) fetch_if_missing and refresh are strictly refused.
    for forbidden_intent in ("fetch_if_missing", "refresh"):
        with pytest.raises(CatalogReadError) as refused:
            client.query_statements({
                **base_request,
                "intent": forbidden_intent,
                "acquisition_limits": valid_limits,
            })
        assert refused.value.status == "blocked"
        assert refused.value.reason == "read_only_request_required"

    # 3) Explicit reuse_only succeeds with zero network usage and zero writes.
    reused = client.query_statements({
        **base_request,
        "intent": "reuse_only",
        "acquisition_limits": None,
    })
    assert reused["status"] == "complete"
    assert reused["usage"]["http_requests"] == 0
    assert reused["statements"][0]["reports"]
    assert _snapshot_files(project) == before


# --- 6. Multi-company PublicCanonicalBrowser regressions ---------------------


def _seed_cn_uscc_master(catalog: SourceCatalog) -> None:
    store = SecurityMasterStore(catalog.config.catalog_dir / "security_master")
    store.write_market(
        "CN",
        (
            SecurityRecord(
                canonical_name="CN COMPANY A",
                market="CN",
                exchange="SSE",
                ticker="600000",
                security_id="600000",
                aliases=("CN COMPANY A",),
                active=True,
                source_name="test",
                source_url="https://example.invalid/cn",
                source_record_id="cn-600000",
                identifiers={"uscc": USCC_CN_A},
            ),
            SecurityRecord(
                canonical_name="CN COMPANY B",
                market="CN",
                exchange="SSE",
                ticker="600001",
                security_id="600001",
                aliases=("CN COMPANY B",),
                active=True,
                source_name="test",
                source_url="https://example.invalid/cn",
                source_record_id="cn-600001",
                identifiers={"uscc": USCC_CN_B},
            ),
        ),
        retrieved_at=AS_OF,
        sources=("https://example.invalid/cn",),
    )


@pytest.mark.parametrize("first_is_a", [True, False], ids=["600000-first", "600001-first"])
def test_cn_multi_company_uscc_lookup_has_no_target_security_poisoning(
    tmp_path: Path, first_is_a: bool,
) -> None:
    body_a, body_b = _ordered_cn_bodies(first_is_a)
    if first_is_a:
        assert _sha(body_a) < _sha(body_b)
    else:
        assert _sha(body_b) < _sha(body_a)

    companies = tmp_path / "companies"
    _write_doc(
        companies / "CN_A" / "raw" / "annual", "cn_a_2025.pdf", body_a,
        _cn_sidecar(ENT_CN_A, "CN COMPANY A", "600000", "cn-a-25"),
    )
    _write_doc(
        companies / "CN_B" / "raw" / "annual", "cn_b_2025.pdf", body_b,
        _cn_sidecar(ENT_CN_B, "CN COMPANY B", "600001", "cn-b-25"),
    )
    config_path = _write_config(tmp_path)
    catalog = SourceCatalog(_catalog_config(tmp_path))
    try:
        catalog.scan()
        _record_cn_facts(catalog, body_a, "CN COMPANY A", "600000")
        _record_cn_facts(catalog, body_b, "CN COMPANY B", "600001")
        _seed_cn_uscc_master(catalog)
    finally:
        catalog.close()

    client = CatalogReadClient(config_path)

    res_a = client.browse_documents(
        _canonical_request(ENT_CN_A),
        verified_issuer_proof=_issuer_proof(entity=ENT_CN_A, uscc=USCC_CN_A),
    )
    assert res_a["binding"]["status"] == "verified", res_a["binding"]
    assert res_a["binding"]["issuer"]["namespace"] == "cn.uscc"
    assert res_a["binding"]["issuer"]["value"] == USCC_CN_A
    assert [row["source_ref"]["content_sha256"] for row in res_a["items"]] == [_sha(body_a)]

    res_b = client.browse_documents(
        _canonical_request(ENT_CN_B),
        verified_issuer_proof=_issuer_proof(entity=ENT_CN_B, uscc=USCC_CN_B),
    )
    assert res_b["binding"]["status"] == "verified", res_b["binding"]
    assert res_b["binding"]["issuer"]["namespace"] == "cn.uscc"
    assert res_b["binding"]["issuer"]["value"] == USCC_CN_B
    assert [row["source_ref"]["content_sha256"] for row in res_b["items"]] == [_sha(body_b)]


def test_unindexed_us_and_hk_proofs_return_unknown_without_parsing_cn_pdfs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    us_body = _us_html(CIK_INDEXED, "INDEXED US CORP", "INDEXED US Form 10-K 2025")
    cn_a_body, cn_b_body = _ordered_cn_bodies(first_is_a=True)

    companies = tmp_path / "companies"
    _write_doc(
        companies / "US_ONE" / "raw" / "annual", "us_one_10k.html", us_body,
        _us_sidecar(ENT_US_A, "INDEXED US CORP", "USONE", "us-one-25", "INDEXED US Form 10-K 2025"),
    )
    _write_doc(
        companies / "CN_A" / "raw" / "annual", "cn_a_2025.pdf", cn_a_body,
        _cn_sidecar(ENT_CN_A, "CN COMPANY A", "600000", "cn-a-25"),
    )
    _write_doc(
        companies / "CN_B" / "raw" / "annual", "cn_b_2025.pdf", cn_b_body,
        _cn_sidecar(ENT_CN_B, "CN COMPANY B", "600001", "cn-b-25"),
    )
    config_path = _write_config(tmp_path)
    catalog = SourceCatalog(_catalog_config(tmp_path))
    try:
        catalog.scan()
        _record_dei_facts(
            catalog, us_body, "INDEXED US CORP", "USONE", CIK_INDEXED, "INDEXED US Form 10-K 2025",
        )
        _record_cn_facts(catalog, cn_a_body, "CN COMPANY A", "600000")
        _record_cn_facts(catalog, cn_b_body, "CN COMPANY B", "600001")
    finally:
        catalog.close()

    def _forbid_cn_parse(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("CN PDF must not be opened or parsed for a non-CN proof")

    import company_wiki.source_catalog.cn_primary_issuer as cn_primary_issuer_module

    monkeypatch.setattr(cn_primary_issuer_module, "pdf_text_pages", _forbid_cn_parse)
    monkeypatch.setattr(cn_primary_issuer_module, "extract_cn_issuer", _forbid_cn_parse)

    client = CatalogReadClient(config_path)

    # Unindexed US company (CIK=999999) without source_urns -> unknown, NOT conflict, 0 CN parses.
    unindexed_us = client.browse_documents(
        _canonical_request(ENT_US_UNINDEXED),
        verified_issuer_proof=_issuer_proof(entity=ENT_US_UNINDEXED, cik=CIK_UNINDEXED),
    )
    assert unindexed_us["binding"]["status"] == "unknown", unindexed_us["binding"]
    assert "verified_issuer_proof_unverified" in unindexed_us["binding"]["reason_codes"]
    assert unindexed_us["items"] == []
    assert unindexed_us["page"]["total_status"] == "unknown"

    # Unindexed HK company without source_urns -> unknown, NOT conflict, 0 CN parses.
    unindexed_hk = client.browse_documents(
        _canonical_request(ENT_US_UNINDEXED),
        verified_issuer_proof=_issuer_proof(
            entity=ENT_US_UNINDEXED, hk_code="00700", hk_name="Tencent Holdings Limited",
        ),
    )
    assert unindexed_hk["binding"]["status"] == "unknown", unindexed_hk["binding"]
    assert "verified_issuer_proof_unverified" in unindexed_hk["binding"]["reason_codes"]
    assert unindexed_hk["items"] == []


def test_explicit_mismatched_source_urns_and_contradictory_filing_still_conflict(
    tmp_path: Path,
) -> None:
    us_body = _us_html(CIK_INDEXED, "INDEXED US CORP", "INDEXED US Form 10-K 2025")
    cn_a_body, cn_b_body = _ordered_cn_bodies(first_is_a=True)
    # Single filing whose source_url archive CIK (111111) contradicts its DEI CIK (222222).
    contradictory_body = _us_html("222222", "SPLIT CORP", "SPLIT Form 10-K 2025")

    companies = tmp_path / "companies"
    _write_doc(
        companies / "US_ONE" / "raw" / "annual", "us_one_10k.html", us_body,
        _us_sidecar(ENT_US_A, "INDEXED US CORP", "USONE", "us-one-25", "INDEXED US Form 10-K 2025"),
    )
    _write_doc(
        companies / "CN_A" / "raw" / "annual", "cn_a_2025.pdf", cn_a_body,
        _cn_sidecar(ENT_CN_A, "CN COMPANY A", "600000", "cn-a-25"),
    )
    _write_doc(
        companies / "CN_B" / "raw" / "annual", "cn_b_2025.pdf", cn_b_body,
        _cn_sidecar(ENT_CN_B, "CN COMPANY B", "600001", "cn-b-25"),
    )
    _write_doc(
        companies / "SPLIT" / "raw" / "annual", "split_10k.html", contradictory_body,
        _us_sidecar(
            ENT_US_UNINDEXED, "SPLIT CORP", "SPLT", "split-25", "SPLIT Form 10-K 2025",
            source_url="https://www.sec.gov/Archives/edgar/data/111111/000011111126000001/split.htm",
        ),
    )
    catalog = SourceCatalog(_catalog_config(tmp_path))
    try:
        catalog.scan()
        _record_dei_facts(
            catalog, us_body, "INDEXED US CORP", "USONE", CIK_INDEXED, "INDEXED US Form 10-K 2025",
        )
        _record_cn_facts(catalog, cn_a_body, "CN COMPANY A", "600000")
        _record_cn_facts(catalog, cn_b_body, "CN COMPANY B", "600001")
        _record_dei_facts(
            catalog, contradictory_body, "SPLIT CORP", "SPLT", "222222", "SPLIT Form 10-K 2025",
        )
        _seed_cn_uscc_master(catalog)

        # 1) Explicit US source_urn pointing to CIK=111111 when proof asserts CIK=999999.
        us_mismatch = PublicCanonicalBrowser(
            catalog,
            verified_issuer_proof=_issuer_proof(
                entity=ENT_US_UNINDEXED, cik=CIK_UNINDEXED, source_urns=(_source_urn(us_body),),
            ),
        ).browse(_canonical_request(ENT_US_UNINDEXED))
        assert us_mismatch["binding"]["status"] == "conflict"
        assert "verified_issuer_proof_source_conflict" in us_mismatch["binding"]["reason_codes"]
        assert us_mismatch["items"] == []

        # 2) Explicit CN source_urn pointing to USCC_CN_B when proof asserts USCC_CN_A.
        cn_mismatch = PublicCanonicalBrowser(
            catalog,
            verified_issuer_proof=_issuer_proof(
                entity=ENT_CN_A, uscc=USCC_CN_A, source_urns=(_source_urn(cn_b_body),),
            ),
        ).browse(_canonical_request(ENT_CN_A))
        assert cn_mismatch["binding"]["status"] == "conflict"
        assert "verified_issuer_proof_source_conflict" in cn_mismatch["binding"]["reason_codes"]
        assert cn_mismatch["items"] == []

        # 3) Two explicit CN source_urns belonging to two different CN issuers.
        multi_cn_conflict = PublicCanonicalBrowser(
            catalog,
            verified_issuer_proof=_issuer_proof(
                entity=ENT_CN_A,
                source_urns=(_source_urn(cn_a_body), _source_urn(cn_b_body)),
            ),
        ).browse(_canonical_request(ENT_CN_A))
        assert multi_cn_conflict["binding"]["status"] == "conflict"
        assert "verified_issuer_proof_issuer_conflict" in multi_cn_conflict["binding"]["reason_codes"]
        assert multi_cn_conflict["items"] == []

        # 4) Single filing with contradictory keys (archive CIK 111111 vs DEI CIK 222222).
        single_contradiction = PublicCanonicalBrowser(
            catalog,
            verified_issuer_proof=_issuer_proof(
                entity=ENT_US_UNINDEXED,
                cik="222222",
                source_urns=(_source_urn(contradictory_body),),
            ),
        ).browse(_canonical_request(ENT_US_UNINDEXED))
        assert single_contradiction["binding"]["status"] == "conflict"
        assert "primary_issuer_conflict" in single_contradiction["binding"]["reason_codes"]
        assert single_contradiction["items"] == []
    finally:
        catalog.close()
