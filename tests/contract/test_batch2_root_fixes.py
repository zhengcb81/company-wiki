"""Regression tests for P1 Batch 2 root-cause fixes (FIX-CWP-01 / 02 / 03)."""

from __future__ import annotations

from dataclasses import replace
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from company_wiki.source_catalog import (
    AcquisitionCoordinator,
    AcquisitionJournal,
    AdapterRegistry,
    CanonicalImportError,
    CanonicalSourceWriter,
    CatalogConfig,
    DownloadAdapter,
    DownloadCandidate,
    DownloadReceipt,
    ResolutionStatus,
    SourceAcquisitionService,
    SourceCatalog,
    SourceRequest,
    SourceResolver,
)
from company_wiki.source_catalog.acquisition_validation import candidate_scope_problem
from company_wiki.source_catalog.lock import CatalogOperationLock
from company_wiki.source_catalog.models import RootSpec
from company_wiki.source_catalog.security_identity import SecurityMasterStore
from company_wiki.source_contract import SourceRef


def _minimal_pdf(text: str) -> bytes:
    """Build a tiny valid PDF carrying *text* so PyMuPDF/magic validation succeeds."""
    body = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("ascii")
    chunks: list[bytes] = [b"%PDF-1.4\n"]
    offsets: list[int] = [0]

    def add_obj(payload: bytes) -> None:
        offsets.append(sum(len(c) for c in chunks))
        chunks.append(payload)

    add_obj(b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n")
    add_obj(b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n")
    add_obj(
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n"
    )
    add_obj(
        f"4 0 obj << /Length {len(body)} >> stream\n".encode("ascii")
        + body
        + b"\nendstream endobj\n"
    )
    add_obj(b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n")
    xref_pos = sum(len(c) for c in chunks)
    xref = [f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii")]
    for off in offsets[1:]:
        xref.append(f"{off:010d} 00000 n \n".encode("ascii"))
    chunks.extend(xref)
    chunks.append(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return b"".join(chunks)


def _write_us_master(catalog_dir: Path) -> SecurityMasterStore:
    sm_dir = catalog_dir / "security_master"
    sm_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": "1.0",
        "market": "US",
        "records": [
            {
                "schema_version": "1.0",
                "market": "US",
                "security_id": "GOOG",
                "ticker": "GOOG",
                "canonical_name": "Alphabet Inc.",
                "aliases": ["Alphabet", "Alphabet Inc Class C Capital Stock"],
                "exchange": "NASDAQ",
                "identifiers": {"cik": "0001652044"},
                "active": True,
                "source_name": "sec_nasdaq",
                "source_record_id": "0001652044",
                "source_url": "https://www.sec.gov/files/company_tickers.json",
            },
            {
                "schema_version": "1.0",
                "market": "US",
                "security_id": "GOOGL",
                "ticker": "GOOGL",
                "canonical_name": "Alphabet Inc.",
                "aliases": ["Alphabet", "Alphabet Inc Class A Common Stock"],
                "exchange": "NASDAQ",
                "identifiers": {"cik": "0001652044"},
                "active": True,
                "source_name": "sec_nasdaq",
                "source_record_id": "0001652044",
                "source_url": "https://www.sec.gov/files/company_tickers.json",
            },
            {
                "schema_version": "1.0",
                "market": "US",
                "security_id": "MSFT",
                "ticker": "MSFT",
                "canonical_name": "Microsoft Corporation",
                "aliases": ["Microsoft"],
                "exchange": "NASDAQ",
                "identifiers": {"cik": "0000789019"},
                "active": True,
                "source_name": "sec_nasdaq",
                "source_record_id": "0000789019",
                "source_url": "https://www.sec.gov/files/company_tickers.json",
            },
        ],
    }
    (sm_dir / "us.json").write_text(json.dumps(payload), encoding="utf-8")
    return SecurityMasterStore(sm_dir)


@pytest.fixture()
def isolated_catalog(tmp_path: Path) -> SourceCatalog:
    companies = tmp_path / "companies"
    companies.mkdir()
    catalog_dir = tmp_path / "catalog"
    catalog_dir.mkdir()
    _write_us_master(catalog_dir)
    config = CatalogConfig(
        project_root=tmp_path,
        catalog_dir=catalog_dir,
        roots=(RootSpec("company_raw", companies, "company_raw", adapter_id="company_raw_v1"),),
    )
    catalog = SourceCatalog(config)
    _ = catalog.store
    yield catalog
    catalog.close()


class _StubProviderAdapter(DownloadAdapter):
    name = "stub-provider"
    version = "1.0.0"
    markets = ("US",)

    def __init__(self, *, payload: bytes, candidate: DownloadCandidate) -> None:
        self.payload = payload
        self.candidate = candidate
        self.discovers = 0
        self.fetches = 0

    def discover(self, request: SourceRequest) -> list[DownloadCandidate]:
        self.discovers += 1
        return [self.candidate]

    def fetch(self, candidate: DownloadCandidate, staging_directory: Path) -> DownloadReceipt:
        self.fetches += 1
        staging_directory.mkdir(parents=True, exist_ok=True)
        path = staging_directory / "filing.pdf"
        path.write_bytes(self.payload)
        return DownloadReceipt(
            schema_version="1.0",
            candidate_id=candidate.candidate_id,
            provider=candidate.provider,
            provider_document_id=candidate.provider_document_id,
            source_url=candidate.source_url,
            staged_path=str(path),
            content_sha256=hashlib.sha256(self.payload).hexdigest(),
            byte_size=len(self.payload),
            mime_type="application/pdf",
            http_status=200,
            retrieved_at="2026-11-01T00:00:00Z",
            adapter_name=self.name,
            adapter_version="1.0.0",
        )


def test_fix_cwp_01_same_market_same_cik_dual_class_equivalence(isolated_catalog: SourceCatalog) -> None:
    store = SecurityMasterStore(isolated_catalog.config.catalog_dir / "security_master")
    assert store.same_market_issuer_equivalent("US", "GOOGL", "GOOG") is True
    assert store.same_market_issuer_equivalent("US", "GOOG", "GOOGL") is True
    assert store.same_market_issuer_equivalent("US", "GOOGL", "MSFT") is False
    assert store.same_market_issuer_equivalent("CN", "002372", "002003") is False
    assert store.same_market_issuer_equivalent("US", "GOOGL", "UNKNOWN") is False

    pdf_bytes = _minimal_pdf("Alphabet Inc. Form 10-Q Q3 2026")
    cand_goog = DownloadCandidate(
        schema_version="1.0",
        candidate_id="sec:0001652044-26-000084",
        provider="sec",
        provider_document_id="0001652044-26-000084",
        market="US",
        entity="Alphabet Inc.",
        security_id="GOOG",
        title="Alphabet Inc. 10-Q Q3 2026",
        source_url="https://www.sec.gov/Archives/edgar/data/1652044/000165204426000084/goog-20260930.pdf",
        document_kind="quarterly_report",
        filing_date="2026-10-29",
        fiscal_year=2026,
        fiscal_period="Q3",
        form_type="10-Q",
        language="en",
    )
    req_goog = SourceRequest(
        schema_version="1.0",
        entity="Alphabet Inc.",
        document_kind="quarterly_report",
        as_of_date="2026-12-31",
        market="US",
        security_id="GOOG",
        fiscal_year=2026,
        fiscal_period="Q3",
        allow_download=True,
    )
    req_googl = replace(req_goog, security_id="GOOGL")
    req_msft = replace(req_goog, entity="Microsoft Corporation", security_id="MSFT")

    # candidate_scope_problem accepts GOOG candidate for GOOGL request via same-CIK check,
    # while still failing closed for MSFT.
    assert (
        candidate_scope_problem(
            req_googl,
            cand_goog,
            same_market_issuer_equivalent=store.same_market_issuer_equivalent,
        )
        is None
    )
    assert (
        candidate_scope_problem(
            replace(req_goog, security_id="MSFT"),
            cand_goog,
            same_market_issuer_equivalent=store.same_market_issuer_equivalent,
        )
        == "security_id"
    )

    # Commit once under GOOG.
    writer = CanonicalSourceWriter(isolated_catalog)
    adapter = _StubProviderAdapter(payload=pdf_bytes, candidate=cand_goog)
    receipt = adapter.fetch(cand_goog, writer.staging_root / "s1")
    writer.import_staged(req_goog, cand_goog, receipt)

    # Querying under GOOGL reuses GOOG's exact filing without conflict or re-download.
    res_googl, verified = SourceResolver(isolated_catalog).resolve_for_acquisition(req_googl)
    assert res_googl.status in {ResolutionStatus.REUSED_EXACT, ResolutionStatus.REUSED_EQUIVALENT}
    assert len(res_googl.matches) == 1
    assert verified is not None

    # Querying under MSFT must still NOT match Alphabet's filing.
    res_msft, _ = SourceResolver(isolated_catalog).resolve_for_acquisition(req_msft)
    assert res_msft.status is ResolutionStatus.MISSING
    assert not res_msft.matches

    # Re-importing the exact same bytes under GOOGL does not raise canonical_scope_conflict:security_id.
    cand_googl = replace(cand_goog, security_id="GOOGL")
    receipt2 = adapter.fetch(cand_googl, writer.staging_root / "s2")
    dedup = writer.import_staged(req_googl, cand_googl, receipt2)
    assert dedup.status.value == "deduplicated_after_download"

    # Re-importing those bytes under a different CIK (MSFT) MUST still fail closed.
    cand_msft = replace(cand_goog, security_id="MSFT", entity="Alphabet Inc.")
    receipt3 = adapter.fetch(cand_msft, writer.staging_root / "s3")
    with pytest.raises(CanonicalImportError, match="canonical_scope_conflict:security_id"):
        writer.import_staged(replace(req_goog, security_id="MSFT"), cand_msft, receipt3)


def test_fix_cwp_02_legacy_undated_source_hydrates_on_allow_download_and_stays_strict_on_reuse_only(
    isolated_catalog: SourceCatalog,
) -> None:
    pdf_bytes = _minimal_pdf("Alphabet Inc. Form 10-K FY2025")
    sha = hashlib.sha256(pdf_bytes).hexdigest()

    # Place a bare legacy file on disk (minimal sidecar: no filing_date, no source_url, no provider).
    legacy_dir = isolated_catalog.config.roots[0].path / "Alphabet Inc" / "raw" / "financial_reports"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    legacy_pdf = legacy_dir / "Alphabet_2025_10K.pdf"
    legacy_pdf.write_bytes(pdf_bytes)
    legacy_pdf.with_name(legacy_pdf.name + ".source.json").write_text(
        json.dumps({"market": "US", "security_id": "GOOGL", "source_title": "Alphabet 2025 10-K"}),
        encoding="utf-8",
    )
    isolated_catalog.scan()

    source_id = f"urn:company-wiki:source:sha256:{sha}"
    document_id = f"urn:company-wiki:document:sha256:{sha}"
    ref = SourceRef(document_id, source_id, sha, len(pdf_bytes), "application/pdf")
    # Record bare cover-extracted facts with NO provider / NO provider_document_id / NO filing_date.
    facts: dict[str, Any] = {
        "entity": "Alphabet Inc.",
        "market": "US",
        "security_id": "GOOGL",
        "document_kind": "annual_report",
        "fiscal_year": 2025,
        "fiscal_period": "FY",
        "published_date": None,
        "filing_date": None,
        "source_url": None,
        "provider": None,
        "provider_document_id": None,
    }
    evidence = {
        k: {
            "locator": f"pdf:page:1:{k}",
            "value": v,
            "content_sha256": sha,
            "extraction_method": "legacy-cover/1",
        }
        for k, v in facts.items()
    }
    isolated_catalog.record_source_facts(ref=ref, facts=facts, evidence=evidence)

    cand = DownloadCandidate(
        schema_version="1.0",
        candidate_id="sec:0001652044-26-000018",
        provider="sec",
        provider_document_id="0001652044-26-000018",
        market="US",
        entity="Alphabet Inc.",
        security_id="GOOGL",
        title="Alphabet Inc. 10-K FY2025",
        source_url="https://www.sec.gov/Archives/edgar/data/1652044/000165204426000018/goog-20251231.pdf",
        document_kind="annual_report",
        filing_date="2026-02-05",
        fiscal_year=2025,
        fiscal_period="FY",
        form_type="10-K",
        language="en",
    )
    adapter = _StubProviderAdapter(payload=pdf_bytes, candidate=cand)
    registry = AdapterRegistry(cn=adapter, hk=adapter, us=adapter)
    coordinator = AcquisitionCoordinator(
        catalog=isolated_catalog,
        adapters=registry,
        staging_root=isolated_catalog.config.catalog_dir / "staging",
    )
    svc = SourceAcquisitionService(
        coordinator=coordinator,
        writer=CanonicalSourceWriter(isolated_catalog),
        journal=AcquisitionJournal(isolated_catalog.config.catalog_dir),
    )

    # 1. Historical as_of (< today) with allow_download=False stays fail-closed AMBIGUOUS, 0 fetches.
    req_reuse = SourceRequest(
        schema_version="1.0",
        entity="Alphabet Inc.",
        document_kind="annual_report",
        as_of_date="2026-06-30",
        market="US",
        security_id="GOOGL",
        fiscal_year=2025,
        allow_download=False,
    )
    res_reuse = svc.ensure(req_reuse)
    assert res_reuse.status.value == "ambiguous"
    assert res_reuse.acquisition.reason == "unique_match_published_date_unknown"
    assert adapter.fetches == 0

    # 2. Same request with allow_download=True hydrates via provider -> DEDUPLICATED (no duplicate file!).
    req_fetch = replace(req_reuse, allow_download=True)
    res_fetch = svc.ensure(req_fetch)
    assert res_fetch.status.value == "deduplicated"
    assert adapter.fetches == 1
    assert len(res_fetch.resolution.matches) == 1
    assert res_fetch.resolution.matches[0].published_date == "2026-02-05"
    assert res_fetch.resolution.matches[0].https_url == cand.source_url

    # 3. Subsequent reuse_only call now succeeds offline with hydrated published_date & url!
    res_after = svc.ensure(req_reuse)
    assert res_after.status.value == "reused"
    assert adapter.fetches == 1
    assert res_after.resolution.matches[0].published_date == "2026-02-05"
    assert res_after.resolution.matches[0].https_url == cand.source_url


def test_fix_cwp_02_stage_for_ensure_hydrates_undated_match_in_latest_as_of_mode(
    isolated_catalog: SourceCatalog,
) -> None:
    """Reproduces the 2027-01-01 latest_as_of deadlock when stage_for_ensure sees an undated local copy."""
    pdf_bytes = _minimal_pdf("Alphabet Inc. Form 10-Q Q2 2026")
    sha = hashlib.sha256(pdf_bytes).hexdigest()

    legacy_dir = isolated_catalog.config.roots[0].path / "Alphabet Inc" / "raw" / "financial_reports"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    legacy_pdf = legacy_dir / "Alphabet_2026_Q2_10Q.pdf"
    legacy_pdf.write_bytes(pdf_bytes)
    legacy_pdf.with_name(legacy_pdf.name + ".source.json").write_text(
        json.dumps({"market": "US", "security_id": "GOOGL", "source_title": "Alphabet 2026 Q2 10-Q"}),
        encoding="utf-8",
    )
    isolated_catalog.scan()

    source_id = f"urn:company-wiki:source:sha256:{sha}"
    document_id = f"urn:company-wiki:document:sha256:{sha}"
    ref = SourceRef(document_id, source_id, sha, len(pdf_bytes), "application/pdf")
    facts: dict[str, Any] = {
        "entity": "Alphabet Inc.",
        "market": "US",
        "security_id": "GOOGL",
        "document_kind": "quarterly_report",
        "fiscal_year": 2026,
        "fiscal_period": "Q2",
        "published_date": None,
        "filing_date": None,
        "source_url": None,
        "provider": None,
        "provider_document_id": None,
    }
    evidence = {
        k: {
            "locator": f"pdf:page:1:{k}",
            "value": v,
            "content_sha256": sha,
            "extraction_method": "legacy-cover/1",
        }
        for k, v in facts.items()
    }
    isolated_catalog.record_source_facts(ref=ref, facts=facts, evidence=evidence)

    cand = DownloadCandidate(
        schema_version="1.0",
        candidate_id="sec:0001652044-26-000055",
        provider="sec",
        provider_document_id="0001652044-26-000055",
        market="US",
        entity="Alphabet Inc.",
        security_id="GOOGL",
        title="Alphabet Inc. 10-Q Q2 2026",
        source_url="https://www.sec.gov/Archives/edgar/data/1652044/000165204426000055/goog-20260630.pdf",
        document_kind="quarterly_report",
        filing_date="2026-07-28",
        fiscal_year=2026,
        fiscal_period="Q2",
        form_type="10-Q",
        language="en",
    )
    adapter = _StubProviderAdapter(payload=pdf_bytes, candidate=cand)
    coordinator = AcquisitionCoordinator(
        catalog=isolated_catalog,
        adapters=AdapterRegistry(cn=adapter, hk=adapter, us=adapter),
        staging_root=isolated_catalog.config.catalog_dir / "staging",
    )
    svc = SourceAcquisitionService(
        coordinator=coordinator,
        writer=CanonicalSourceWriter(isolated_catalog),
        journal=AcquisitionJournal(isolated_catalog.config.catalog_dir),
    )

    req_latest = SourceRequest(
        schema_version="1.0",
        mode="latest_as_of",
        entity="Alphabet Inc.",
        document_kind="quarterly_report",
        as_of_date="2026-12-31",
        market="US",
        security_id="GOOGL",
        allow_download=True,
    )
    res = svc.ensure(req_latest)
    assert res.status.value == "deduplicated"
    assert len(res.resolution.matches) == 1
    assert res.resolution.matches[0].published_date == "2026-07-28"
    assert res.resolution.matches[0].https_url == cand.source_url


def test_fix_cwp_03_scoped_identity_link_lock_does_not_block_company_imports(
    isolated_catalog: SourceCatalog,
) -> None:
    catalog_dir = isolated_catalog.config.catalog_dir
    with isolated_catalog.operation_lock(
        operation="source-identity-link",
        scope_key="source-identity-link",
    ):
        assert not (catalog_dir / "operation.lock").exists()
        with CatalogOperationLock(
            catalog_dir,
            operation="canonical_import",
            scope_key="company:US:AMZN",
            wait_timeout_seconds=0.0,
        ):
            assert not (catalog_dir / "operation.lock").exists()
