"""Contract & regression tests for the 6 live background-download fixes + native prospectus wiring.

Covers:
- Fix 1: Silence PyMuPDF C-level stdout error/warning pollution while keeping NativePdfError intact.
- Fix 2: Guard Windows illegal filename chars (*ST company names) in CompanyRawAdapter and probe sanitized dirs.
- Fix 3: Backfill empty provenance fields on deduplicated legacy originals + commit non-periodic prospectus.
- Fix 4: Narrow pinned provider_document_id when adapter returns sibling announcements from the same period.
- Fix 5: Unblock pinned official downloads from publication_date_unknown / unrelated legacy local metadata gaps
  while keeping PIT read-only queries, ambiguity, publication_after_as_of, same-accession conflicts, and
  tampering/corrupt blocks 100% fail-closed.
- Fix 6: Native prospectus support across DownloadCandidate, JsonCommandAdapter, AcquisitionCoordinator,
  dayu_sdk_bridge (US/HK honest empty []), IncrementalDiscoveryService, and --source-ref-v2 projection.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pymupdf as fitz
import pytest

from company_wiki.parser_adapters import (
    NativePdfError,
    read_native_pdf_pages,
    read_native_pdf_prefix,
    silence_pymupdf_diagnostics,
    validate_native_pdf,
)
from company_wiki.source_catalog import (
    AcquisitionCoordinator,
    AcquisitionError,
    AcquisitionJournal,
    AdapterRegistry,
    CanonicalImportError,
    CanonicalImportStatus,
    CanonicalSourceWriter,
    CatalogConfig,
    DownloadCandidate,
    DownloadReceipt,
    RootSpec,
    SourceAcquisitionService,
    SourceCatalog,
    SourceEnsureStatus,
    SourceReadError,
    SourceRequest,
    SourceVersionReader,
)
from company_wiki.source_catalog.acquisition import DiscoveryPage
from company_wiki.source_catalog.adapter_process import AdapterProcessError, JsonCommandAdapter
from company_wiki.source_catalog.adapters.company_raw import CompanyRawAdapter
from company_wiki.source_catalog.assertion_service import get_verified_assertion
from company_wiki.source_catalog.canonical_scope import qualified_source_scope
from company_wiki.source_catalog.dayu_sdk_bridge import DayuBridgeError, discover_hk, discover_sec
from company_wiki.source_catalog.gap_plan import build_gap_plan
from company_wiki.source_catalog.incremental_discovery import (
    COVERAGE_COMPLETE,
    INCREMENTAL_DISCOVERY_REQUEST_SCHEMA,
    IncrementalDiscoveryRequest,
    IncrementalDiscoveryService,
)
from company_wiki.source_catalog.local_reconcile import prepare_local_source
from company_wiki.source_catalog.security_identity import SecurityMasterStore, SecurityRecord
from company_wiki.source_catalog.source_operation import project_operation_result
from company_wiki.source_catalog.store import retire_document


REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_pdf_bytes(text: str) -> bytes:
    with fitz.open() as pdf:
        pdf.new_page().insert_text((36, 48), text)
        return pdf.tobytes(no_new_id=True)


def _make_cn_pdf_bytes(text: str) -> bytes:
    with fitz.open() as pdf:
        pdf.new_page().insert_text((40, 50), text, fontname="china-s", fontsize=11)
        return pdf.tobytes(no_new_id=True)


def _make_catalog(
    tmp_path: Path,
    *,
    entity: str = "示例公司",
    market: str = "CN",
    security_id: str = "688012",
    exchange: str = "SSE",
) -> SourceCatalog:
    companies = tmp_path / "companies"
    companies.mkdir(exist_ok=True)
    catalog = SourceCatalog(
        CatalogConfig(
            project_root=tmp_path,
            catalog_dir=tmp_path / ".source_catalog",
            roots=(
                RootSpec(
                    "company_raw",
                    companies,
                    "company_raw",
                    priority=10,
                    adapter_id="company_raw_v1",
                ),
            ),
        )
    )
    catalog.scan()
    master = SecurityMasterStore(catalog.config.catalog_dir / "security_master")
    master.write_market(
        market,
        (
            SecurityRecord(
                canonical_name=entity,
                market=market,
                exchange=exchange,
                ticker=security_id,
                security_id=security_id,
                aliases=(),
                active=True,
                source_name="official",
                source_url="https://official.example/securities",
                source_record_id=f"issuer-{security_id}",
                identifiers={},
            ),
        ),
        retrieved_at="2026-12-01T00:00:00Z",
        sources=("official",),
    )
    return catalog


def _seed_doc(
    catalog: SourceCatalog,
    *,
    company_dir: str,
    filename: str,
    body: bytes,
    sidecar: dict | None = None,
    facts: dict | None = None,
):
    folder = catalog.config.roots[0].path / company_dir
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / filename
    path.write_bytes(body)
    if sidecar is not None:
        path.with_name(filename + ".source.json").write_text(
            json.dumps(sidecar, ensure_ascii=False), encoding="utf-8"
        )
    catalog.scan()
    sha = hashlib.sha256(body).hexdigest()
    doc_id = f"urn:company-wiki:document:sha256:{sha}"
    row = catalog.reader.exact_source_version(doc_id)
    assert row is not None
    ref = SourceVersionReader(catalog).query_ref(doc_id, row["source_id"], sha)
    if facts is not None:
        evidence = {
            key: {"locator": f"fixture:/{key}", "value": value}
            for key, value in facts.items()
        }
        catalog.record_source_facts(ref=ref, facts=facts, evidence=evidence)
    return ref, path


class _StaticAdapter:
    name = "bg-fix-fixture"
    version = "1.0.0"
    supports_acquisition_budget = True

    def __init__(self, candidates: tuple[DownloadCandidate, ...], *, payload: bytes | None = None) -> None:
        self._candidates = candidates
        self._payload = payload or _make_pdf_bytes("Verified official CNINFO filing")
        self.discover_calls = 0
        self.fetch_calls = 0

    def discover(self, request: SourceRequest) -> tuple[DownloadCandidate, ...]:
        self.discover_calls += 1
        return self._candidates

    def discover_bounded(self, request: SourceRequest, budget) -> tuple[DownloadCandidate, ...]:
        budget.ensure_open()
        return self.discover(request)

    def discover_page(self, request: SourceRequest, *, since_date: str | None = None) -> DiscoveryPage:
        self.discover_calls += 1
        return DiscoveryPage(
            candidates=self._candidates,
            coverage="complete",
            covered_from=since_date or "2019-01-01",
            covered_to=request.as_of_date,
        )

    def discover_page_bounded(
        self, request: SourceRequest, budget, *, since_date: str | None = None
    ) -> DiscoveryPage:
        budget.ensure_open()
        return self.discover_page(request, since_date=since_date)

    def fetch(self, candidate: DownloadCandidate, staging_dir: Path) -> DownloadReceipt:
        self.fetch_calls += 1
        staging_dir.mkdir(parents=True, exist_ok=True)
        staged = staging_dir / "official.pdf"
        staged.write_bytes(self._payload)
        return DownloadReceipt(
            candidate_id=candidate.candidate_id,
            provider=candidate.provider,
            provider_document_id=candidate.provider_document_id,
            source_url=candidate.source_url,
            staged_path=str(staged),
            content_sha256=hashlib.sha256(self._payload).hexdigest(),
            byte_size=len(self._payload),
            mime_type="application/pdf",
            retrieved_at="2026-12-13T00:00:00Z",
            http_status=200,
            adapter_name=self.name,
            adapter_version=self.version,
        )

    def fetch_bounded(self, candidate: DownloadCandidate, staging_dir: Path, budget) -> DownloadReceipt:
        budget.ensure_open()
        receipt = self.fetch(candidate, staging_dir)
        budget.consume_response_bytes(receipt.byte_size)
        return receipt


def _service(catalog: SourceCatalog, adapter: _StaticAdapter) -> SourceAcquisitionService:
    staging_root = catalog.config.catalog_dir / "staging"
    return SourceAcquisitionService(
        coordinator=AcquisitionCoordinator(
            catalog=catalog,
            adapters=AdapterRegistry(cn=adapter, hk=adapter, us=adapter),
            staging_root=staging_root,
        ),
        writer=CanonicalSourceWriter(catalog, staging_root=staging_root),
        journal=AcquisitionJournal(catalog.config.catalog_dir),
    )


# ---------------------------------------------------------------------------
# Fix 1: Silence PyMuPDF C-level stdout pollution
# ---------------------------------------------------------------------------


def test_fix1_pymupdf_stdout_pollution_is_silenced_across_pdf_ports(tmp_path) -> None:
    """A PDF missing its default OCG Layer config must not pollute JSON CLI stdout."""
    script = """
import json
from pathlib import Path
import pymupdf
from company_wiki.parser_adapters import (
    read_native_pdf_pages,
    read_native_pdf_prefix,
    validate_native_pdf,
)
from company_wiki.source_catalog import narrative_evidence
from company_wiki.source_catalog.normalizer import normalize_source_file
from company_wiki.source_contract import (
    ImmutableStatus,
    SOURCE_MANIFEST_SCHEMA_VERSION,
    SourceManifest,
    SourceType,
    source_id_for_sha256,
)
import hashlib

with pymupdf.open() as d:
    page = d.new_page()
    ocg = d.add_ocg("Layer1")
    page.insert_text((72, 72), "CNINFO annual report text", oc=ocg)
    raw = d.tobytes()
# Strip the default layer config dict key so MuPDF emits
# 'MuPDF error: format error: No default Layer config' unless silenced.
broken_ocg = (
    raw.replace(b"/D<<", b"/X<<")
    .replace(b"/D <<", b"/X <<")
    .replace(b"/D\\n", b"/X\\n")
    .replace(b"/D ", b"/X ")
)
validate_native_pdf(broken_ocg)
prefix = read_native_pdf_prefix(broken_ocg, max_pages=1, max_chars_per_page=100, checkpoint=lambda: None)
pages = read_native_pdf_pages(broken_ocg, max_pages=2, max_text_characters=1000)
fitz_mod = narrative_evidence._fitz_module()
with fitz_mod.open(stream=broken_ocg, filetype="pdf") as reopened:
    text = reopened[0].get_text("text").strip()
pdf_path = Path("broken_ocg.pdf")
pdf_path.write_bytes(broken_ocg)
digest = hashlib.sha256(broken_ocg).hexdigest()
manifest = SourceManifest(
    schema_version=SOURCE_MANIFEST_SCHEMA_VERSION,
    source_id=source_id_for_sha256(digest),
    entity_ids=("Acme",),
    original_path="broken_ocg.pdf",
    content_sha256=digest,
    source_type=SourceType.REGULATORY_FILING,
    published_date="2026-03-20",
    retrieved_at="2026-12-13T00:00:00Z",
    collector_name="fixture",
    collector_version="1.0.0",
    mime_type="application/pdf",
    byte_size=len(broken_ocg),
    immutable_status=ImmutableStatus.VERIFIED,
)
normalized = normalize_source_file(pdf_path, manifest)
print(json.dumps({
    "ok": True,
    "prefix": prefix[0].strip(),
    "pages": pages[0].strip(),
    "text": text,
    "normalized_status": normalized.status,
}))
"""
    env = {
        **os.environ,
        "PYTHONPATH": str(REPO_ROOT / "src"),
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    proc = subprocess.run(
        [sys.executable, "-B", "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "MuPDF error" not in proc.stdout
    assert "MuPDF warning" not in proc.stdout
    parsed = json.loads(proc.stdout)
    assert parsed["ok"] is True
    assert parsed["normalized_status"] == "completed"
    assert "CNINFO annual report text" in parsed["text"]


def test_fix1_corrupt_pdf_still_raises_native_pdf_error_and_stub_module_is_safe() -> None:
    silence_pymupdf_diagnostics(SimpleNamespace())
    with pytest.raises(NativePdfError):
        validate_native_pdf(b"%PDF-1.4\n%%EOF")
    with pytest.raises(NativePdfError):
        read_native_pdf_prefix(b"not a pdf", max_pages=1, max_chars_per_page=100, checkpoint=lambda: None)
    with pytest.raises(NativePdfError):
        read_native_pdf_pages(b"not a pdf", max_pages=1, max_text_characters=100)


# ---------------------------------------------------------------------------
# Fix 2: Guard Windows illegal filename chars (*ST company names) in CompanyRawAdapter
# ---------------------------------------------------------------------------


def test_fix2_company_raw_skips_windows_invalid_chars_and_discovers_sanitized_dir(tmp_path) -> None:
    root = tmp_path / "companies"
    sanitized_dir = root / "_ST天宜" / "raw" / "financial_reports" / "annual"
    sanitized_dir.mkdir(parents=True)
    pdf = sanitized_dir / "annual.pdf"
    pdf.write_bytes(_make_pdf_bytes("ST Tianyi annual report"))

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.pdf").write_bytes(b"%PDF-1.4 secret")

    probed: list[Path] = []

    def is_local(path: Path, *, directory: bool) -> bool:
        probed.append(path)
        # Simulate strict Windows WinError 123 if an invalid filename ever slips through.
        if any(ch in path.name for ch in '<>:"|?*'):
            raise OSError(22, "Invalid filename syntax")
        if path.is_symlink():
            return False
        return path.is_dir() if directory else path.is_file()

    adapter = CompanyRawAdapter()
    found = adapter.discover_issuer_paths(
        root,
        names=("*ST天宜", "*ST东珠", "../outside", "a/b", "688033"),
        security_ids=("688033",),
        is_local=is_local,
        metadata_reader=lambda _p: {},
        observe_group=lambda: None,
        observe_entry=lambda: None,
    )
    assert found == {"_ST天宜/raw/financial_reports/annual/annual.pdf"}
    assert all("*" not in p.name for p in probed)
    assert all("outside" not in p.name for p in probed)


def test_fix2_company_raw_catches_oserror_from_is_local_without_breaking_sibling_discovery(tmp_path) -> None:
    root = tmp_path / "companies"
    valid_dir = root / "688033" / "raw"
    valid_dir.mkdir(parents=True)
    (valid_dir / "report.pdf").write_bytes(b"%PDF-1.4 ok")

    def flaky_is_local(path: Path, *, directory: bool) -> bool:
        if path.name == "BadOsPath":
            raise OSError(123, "The filename, directory name, or volume label syntax is incorrect")
        return path.is_dir() if directory else path.is_file()

    found = CompanyRawAdapter().discover_issuer_paths(
        root,
        names=("BadOsPath", "688033"),
        security_ids=("688033",),
        is_local=flaky_is_local,
        metadata_reader=lambda _p: {},
        observe_group=lambda: None,
        observe_entry=lambda: None,
    )
    assert found == {"688033/raw/report.pdf"}


def test_fix2_st_company_end_to_end_prepare_local_does_not_crash_winerror_123(tmp_path) -> None:
    catalog = _make_catalog(tmp_path, entity="*ST天宜", market="CN", security_id="688033")
    try:
        req = SourceRequest(
            entity="*ST天宜",
            market="CN",
            security_id="688033",
            document_kind="annual_report",
            fiscal_year=2025,
            fiscal_period="FY",
            as_of_date="2026-12-13",
            mode="exact",
            allow_download=True,
        )
        prepared = prepare_local_source(catalog, req)
        assert prepared["status"] == "not_found"
        assert prepared["blocks_download"] is False
    finally:
        catalog.close()


# ---------------------------------------------------------------------------
# Fix 3: Provenance backfill on deduplicated legacy originals + prospectus commit
# ---------------------------------------------------------------------------


def test_fix3_dedup_legacy_original_backfills_empty_provenance_for_pinned_resolution(tmp_path) -> None:
    """Reproduces the 688012 failure: prior assertion had provider=None / provider_document_id=None."""
    catalog = _make_catalog(tmp_path, entity="中微公司", market="CN", security_id="688012")
    try:
        payload = _make_pdf_bytes("中微公司\n证券代码：688012\n2025年年度报告")
        ref, legacy_path = _seed_doc(
            catalog,
            company_dir="中微公司",
            filename="legacy_2025_annual.pdf",
            body=payload,
            facts={
                "entity": "中微公司",
                "market": "CN",
                "security_id": "688012",
                "document_kind": "annual_report",
                "fiscal_year": 2025,
                "fiscal_period": "FY",
                "title": "既有本地年报标题",
                "published_date": None,
                "filing_date": None,
                "provider": None,
                "provider_document_id": None,
                "source_url": None,
                "form_type": None,
                "language": None,
            },
        )
        candidate = DownloadCandidate(
            candidate_id="cninfo:1225-688012",
            provider="cninfo",
            provider_document_id="1225-688012",
            market="CN",
            entity="中微公司",
            title="中微公司2025年年度报告",
            source_url="https://static.cninfo.com.cn/finalpage/2026-03-28/1225-688012.pdf",
            document_kind="annual_report",
            form_type="annual_report",
            filing_date="2026-03-28",
            fiscal_year=2025,
            fiscal_period="FY",
            language="zh-CN",
            security_id="688012",
        )
        adapter = _StaticAdapter((candidate,), payload=payload)
        svc = _service(catalog, adapter)
        req = SourceRequest(
            entity="中微公司",
            market="CN",
            security_id="688012",
            document_kind="annual_report",
            fiscal_year=2025,
            fiscal_period="FY",
            provider="cninfo",
            provider_document_id="1225-688012",
            as_of_date="2026-12-12",
            mode="exact",
            allow_download=True,
        )
        first = svc.ensure(req)
        assert first.status is SourceEnsureStatus.DEDUPLICATED, first.to_dict()
        assert first.canonical_import is not None
        assert first.canonical_import.status is CanonicalImportStatus.DEDUPLICATED_AFTER_DOWNLOAD
        assert first.canonical_import.source_ref.content_sha256 == ref.content_sha256
        assert len(first.resolution.matches) == 1
        assert first.resolution.matches[0].provider == "cninfo"
        assert first.resolution.matches[0].provider_document_id == "1225-688012"
        assert first.resolution.matches[0].published_date == "2026-03-28"

        described = SourceVersionReader(catalog).describe_version(ref)
        assert described["provider"] == "cninfo"
        assert described["provider_document_id"] == "1225-688012"
        assert described["source_url"] == candidate.source_url
        assert described["form_type"] == "annual_report"
        assert described["language"] == "zh-CN"
        assert described["published_date"] == "2026-03-28"
        # Prior non-empty title must remain untouched (no silent overwrite).
        assert described["title"] == "既有本地年报标题"
        assert legacy_path.read_bytes() == payload

        # Second ensure reuses directly with zero extra fetch!
        second = svc.ensure(req)
        assert second.status is SourceEnsureStatus.REUSED
        assert adapter.fetch_calls == 1
    finally:
        catalog.close()


def test_fix3_scope_conflict_and_prior_nonempty_provenance_remain_protected(tmp_path) -> None:
    catalog = _make_catalog(tmp_path, entity="中微公司", market="CN", security_id="688012")
    try:
        payload = _make_pdf_bytes("immutable report bytes")
        ref, _ = _seed_doc(
            catalog,
            company_dir="中微公司",
            filename="legacy.pdf",
            body=payload,
            facts={
                "entity": "中微公司",
                "market": "CN",
                "security_id": "688012",
                "document_kind": "annual_report",
                "fiscal_year": 2024,
                "fiscal_period": "FY",
                "provider": "cninfo",
                "provider_document_id": "orig-acc",
            },
        )
        writer = CanonicalSourceWriter(catalog)
        staging = writer.staging_root / "conflict.pdf"
        staging.parent.mkdir(parents=True, exist_ok=True)
        staging.write_bytes(payload)
        req_2025 = SourceRequest(
            entity="中微公司",
            market="CN",
            security_id="688012",
            document_kind="annual_report",
            fiscal_year=2025,
            fiscal_period="FY",
            as_of_date="2026-12-13",
            allow_download=True,
        )
        cand_2025 = DownloadCandidate(
            candidate_id="cninfo:new-acc",
            provider="cninfo",
            provider_document_id="new-acc",
            market="CN",
            entity="中微公司",
            title="Conflicting year",
            source_url="https://static.cninfo.com.cn/finalpage/2026/new.pdf",
            document_kind="annual_report",
            filing_date="2026-03-20",
            fiscal_year=2025,
            fiscal_period="FY",
            security_id="688012",
        )
        receipt = DownloadReceipt(
            candidate_id=cand_2025.candidate_id,
            provider=cand_2025.provider,
            provider_document_id=cand_2025.provider_document_id,
            source_url=cand_2025.source_url,
            staged_path=str(staging),
            content_sha256=ref.content_sha256,
            byte_size=len(payload),
            mime_type="application/pdf",
            retrieved_at="2026-12-13T00:00:00Z",
            http_status=200,
            adapter_name="fixture",
            adapter_version="1.0.0",
        )
        with pytest.raises(CanonicalImportError, match="canonical_scope_conflict:fiscal_year"):
            writer.import_staged(req_2025, cand_2025, receipt)
        assert SourceVersionReader(catalog).describe_version(ref)["provider_document_id"] == "orig-acc"
    finally:
        catalog.close()


# ---------------------------------------------------------------------------
# Fix 4: Narrow pinned provider_document_id among sibling announcements
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["exact", "latest_as_of"])
@pytest.mark.parametrize("target_doc_id", ["1225000001", "1225000002"])
def test_fix4_pinned_accession_narrows_sibling_announcements(tmp_path, mode, target_doc_id) -> None:
    catalog = _make_catalog(tmp_path, entity="示例公司", market="CN", security_id="688012")
    try:
        siblings = (
            DownloadCandidate(
                candidate_id="cninfo:1225000001",
                provider="cninfo",
                provider_document_id="1225000001",
                market="CN",
                entity="示例公司",
                title="示例公司2025年年度报告",
                source_url="https://static.cninfo.com.cn/finalpage/2026-03-20/1225000001.pdf",
                document_kind="annual_report",
                form_type="annual_report",
                filing_date="2026-03-20",
                fiscal_year=2025,
                fiscal_period="FY",
                language="zh-CN",
                security_id="688012",
            ),
            DownloadCandidate(
                candidate_id="cninfo:1225000002",
                provider="cninfo",
                provider_document_id="1225000002",
                market="CN",
                entity="示例公司",
                title="示例公司2025年年度报告（修订版）",
                source_url="https://static.cninfo.com.cn/finalpage/2026-04-10/1225000002.pdf",
                document_kind="annual_report",
                form_type="annual_report",
                filing_date="2026-04-10",
                fiscal_year=2025,
                fiscal_period="FY",
                language="zh-CN",
                amended=True,
                security_id="688012",
            ),
        )
        adapter = _StaticAdapter(siblings)
        svc = _service(catalog, adapter)
        req = SourceRequest(
            entity="示例公司",
            market="CN",
            security_id="688012",
            document_kind="annual_report",
            fiscal_year=None if mode == "latest_as_of" else 2025,
            fiscal_period=None if mode == "latest_as_of" else "FY",
            provider="CNINFO",
            provider_document_id=target_doc_id,
            as_of_date="2026-12-13",
            mode=mode,
            allow_download=True,
        )
        result = svc.ensure(req)
        assert result.status is SourceEnsureStatus.IMPORTED, result.to_dict()
        assert result.acquisition.candidate is not None
        assert result.acquisition.candidate.provider_document_id == target_doc_id
        assert result.resolution.matches[0].provider_document_id == target_doc_id
    finally:
        catalog.close()


@pytest.mark.parametrize("mode", ["exact", "latest_as_of"])
def test_fix4_wrong_only_accession_candidates_still_raise_acquisition_error(tmp_path, mode) -> None:
    catalog = _make_catalog(tmp_path, entity="示例公司", market="CN", security_id="688012")
    try:
        wrong_only = (
            DownloadCandidate(
                candidate_id="cninfo:wrong-1",
                provider="cninfo",
                provider_document_id="wrong-1",
                market="CN",
                entity="示例公司",
                title="Wrong 1",
                source_url="https://static.cninfo.com.cn/finalpage/2026-03-20/wrong1.pdf",
                document_kind="annual_report",
                filing_date="2026-03-20",
                fiscal_year=2025,
                fiscal_period="FY",
                security_id="688012",
            ),
            DownloadCandidate(
                candidate_id="cninfo:wrong-2",
                provider="cninfo",
                provider_document_id="wrong-2",
                market="CN",
                entity="示例公司",
                title="Wrong 2",
                source_url="https://static.cninfo.com.cn/finalpage/2026-04-10/wrong2.pdf",
                document_kind="annual_report",
                filing_date="2026-04-10",
                fiscal_year=2025,
                fiscal_period="FY",
                security_id="688012",
            ),
        )
        adapter = _StaticAdapter(wrong_only)
        coordinator = AcquisitionCoordinator(
            catalog=catalog,
            adapters=AdapterRegistry(cn=adapter, hk=adapter, us=adapter),
            staging_root=catalog.config.catalog_dir / "staging",
        )
        req = SourceRequest(
            entity="示例公司",
            market="CN",
            security_id="688012",
            document_kind="annual_report",
            fiscal_year=2025,
            fiscal_period="FY",
            provider="cninfo",
            provider_document_id="expected-999",
            as_of_date="2026-12-13",
            mode=mode,
            allow_download=True,
        )
        with pytest.raises(AcquisitionError, match="adapter candidate accession does not match request"):
            coordinator.select_for_ensure(req)
        assert adapter.fetch_calls == 0
    finally:
        catalog.close()


# ---------------------------------------------------------------------------
# Fix 5: Unblock pinned official downloads from publication_date_unknown / legacy noise
# ---------------------------------------------------------------------------


def test_fix5_pinned_official_download_passes_publication_date_unknown_and_legacy_noise(tmp_path) -> None:
    """Reproduces 603237 & 300413: midnight crossing (as_of < today) + undated legacy PDF + noise."""
    catalog = _make_catalog(tmp_path, entity="芒果超媒", market="CN", security_id="300413")
    try:
        yesterday = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
        # 1. Existing old 2024 annual report (trusted_scope_not_relevant).
        _seed_doc(
            catalog,
            company_dir="芒果超媒",
            filename="2024_annual.pdf",
            body=_make_pdf_bytes("芒果超媒\n证券代码：300413\n2024年年度报告"),
            facts={
                "entity": "芒果超媒",
                "market": "CN",
                "security_id": "300413",
                "document_kind": "annual_report",
                "fiscal_year": 2024,
                "fiscal_period": "FY",
                "published_date": "2025-04-15",
            },
        )
        # 2. Legacy undated 2025 annual report without provider_document_id (triggers publication_date_unknown).
        _seed_doc(
            catalog,
            company_dir="芒果超媒",
            filename="2025_annual_legacy.pdf",
            body=_make_pdf_bytes("芒果超媒\n证券代码：300413\n2025年年度报告"),
            facts={
                "entity": "芒果超媒",
                "market": "CN",
                "security_id": "300413",
                "document_kind": "annual_report",
                "fiscal_year": 2025,
                "fiscal_period": "FY",
                "published_date": None,
            },
        )
        # 3. Unrelated old-year brochure PDF without periodic cover (triggers local_metadata_incomplete).
        _seed_doc(
            catalog,
            company_dir="芒果超媒",
            filename="2023_summary_brochure.pdf",
            body=_make_pdf_bytes("芒果超媒 2023年年度报告摘要"),
            sidecar={
                "company_name": "芒果超媒",
                "market": "CN",
                "security_id": "300413",
                "document_kind": "annual_report",
                "fiscal_year": 2023,
            },
        )

        official = DownloadCandidate(
            candidate_id="cninfo:1225-300413",
            provider="cninfo",
            provider_document_id="1225-300413",
            market="CN",
            entity="芒果超媒",
            title="芒果超媒2025年年度报告",
            source_url="https://static.cninfo.com.cn/finalpage/2026-04-20/1225-300413.pdf",
            document_kind="annual_report",
            form_type="annual_report",
            filing_date="2026-04-20",
            fiscal_year=2025,
            fiscal_period="FY",
            language="zh-CN",
            security_id="300413",
        )
        adapter = _StaticAdapter((official,), payload=_make_pdf_bytes("芒果超媒\n证券代码：300413\n2025年年度报告\nOfficial"))
        svc = _service(catalog, adapter)
        pinned_req = SourceRequest(
            entity="芒果超媒",
            market="CN",
            security_id="300413",
            document_kind="annual_report",
            fiscal_year=2025,
            fiscal_period="FY",
            provider="cninfo",
            provider_document_id="1225-300413",
            as_of_date=yesterday,
            mode="exact",
            allow_download=True,
        )
        result = svc.ensure(pinned_req)
        assert result.status is SourceEnsureStatus.IMPORTED, result.to_dict()
        assert result.resolution.matches[0].provider_document_id == "1225-300413"
        assert adapter.fetch_calls == 1

        # Read-only historical PIT query (allow_download=False) for an unpinned missing target stays blocked.
        readonly = replace(pinned_req, provider_document_id="other-missing", allow_download=False)
        ro_result = svc.ensure(readonly)
        assert ro_result.status is SourceEnsureStatus.MISSING
        assert adapter.fetch_calls == 1
    finally:
        catalog.close()


def test_fix5_pinned_official_download_gates_bse_old_period_conflict_and_keeps_hard_blocks(tmp_path) -> None:
    """Old-period BSE primary_issuer_conflict + publication_date_unknown pass; hard blocks fail closed."""
    catalog = _make_catalog(tmp_path, entity="北交所样本", market="CN", security_id="920808", exchange="BSE")
    try:
        old_bse_ref, _ = _seed_doc(
            catalog,
            company_dir="北交所样本",
            filename="2023_annual.pdf",
            body=_make_pdf_bytes("北交所样本\n证券代码：872808\n2023年年度报告"),
            sidecar={
                "company_name": "北交所样本",
                "market": "CN",
                "security_id": "920808",
                "document_kind": "annual_report",
                "fiscal_year": 2023,
                "fiscal_period": "FY",
            },
        )
        same_year_ref, _ = _seed_doc(
            catalog,
            company_dir="北交所样本",
            filename="2025_annual.pdf",
            body=_make_pdf_bytes("北交所样本\n证券代码：920808\n2025年年度报告"),
            sidecar={
                "company_name": "北交所样本",
                "market": "CN",
                "security_id": "920808",
                "document_kind": "annual_report",
                "fiscal_year": 2025,
                "fiscal_period": "FY",
            },
        )
        same_accession_ref, _ = _seed_doc(
            catalog,
            company_dir="北交所样本",
            filename="2025_same_acc.pdf",
            body=_make_pdf_bytes("北交所样本 same accession"),
            sidecar={
                "company_name": "北交所样本",
                "market": "CN",
                "security_id": "920808",
                "document_kind": "annual_report",
                "fiscal_year": 2025,
                "fiscal_period": "FY",
                "provider": "cninfo",
                "provider_document_id": "acc-2025",
            },
        )
        adapter = _StaticAdapter(())
        coordinator = AcquisitionCoordinator(
            catalog=catalog,
            adapters=AdapterRegistry(cn=adapter, hk=adapter, us=adapter),
            staging_root=catalog.config.catalog_dir / "staging",
        )
        pinned_req = SourceRequest(
            entity="北交所样本",
            market="CN",
            security_id="920808",
            document_kind="annual_report",
            fiscal_year=2025,
            fiscal_period="FY",
            provider="cninfo",
            provider_document_id="acc-2025",
            as_of_date="2026-12-12",
            mode="exact",
            allow_download=True,
        )

        # 603237 shape: publication_date_unknown + trusted_scope_not_relevant -> allowed.
        local_603237 = {
            "status": "blocked",
            "reason": "local_metadata_gap",
            "blocks_download": True,
            "diagnostics": [
                {"document_id": same_year_ref.document_id, "reason": "publication_date_unknown"},
                {"document_id": old_bse_ref.document_id, "reason": "trusted_scope_not_relevant"},
            ],
        }
        assert coordinator._local_block_allows_exact_download(pinned_req, local_603237) is True

        # BSE 872808 -> 920808 shape: old-period primary_issuer_conflict + registered_identity_incomplete -> allowed.
        local_bse = {
            "status": "blocked",
            "reason": "local_metadata_gap",
            "blocks_download": True,
            "diagnostics": [
                {"document_id": old_bse_ref.document_id, "reason": "primary_issuer_conflict"},
                {"document_id": old_bse_ref.document_id, "reason": "registered_identity_incomplete"},
            ],
        }
        assert coordinator._local_block_allows_exact_download(pinned_req, local_bse) is True

        # Fail-closed checks:
        # 1. allow_download=False -> blocked.
        assert coordinator._local_block_allows_exact_download(
            replace(pinned_req, allow_download=False), local_603237
        ) is False
        # 2. status == "ambiguous" -> blocked.
        assert coordinator._local_block_allows_exact_download(
            pinned_req, {**local_603237, "status": "ambiguous"}
        ) is False
        # 3. publication_after_as_of -> blocked fail-closed before any fetch.
        local_future = {
            "status": "blocked",
            "reason": "local_metadata_gap",
            "blocks_download": True,
            "diagnostics": [
                {"document_id": same_year_ref.document_id, "reason": "publication_after_as_of"},
            ],
        }
        assert coordinator._local_block_allows_exact_download(pinned_req, local_future) is False
        # 4. Same-period primary_issuer_conflict -> blocked.
        local_same_period_issuer = {
            "status": "blocked",
            "reason": "local_metadata_gap",
            "blocks_download": True,
            "diagnostics": [
                {"document_id": same_year_ref.document_id, "reason": "primary_issuer_conflict"},
            ],
        }
        assert coordinator._local_block_allows_exact_download(pinned_req, local_same_period_issuer) is False
        # 5. Same-accession conflict -> blocked.
        local_same_acc = {
            "status": "blocked",
            "reason": "local_metadata_gap",
            "blocks_download": True,
            "diagnostics": [
                {"document_id": same_accession_ref.document_id, "reason": "publication_date_unknown"},
            ],
        }
        assert coordinator._local_block_allows_exact_download(pinned_req, local_same_acc) is False
        # 6. Tampering / unreadable / root admission denial -> blocked fail-closed before any fetch.
        for serious_reason in (
            "content_sha256_mismatch",
            "local_original_unreadable",
            "root_admission_denied",
            "retirement_not_metadata_only",
        ):
            local_serious = {
                "status": "blocked",
                "reason": "local_metadata_gap",
                "blocks_download": True,
                "diagnostics": [{"document_id": old_bse_ref.document_id, "reason": serious_reason}],
            }
            assert coordinator._local_block_allows_exact_download(pinned_req, local_serious) is False
    finally:
        catalog.close()


# ---------------------------------------------------------------------------
# Fix 6: Native prospectus support through CWP
# ---------------------------------------------------------------------------


def test_fix6_download_candidate_and_adapter_process_support_nonperiodic_prospectus() -> None:
    prospectus = DownloadCandidate(
        candidate_id="cninfo:ipo-1",
        provider="cninfo",
        provider_document_id="ipo-1",
        market="CN",
        entity="中微公司",
        title="中微公司首次公开发行股票招股说明书",
        source_url="https://static.cninfo.com.cn/finalpage/2019-07-15/ipo-1.pdf",
        document_kind="prospectus",
        filing_date="2019-07-15",
        fiscal_year=None,
        fiscal_period=None,
        form_type=None,
        language="zh-CN",
        security_id="688012",
    )
    assert prospectus.fiscal_year is None
    assert prospectus.fiscal_period is None

    # Periodic kinds MUST still require an integer fiscal_year.
    for kind in ("annual_report", "semi_annual_report", "quarterly_report"):
        with pytest.raises(TypeError, match="fiscal_year must be an integer"):
            DownloadCandidate(
                candidate_id="cninfo:bad",
                provider="cninfo",
                provider_document_id="bad",
                market="CN",
                entity="中微公司",
                title="Bad periodic",
                source_url="https://static.cninfo.com.cn/finalpage/2026/bad.pdf",
                document_kind=kind,
                filing_date="2026-03-20",
                fiscal_year=None,
            )

    # Explicit invalid fiscal_year on prospectus is still rejected.
    with pytest.raises(ValueError, match="fiscal_year is outside the supported range"):
        replace(prospectus, fiscal_year=1800)

    # JsonCommandAdapter._candidate accepts omitted/null fiscal_year for prospectus.
    req = SourceRequest(
        entity="中微公司",
        market="CN",
        security_id="688012",
        document_kind="prospectus",
        as_of_date="2026-12-13",
    )
    parsed = JsonCommandAdapter._candidate(
        {
            "candidate_id": "cninfo:ipo-1",
            "provider": "cninfo",
            "provider_document_id": "ipo-1",
            "market": "CN",
            "title": "中微公司首次公开发行股票招股说明书",
            "source_url": "https://static.cninfo.com.cn/finalpage/2019-07-15/ipo-1.pdf",
            "document_kind": "prospectus",
            "filing_date": "2019-07-15",
            "security_id": "688012",
        },
        req,
    )
    assert parsed.fiscal_year is None
    assert parsed.document_kind == "prospectus"

    # JsonCommandAdapter._candidate still rejects missing fiscal_year on periodic reports.
    with pytest.raises(AdapterProcessError, match="fiscal_year"):
        JsonCommandAdapter._candidate(
            {
                "candidate_id": "cninfo:ann-1",
                "provider": "cninfo",
                "provider_document_id": "ann-1",
                "market": "CN",
                "title": "Annual without year",
                "source_url": "https://static.cninfo.com.cn/finalpage/2026/ann.pdf",
                "document_kind": "annual_report",
                "filing_date": "2026-03-20",
                "security_id": "688012",
            },
            replace(req, document_kind="annual_report"),
        )


def _run_immediate_coro(coro):
    """Drive a coroutine that must complete immediately without network/event-loop I/O."""
    try:
        coro.send(None)
    except StopIteration as done:
        return done.value
    finally:
        coro.close()
    raise AssertionError("coroutine unexpectedly awaited async I/O")


def test_fix6_sec_and_hk_bridges_return_honest_empty_for_unpinned_prospectus() -> None:
    class _ExplodingSDK:
        async def resolve_company(self, *_a, **_kw):
            raise AssertionError("unpinned prospectus must return [] before calling SEC SDK")

    class _ExplodingHK:
        def resolve_company(self, *_a, **_kw):
            raise AssertionError("unpinned prospectus must return [] before calling HK SDK")

    us_req = SourceRequest(
        entity="Acme",
        market="US",
        security_id="ACME",
        document_kind="prospectus",
        as_of_date="2026-12-13",
        allow_download=True,
    )
    reasons: list[str] = []
    assert (
        _run_immediate_coro(
            discover_sec(
                us_req,
                _ExplodingSDK(),
                collect=lambda **_kw: None,
                since_date="2026-01-01",
                enumeration_reasons=reasons,
            )
        )
        == []
    )
    assert reasons == []

    with pytest.raises(DayuBridgeError) as us_err:
        _run_immediate_coro(
            discover_sec(
                replace(us_req, form_type="S-1"),
                _ExplodingSDK(),
                collect=lambda **_kw: None,
            )
        )
    assert us_err.value.error_code == "unsupported_sec_form"

    hk_req = SourceRequest(
        entity="腾讯控股",
        market="HK",
        security_id="0700.HK",
        document_kind="prospectus",
        as_of_date="2026-12-13",
        allow_download=True,
    )
    assert discover_hk(hk_req, _ExplodingHK(), query_type=SimpleNamespace) == []

    with pytest.raises(DayuBridgeError) as hk_err:
        discover_hk(replace(hk_req, form_type="IPO"), _ExplodingHK(), query_type=SimpleNamespace)
    assert hk_err.value.error_code == "unsupported_hk_period"


def test_fix3_and_fix6_dedup_legacy_prospectus_backfills_provenance_without_fiscal_year(tmp_path) -> None:
    """A legacy local IPO prospectus with fiscal_year=None deduplicates and backfills provenance cleanly."""
    catalog = _make_catalog(tmp_path, entity="中微公司", market="CN", security_id="688012")
    try:
        payload = _make_pdf_bytes("中微公司\n首次公开发行股票招股说明书")
        ref, _ = _seed_doc(
            catalog,
            company_dir="中微公司",
            filename="legacy_ipo_prospectus.pdf",
            body=payload,
            facts={
                "entity": "中微公司",
                "market": "CN",
                "security_id": "688012",
                "document_kind": "prospectus",
                "title": "首次公开发行股票招股说明书",
                "fiscal_year": None,
                "fiscal_period": None,
                "published_date": None,
            },
        )
        candidate = DownloadCandidate(
            candidate_id="cninfo:ipo-688012",
            provider="cninfo",
            provider_document_id="ipo-688012",
            market="CN",
            entity="中微公司",
            title="中微公司首次公开发行股票招股说明书",
            source_url="https://static.cninfo.com.cn/finalpage/2019-07-15/ipo-688012.pdf",
            document_kind="prospectus",
            filing_date="2019-07-15",
            fiscal_year=None,
            fiscal_period=None,
            form_type=None,
            language="zh-CN",
            security_id="688012",
        )
        adapter = _StaticAdapter((candidate,), payload=payload)
        svc = _service(catalog, adapter)
        req = SourceRequest(
            entity="中微公司",
            market="CN",
            security_id="688012",
            document_kind="prospectus",
            provider="cninfo",
            provider_document_id="ipo-688012",
            as_of_date="2026-12-12",
            mode="exact",
            allow_download=True,
        )
        result = svc.ensure(req)
        assert result.status is SourceEnsureStatus.DEDUPLICATED, result.to_dict()
        assert result.canonical_import is not None
        assert result.canonical_import.source_ref.content_sha256 == ref.content_sha256
        described = SourceVersionReader(catalog).describe_version(ref)
        assert described["provider"] == "cninfo"
        assert described["provider_document_id"] == "ipo-688012"
        assert described["published_date"] == "2019-07-15"
        assert described["fiscal_year"] is None
        assert described["fiscal_period"] is None
    finally:
        catalog.close()


def test_fix6_prospectus_end_to_end_discovery_ensure_and_v2_projection(tmp_path) -> None:
    """Full CWP prospectus flow: incremental discovery -> latest_as_of/exact ensure -> --source-ref-v2."""
    catalog = _make_catalog(tmp_path, entity="中微公司", market="CN", security_id="688012")
    try:
        p_old = DownloadCandidate(
            candidate_id="cninfo:ipo-2019",
            provider="cninfo",
            provider_document_id="ipo-2019",
            market="CN",
            entity="中微公司",
            title="中微公司首次公开发行股票招股说明书",
            source_url="https://static.cninfo.com.cn/finalpage/2019-07-15/ipo-2019.pdf",
            document_kind="prospectus",
            filing_date="2019-07-15",
            fiscal_year=None,
            fiscal_period=None,
            form_type=None,
            language="zh-CN",
            security_id="688012",
        )
        p_new = DownloadCandidate(
            candidate_id="cninfo:ipo-2021",
            provider="cninfo",
            provider_document_id="ipo-2021",
            market="CN",
            entity="中微公司",
            title="中微公司向特定对象发行股票募集说明书",
            source_url="https://static.cninfo.com.cn/finalpage/2021-06-10/ipo-2021.pdf",
            document_kind="prospectus",
            filing_date="2021-06-10",
            fiscal_year=None,
            fiscal_period=None,
            form_type=None,
            language="zh-CN",
            security_id="688012",
        )
        adapter = _StaticAdapter((p_old, p_new), payload=_make_pdf_bytes("中微公司\n首次公开发行股票招股说明书"))
        coordinator = AcquisitionCoordinator(
            catalog=catalog,
            adapters=AdapterRegistry(cn=adapter, hk=adapter, us=adapter),
            staging_root=catalog.config.catalog_dir / "staging",
        )
        discovery_svc = IncrementalDiscoveryService(catalog=catalog, coordinator=coordinator)
        disc_req = IncrementalDiscoveryRequest.from_dict(
            {
                "schema_version": INCREMENTAL_DISCOVERY_REQUEST_SCHEMA,
                "request_id": "prospectus-disc-1",
                "identity": {
                    "entity": "中微公司",
                    "security_id": "688012",
                    "identity_scope": None,
                    "issuer_link_id": None,
                },
                "source_market": "CN",
                "document_kinds": ["prospectus"],
                "since_date": "2019-01-01",
                "as_of_date": "2026-12-13",
                "cursor": None,
                "limits": {"max_candidates": 20, "max_pages": 4, "max_requests": 4, "max_seconds": 30},
            }
        )
        disc_resp = discovery_svc.discover(disc_req)
        assert disc_resp.coverage == COVERAGE_COMPLETE
        assert [c.provider_document_id for c in disc_resp.candidates] == ["ipo-2019", "ipo-2021"]
        assert all(c.fiscal_year is None and c.fiscal_period is None for c in disc_resp.candidates)
        assert all(c.existing_source_ref is None for c in disc_resp.candidates)

        # Ensure latest_as_of with fiscal_year=None selects the newer prospectus without crashing!
        svc = SourceAcquisitionService(
            coordinator=coordinator,
            writer=CanonicalSourceWriter(catalog, staging_root=catalog.config.catalog_dir / "staging"),
            journal=AcquisitionJournal(catalog.config.catalog_dir),
        )
        latest_req = SourceRequest(
            entity="中微公司",
            market="CN",
            security_id="688012",
            document_kind="prospectus",
            as_of_date="2026-12-13",
            mode="latest_as_of",
            allow_download=True,
        )
        ensured = svc.ensure(latest_req)
        assert ensured.status is SourceEnsureStatus.IMPORTED, ensured.to_dict()
        assert ensured.resolution.matches[0].provider_document_id == "ipo-2021"
        assert ensured.resolution.matches[0].fiscal_year is None
        assert ensured.resolution.matches[0].fiscal_period is None

        # Verify --source-ref-v2 pathless operation projection works cleanly for prospectus.
        projected = project_operation_result(
            ensured.to_dict(),
            operation="ensure",
            reader=SourceVersionReader(catalog),
        )
        assert projected["status"] == "completed"
        assert projected["source_ref"] is not None
        assert projected["candidate"]["document_kind"] == "prospectus"
        assert projected["candidate"]["fiscal_year"] is None
        assert projected["candidate"]["fiscal_period"] is None
        assert projected["candidate"]["capture_ready"] is True

        # Re-running incremental discovery now sees ipo-2021 as existing_source_ref!
        disc_after = discovery_svc.discover(disc_req)
        by_id = {c.provider_document_id: c for c in disc_after.candidates}
        assert by_id["ipo-2021"].existing_source_ref is not None
        assert by_id["ipo-2021"].existing_source_ref["content_sha256"] == projected["source_ref"]["content_sha256"]
        assert by_id["ipo-2019"].existing_source_ref is None

        # Also verify pinned latest_as_of selects the older prospectus ipo-2019 when requested!
        pinned_old = SourceRequest(
            entity="中微公司",
            market="CN",
            security_id="688012",
            document_kind="prospectus",
            provider="cninfo",
            provider_document_id="ipo-2019",
            as_of_date="2026-12-13",
            mode="latest_as_of",
            allow_download=True,
        )
        adapter._payload = _make_pdf_bytes("中微公司\n2019 首次公开发行股票招股说明书")
        ensured_old = svc.ensure(pinned_old)
        assert ensured_old.status is SourceEnsureStatus.IMPORTED, ensured_old.to_dict()
        assert ensured_old.resolution.matches[0].provider_document_id == "ipo-2019"
    finally:
        catalog.close()


# ---------------------------------------------------------------------------
# R1 Adversarial Audit Regression Tests (P0-1, P1-1..P1-5, P2-2, P2-3)
# ---------------------------------------------------------------------------


def test_r1_p0_1_two_step_canonical_backfill_preserves_commit_binding_and_rejects_tampering(
    tmp_path,
) -> None:
    """Multi-step canonical backfill keeps canonical_commit binding valid while rejecting tampering."""
    catalog = _make_catalog(tmp_path, entity="中微公司", market="CN", security_id="688012")
    try:
        payload = _make_pdf_bytes("中微公司\n首次公开发行股票招股说明书\n证券代码：688012")
        writer = CanonicalSourceWriter(catalog, staging_root=catalog.config.catalog_dir / "staging")

        def _stage(candidate: DownloadCandidate, subdir: str) -> DownloadReceipt:
            stage_dir = writer.staging_root / subdir
            stage_dir.mkdir(parents=True, exist_ok=True)
            staged = stage_dir / f"{candidate.provider_document_id}.pdf"
            staged.write_bytes(payload)
            return DownloadReceipt(
                candidate_id=candidate.candidate_id,
                provider=candidate.provider,
                provider_document_id=candidate.provider_document_id,
                source_url=candidate.source_url,
                staged_path=str(staged),
                content_sha256=hashlib.sha256(payload).hexdigest(),
                byte_size=len(payload),
                mime_type="application/pdf",
                retrieved_at="2026-12-13T00:00:00Z",
                http_status=200,
                adapter_name="test_cn",
                adapter_version="1.0.0",
            )

        cand_step1 = DownloadCandidate(
            candidate_id="cninfo:ipo-step",
            provider="cninfo",
            provider_document_id="ipo-step",
            market="CN",
            entity="中微公司",
            title="中微公司首次公开发行股票招股说明书",
            source_url="https://static.cninfo.com.cn/finalpage/2019-07-15/ipo-step.pdf",
            document_kind="prospectus",
            filing_date="2019-07-15",
            fiscal_year=None,
            fiscal_period=None,
            form_type=None,
            language=None,
            security_id="688012",
        )
        req_base = SourceRequest(
            entity="中微公司",
            market="CN",
            security_id="688012",
            document_kind="prospectus",
            provider="cninfo",
            provider_document_id="ipo-step",
            as_of_date="2026-12-13",
            mode="exact",
            allow_download=True,
        )
        imp1 = writer.import_staged(req_base, cand_step1, _stage(cand_step1, "s1"))
        assert imp1.status is CanonicalImportStatus.IMPORTED_NEW
        ref = imp1.source_ref

        # Step 2: deduplicate same bytes, backfilling previously-None form_type.
        cand_step2 = replace(cand_step1, form_type="prospectus")
        imp2 = writer.import_staged(req_base, cand_step2, _stage(cand_step2, "s2"))
        assert imp2.status is CanonicalImportStatus.DEDUPLICATED_AFTER_DOWNLOAD

        # Step 3: deduplicate same bytes again, backfilling previously-None language.
        cand_step3 = replace(cand_step2, language="zh-CN")
        imp3 = writer.import_staged(req_base, cand_step3, _stage(cand_step3, "s3"))
        assert imp3.status is CanonicalImportStatus.DEDUPLICATED_AFTER_DOWNLOAD

        # Verify commit history was retained alongside the latest canonical_commit.
        assertion = get_verified_assertion(catalog.reader, ref.source_id, ref.content_sha256, reader="steady")
        assert assertion is not None
        evidence_obj = json.loads(assertion["evidence_json"])
        assert "canonical_commit" in evidence_obj
        assert len(evidence_obj["canonical_commit_history"]) == 2
        proofs = evidence_obj["source_fact_evidence"]
        assert proofs["provider"]["commit_sha256"] != proofs["form_type"]["commit_sha256"]
        assert proofs["form_type"]["commit_sha256"] != proofs["language"]["commit_sha256"]

        # qualified_source_scope, prepare_local_source, and another ensure all succeed with ZERO conflict.
        row = dict(catalog.reader.exact_source_version(ref.document_id))
        scope = qualified_source_scope(catalog, ref, row)
        assert scope.authority == "source-facts"
        assert scope.facts["form_type"] == "prospectus"
        assert scope.facts["language"] == "zh-CN"

        prepared = prepare_local_source(catalog, req_base)
        assert prepared["status"] == "ready", prepared

        other_cand = DownloadCandidate(
            candidate_id="cninfo:ar-2025",
            provider="cninfo",
            provider_document_id="ar-2025",
            market="CN",
            entity="中微公司",
            title="中微公司2025年年度报告",
            source_url="https://static.cninfo.com.cn/finalpage/2026-04-20/ar-2025.pdf",
            document_kind="annual_report",
            filing_date="2026-04-20",
            fiscal_year=2025,
            fiscal_period="FY",
            form_type="annual_report",
            language="zh-CN",
            security_id="688012",
        )
        svc = _service(
            catalog,
            _StaticAdapter((other_cand,), payload=_make_pdf_bytes("中微公司\n2025年年度报告\n证券代码：688012")),
        )
        ensured_other = svc.ensure(
            SourceRequest(
                entity="中微公司",
                market="CN",
                security_id="688012",
                document_kind="annual_report",
                fiscal_year=2025,
                fiscal_period="FY",
                provider="cninfo",
                provider_document_id="ar-2025",
                as_of_date="2026-12-13",
                mode="exact",
                allow_download=True,
            )
        )
        assert ensured_other.status is SourceEnsureStatus.IMPORTED, ensured_other.to_dict()

        # Tampering checks: ALL must fail closed with canonical_capture_binding_conflict.
        original_json = assertion["evidence_json"]
        assertion_id = assertion["assertion_id"]

        def _update_evidence(mutator) -> None:
            mutated = json.loads(original_json)
            mutator(mutated)
            with catalog.store.transaction() as conn:
                conn.execute(
                    "UPDATE source_metadata_assertions SET evidence_json = ? WHERE assertion_id = ?",
                    (json.dumps(mutated), assertion_id),
                )

        # 1. Forged commit_sha256 on one proof.
        _update_evidence(lambda d: d["source_fact_evidence"]["language"].update({"commit_sha256": "0" * 64}))
        with pytest.raises(SourceReadError, match="canonical_capture_binding_conflict"):
            qualified_source_scope(catalog, ref, row)

        # 2. Tampered prior commit inside canonical_commit_history.
        _update_evidence(
            lambda d: d["canonical_commit_history"][0]["receipt"].update({"byte_size": ref.byte_size + 1})
        )
        with pytest.raises(SourceReadError, match="canonical_capture_binding_conflict"):
            qualified_source_scope(catalog, ref, row)

        # 3. Malformed (non-list) canonical_commit_history.
        _update_evidence(lambda d: d.update({"canonical_commit_history": "not-a-list"}))
        with pytest.raises(SourceReadError, match="canonical_capture_binding_conflict"):
            qualified_source_scope(catalog, ref, row)

        # 4. Orphan canonical_commit_history without canonical_commit.
        _update_evidence(lambda d: d.pop("canonical_commit", None))
        with pytest.raises(SourceReadError, match="canonical_capture_binding_conflict"):
            qualified_source_scope(catalog, ref, row)
    finally:
        catalog.close()


def test_r1_p1_1_pinned_cninfo_prospectus_ignores_retired_satellite_but_blocks_same_accession(
    tmp_path,
) -> None:
    """Pinned CNINFO prospectus succeeds past retired/satellite legacy prospectus rows; same accession blocks."""
    catalog = _make_catalog(tmp_path, entity="芒果超媒", market="CN", security_id="300413", exchange="SZSE")
    try:
        # Retired legacy satellite prospectus (no matching accession, cover lacks issuer code).
        retired_ref, _ = _seed_doc(
            catalog,
            company_dir="芒果超媒",
            filename="legacy_prospectus_retired.pdf",
            body=_make_cn_pdf_bytes("旧招股说明书附录摘要（无代码）"),
            sidecar={
                "company_name": "芒果超媒",
                "market": "CN",
                "security_id": "300413",
                "document_kind": "prospectus",
            },
        )
        retire_document(
            catalog.store,
            document_id=retired_ref.document_id,
            reason="source_metadata_insufficient",
            created_by="test",
        )
        # Active legacy satellite prospectus with wrong/old issuer code (no matching accession).
        conflict_ref, _ = _seed_doc(
            catalog,
            company_dir="芒果超媒",
            filename="legacy_prospectus_old_code.pdf",
            body=_make_cn_pdf_bytes("芒果超媒\n证券代码：300001\n旧招股说明书"),
            sidecar={
                "company_name": "芒果超媒",
                "market": "CN",
                "security_id": "300413",
                "document_kind": "prospectus",
            },
        )
        # Same-accession legacy prospectus (MUST block fail-closed!).
        same_acc_ref, _ = _seed_doc(
            catalog,
            company_dir="芒果超媒",
            filename="legacy_prospectus_same_acc.pdf",
            body=_make_cn_pdf_bytes("旧招股说明书同公告号"),
            sidecar={
                "company_name": "芒果超媒",
                "market": "CN",
                "security_id": "300413",
                "document_kind": "prospectus",
                "provider": "cninfo",
                "provider_document_id": "cninfo-ipo-same",
            },
        )

        cand_distinct = DownloadCandidate(
            candidate_id="cninfo:cninfo-ipo-300413",
            provider="cninfo",
            provider_document_id="cninfo-ipo-300413",
            market="CN",
            entity="芒果超媒",
            title="芒果超媒首次公开发行股票招股说明书",
            source_url="https://static.cninfo.com.cn/finalpage/2018-06-01/cninfo-ipo-300413.pdf",
            document_kind="prospectus",
            filing_date="2018-06-01",
            fiscal_year=None,
            fiscal_period=None,
            form_type=None,
            language="zh-CN",
            security_id="300413",
        )
        adapter = _StaticAdapter(
            (cand_distinct,),
            payload=_make_pdf_bytes("芒果超媒\n首次公开发行股票招股说明书\n证券代码：300413"),
        )
        coordinator = AcquisitionCoordinator(
            catalog=catalog,
            adapters=AdapterRegistry(cn=adapter, hk=adapter, us=adapter),
            staging_root=catalog.config.catalog_dir / "staging",
        )
        pinned_exact_distinct = coordinator.target_request(
            SourceRequest(
                entity="芒果超媒",
                market="CN",
                security_id="300413",
                document_kind="prospectus",
                provider="cninfo",
                provider_document_id="cninfo-ipo-300413",
                as_of_date="2026-12-13",
                mode="latest_as_of",
                allow_download=True,
            ),
            cand_distinct,
        )
        assert pinned_exact_distinct.mode == "exact"
        assert pinned_exact_distinct.fiscal_year is None and pinned_exact_distinct.fiscal_period is None

        for diag_reason, doc_id in (
            ("local_metadata_incomplete", retired_ref.document_id),
            ("local_document_kind_unresolved", retired_ref.document_id),
            ("primary_issuer_conflict", conflict_ref.document_id),
        ):
            local_block = {
                "status": "blocked",
                "reason": "local_metadata_gap",
                "blocks_download": True,
                "diagnostics": [{"document_id": doc_id, "reason": diag_reason}],
            }
            assert coordinator._local_block_allows_exact_download(pinned_exact_distinct, local_block) is True

        # End-to-end stage_for_ensure succeeds when only retired/satellite legacy rows exist.
        selection = coordinator.select_for_ensure(
            SourceRequest(
                entity="芒果超媒",
                market="CN",
                security_id="300413",
                document_kind="prospectus",
                provider="cninfo",
                provider_document_id="cninfo-ipo-300413",
                as_of_date="2026-12-13",
                mode="latest_as_of",
                allow_download=True,
            )
        )
        assert selection.result.status.value == "selected", selection.result.to_dict()
        staged = coordinator.stage_for_ensure(
            SourceRequest(
                entity="芒果超媒",
                market="CN",
                security_id="300413",
                document_kind="prospectus",
                provider="cninfo",
                provider_document_id="cninfo-ipo-300413",
                as_of_date="2026-12-13",
                mode="latest_as_of",
                allow_download=True,
            ),
            selection.result,
        )
        assert staged.result.status.value == "staged", staged.result.to_dict()
        assert adapter.fetch_calls == 1

        # Same-accession legacy prospectus MUST still block fail-closed!
        cand_same = replace(
            cand_distinct,
            candidate_id="cninfo:cninfo-ipo-same",
            provider_document_id="cninfo-ipo-same",
            source_url="https://static.cninfo.com.cn/finalpage/2018-06-01/cninfo-ipo-same.pdf",
        )
        pinned_exact_same = coordinator.target_request(
            SourceRequest(
                entity="芒果超媒",
                market="CN",
                security_id="300413",
                document_kind="prospectus",
                provider="cninfo",
                provider_document_id="cninfo-ipo-same",
                as_of_date="2026-12-13",
                mode="exact",
                allow_download=True,
            ),
            cand_same,
        )
        local_same = {
            "status": "blocked",
            "reason": "local_metadata_gap",
            "blocks_download": True,
            "diagnostics": [{"document_id": same_acc_ref.document_id, "reason": "local_metadata_incomplete"}],
        }
        assert coordinator._local_block_allows_exact_download(pinned_exact_same, local_same) is False

        # Unpinned exact prospectus still blocks fail-closed.
        unpinned_exact = SourceRequest(
            entity="芒果超媒",
            market="CN",
            security_id="300413",
            document_kind="prospectus",
            as_of_date="2026-12-13",
            mode="exact",
            allow_download=True,
        )
        local_retired = {
            "status": "blocked",
            "reason": "local_metadata_gap",
            "blocks_download": True,
            "diagnostics": [{"document_id": retired_ref.document_id, "reason": "local_metadata_incomplete"}],
        }
        assert coordinator._local_block_allows_exact_download(unpinned_exact, local_retired) is False
    finally:
        catalog.close()


def test_r1_p1_2_scan_limit_with_pinned_metadata_gap_never_skips_recheck_and_blocks_same_accession(
    tmp_path, monkeypatch,
) -> None:
    """Pinned download hitting same-accession publication_date_unknown + local_prepare_deadline fails closed."""
    catalog = _make_catalog(tmp_path, entity="样本公司", market="CN", security_id="603237")
    try:
        same_ref, _ = _seed_doc(
            catalog,
            company_dir="样本公司",
            filename="2025_same_acc.pdf",
            body=_make_cn_pdf_bytes("样本公司 2025 同公告号"),
            sidecar={
                "company_name": "样本公司",
                "market": "CN",
                "security_id": "603237",
                "document_kind": "regulatory_filing",
                "fiscal_year": 2025,
                "fiscal_period": "FY",
                "provider": "cninfo",
                "provider_document_id": "acc-same",
            },
        )
        other_ref, _ = _seed_doc(
            catalog,
            company_dir="样本公司",
            filename="2024_other_acc.pdf",
            body=_make_pdf_bytes("样本公司 2024 异公告号"),
            sidecar={
                "company_name": "样本公司",
                "market": "CN",
                "security_id": "603237",
                "document_kind": "annual_report",
                "fiscal_year": 2024,
                "fiscal_period": "FY",
                "provider": "cninfo",
                "provider_document_id": "acc-other",
            },
        )
        cand = DownloadCandidate(
            candidate_id="cninfo:acc-same",
            provider="cninfo",
            provider_document_id="acc-same",
            market="CN",
            entity="样本公司",
            title="样本公司2025年年度报告",
            source_url="https://static.cninfo.com.cn/finalpage/2026-04-20/acc-same.pdf",
            document_kind="annual_report",
            filing_date="2026-04-20",
            fiscal_year=2025,
            fiscal_period="FY",
            form_type="annual_report",
            language="zh-CN",
            security_id="603237",
        )
        adapter = _StaticAdapter((cand,), payload=_make_pdf_bytes("样本公司\n2025年年度报告\n证券代码：603237"))
        svc = _service(catalog, adapter)
        coordinator = svc.coordinator
        pinned_req = SourceRequest(
            entity="样本公司",
            market="CN",
            security_id="603237",
            document_kind="annual_report",
            fiscal_year=2025,
            fiscal_period="FY",
            provider="cninfo",
            provider_document_id="acc-same",
            as_of_date="2026-12-12",
            mode="exact",
            allow_download=True,
        )

        # Same-accession publication_date_unknown + local_prepare_deadline -> FAIL-CLOSED!
        local_same_deadline = {
            "status": "unavailable",
            "reason": "local_prepare_deadline",
            "blocks_download": True,
            "operations": [],
            "diagnostics": [{"document_id": same_ref.document_id, "reason": "publication_date_unknown"}],
        }
        assert coordinator._local_block_is_scan_limit(pinned_req, local_same_deadline) is False
        assert coordinator._local_block_defers_to_post_discovery(pinned_req, local_same_deadline) is False
        assert coordinator._local_block_allows_exact_download(pinned_req, local_same_deadline) is False

        monkeypatch.setattr(
            "company_wiki.source_catalog.acquisition.prepare_local_source_operation",
            lambda *args, **kwargs: local_same_deadline,
        )
        blocked = svc.ensure(pinned_req)
        assert blocked.status is SourceEnsureStatus.MISSING, blocked.to_dict()
        assert blocked.acquisition.local_preparation["blocks_download"] is True
        assert adapter.discover_calls == 0 and adapter.fetch_calls == 0

        # Different-accession publication_date_unknown + local_prepare_deadline -> NEVER skips recheck!
        local_other_deadline = {
            "status": "unavailable",
            "reason": "local_prepare_deadline",
            "blocks_download": True,
            "operations": [],
            "diagnostics": [{"document_id": other_ref.document_id, "reason": "publication_date_unknown"}],
        }
        assert coordinator._local_block_is_scan_limit(pinned_req, local_other_deadline) is False
        assert coordinator._local_block_defers_to_post_discovery(pinned_req, local_other_deadline) is True
        monkeypatch.setattr(
            "company_wiki.source_catalog.acquisition.prepare_local_source_operation",
            lambda *args, **kwargs: local_other_deadline,
        )
        decision = coordinator.select_for_ensure(pinned_req)
        assert decision.result.status.value == "selected"
        assert decision.result._recheck_local_after_discovery is True

        # Corrupt metadata on other_ref + local_prepare_deadline -> FAIL-CLOSED!
        with catalog.store.transaction() as conn:
            conn.execute(
                "UPDATE documents SET metadata_json = '{not-json' WHERE document_id = ?",
                (other_ref.document_id,),
            )
        assert coordinator._local_block_defers_to_post_discovery(pinned_req, local_other_deadline) is False
        assert coordinator._local_block_allows_exact_download(pinned_req, local_other_deadline) is False
    finally:
        catalog.close()


def test_r1_p1_3_same_accession_guard_fails_closed_on_provenance_dispute_dayu_meta_and_sec_hyphens(
    tmp_path,
) -> None:
    """_diagnostic_has_same_accession fails closed on r4_provenance disputes, legacy dayu_meta, and SEC hyphens."""
    catalog = _make_catalog(tmp_path, entity="Acme Corp", market="US", security_id="0000320193", exchange="NASDAQ")
    try:
        disputed_ref, _ = _seed_doc(
            catalog,
            company_dir="Acme Corp",
            filename="disputed.pdf",
            body=_make_pdf_bytes("disputed provenance doc"),
        )
        dayu_source_id_ref, _ = _seed_doc(
            catalog,
            company_dir="Acme Corp",
            filename="dayu_source_id.pdf",
            body=_make_pdf_bytes("legacy dayu source_id doc"),
        )
        dayu_doc_id_ref, _ = _seed_doc(
            catalog,
            company_dir="Acme Corp",
            filename="dayu_doc_id.pdf",
            body=_make_pdf_bytes("legacy dayu document_id doc"),
        )
        sec_unhyphenated_ref, _ = _seed_doc(
            catalog,
            company_dir="Acme Corp",
            filename="sec_10k_unhyphen.pdf",
            body=_make_pdf_bytes("sec unhyphenated accession doc"),
        )
        sec_inferred_ref, _ = _seed_doc(
            catalog,
            company_dir="Acme Corp",
            filename="sec_10k_inferred.pdf",
            body=_make_pdf_bytes("sec inferred provider doc"),
        )

        with catalog.store.transaction() as conn:
            conn.execute(
                "UPDATE documents SET metadata_json = ? WHERE document_id = ?",
                (
                    json.dumps(
                        {
                            "acquisition": {"provider": "cninfo", "provider_document_id": "12345"},
                            "r4_provenance": {
                                "fields": {
                                    "acquisition.provider_document_id": {
                                        "conflicts": ["12345", "99999"],
                                    }
                                }
                            },
                        }
                    ),
                    disputed_ref.document_id,
                ),
            )
            conn.execute(
                "UPDATE documents SET metadata_json = ? WHERE document_id = ?",
                (
                    json.dumps(
                        {
                            "dayu_meta": {
                                "source_provider": "cninfo",
                                "source_id": "cn-legacy-777",
                            }
                        }
                    ),
                    dayu_source_id_ref.document_id,
                ),
            )
            conn.execute(
                "UPDATE documents SET metadata_json = ? WHERE document_id = ?",
                (
                    json.dumps(
                        {
                            "dayu_meta": {
                                "source_provider": "cninfo",
                                "document_id": "cn-legacy-888",
                            }
                        }
                    ),
                    dayu_doc_id_ref.document_id,
                ),
            )
            conn.execute(
                "UPDATE documents SET metadata_json = ? WHERE document_id = ?",
                (
                    json.dumps(
                        {
                            "acquisition": {
                                "provider": "sec",
                                "accession_number": "000032019325000106",
                            }
                        }
                    ),
                    sec_unhyphenated_ref.document_id,
                ),
            )
            conn.execute(
                "UPDATE documents SET metadata_json = ? WHERE document_id = ?",
                (
                    json.dumps(
                        {
                            "dayu_meta": {
                                "form_type": "10-K",
                                "accession_number": "0000320193-25-000106",
                            }
                        }
                    ),
                    sec_inferred_ref.document_id,
                ),
            )

        adapter = _StaticAdapter(())
        coordinator = AcquisitionCoordinator(
            catalog=catalog,
            adapters=AdapterRegistry(cn=adapter, hk=adapter, us=adapter),
            staging_root=catalog.config.catalog_dir / "staging",
        )

        # 1. Disputed provider_document_id in r4_provenance -> fail-closed True even for a different ID.
        cn_req_other = SourceRequest(
            entity="Acme Corp",
            market="CN",
            security_id="688012",
            document_kind="annual_report",
            provider="cninfo",
            provider_document_id="totally-different",
            as_of_date="2026-12-13",
            mode="exact",
            allow_download=True,
        )
        assert coordinator._diagnostic_has_same_accession(disputed_ref.document_id, cn_req_other) is True

        # 2. Legacy dayu_meta source_id / document_id + source_provider -> True on match, False on mismatch.
        cn_req_777 = replace(cn_req_other, provider_document_id="cn-legacy-777")
        cn_req_888 = replace(cn_req_other, provider_document_id="cn-legacy-888")
        assert coordinator._diagnostic_has_same_accession(dayu_source_id_ref.document_id, cn_req_777) is True
        assert coordinator._diagnostic_has_same_accession(dayu_source_id_ref.document_id, cn_req_other) is False
        assert coordinator._diagnostic_has_same_accession(dayu_doc_id_ref.document_id, cn_req_888) is True
        assert coordinator._diagnostic_has_same_accession(dayu_doc_id_ref.document_id, cn_req_other) is False

        # 3. SEC accession hyphen normalization (both directions + inferred SEC provider).
        sec_req_hyphen = SourceRequest(
            entity="Acme Corp",
            market="US",
            security_id="0000320193",
            document_kind="annual_report",
            provider="sec",
            provider_document_id="0000320193-25-000106",
            as_of_date="2026-12-13",
            mode="exact",
            allow_download=True,
        )
        sec_req_plain = replace(sec_req_hyphen, provider_document_id="000032019325000106")
        sec_req_other = replace(sec_req_hyphen, provider_document_id="0000320193-24-000099")
        assert coordinator._diagnostic_has_same_accession(sec_unhyphenated_ref.document_id, sec_req_hyphen) is True
        assert coordinator._diagnostic_has_same_accession(sec_inferred_ref.document_id, sec_req_plain) is True
        assert coordinator._diagnostic_has_same_accession(sec_unhyphenated_ref.document_id, sec_req_other) is False
    finally:
        catalog.close()


def test_r1_p1_4_gap_plan_represents_nonperiodic_prospectus_accurately(tmp_path) -> None:
    """build_gap_plan & latest_as_of prospectus discovery accurately populate missing/reuse and not_published."""
    cand_1 = DownloadCandidate(
        candidate_id="cninfo:ipo-1",
        provider="cninfo",
        provider_document_id="ipo-1",
        market="CN",
        entity="中微公司",
        title="中微公司首次公开发行股票招股说明书",
        source_url="https://static.cninfo.com.cn/finalpage/2019-07-15/ipo-1.pdf",
        document_kind="prospectus",
        filing_date="2019-07-15",
        fiscal_year=None,
        fiscal_period=None,
        form_type=None,
        language="zh-CN",
        security_id="688012",
    )
    cand_2 = replace(
        cand_1,
        candidate_id="cninfo:ipo-2",
        provider_document_id="ipo-2",
        title="中微公司向特定对象发行股票募集说明书",
        source_url="https://static.cninfo.com.cn/finalpage/2021-06-10/ipo-2.pdf",
        filing_date="2021-06-10",
    )

    # Pure unit checks on build_gap_plan with fiscal_year=None.
    plan_missing = build_gap_plan(
        request_id="req-1",
        as_of_date="2026-12-13",
        document_kind="prospectus",
        entity="中微公司",
        market="CN",
        local_handles=[],
        remote_candidates=[cand_1],
    )
    assert plan_missing.not_published is False
    assert plan_missing.missing == (cand_1,)
    assert plan_missing.reuse == ()

    local_handle_1 = SimpleNamespace(fiscal_year=None, provider_document_id="ipo-1")
    plan_current = build_gap_plan(
        request_id="req-2",
        as_of_date="2026-12-13",
        document_kind="prospectus",
        entity="中微公司",
        market="CN",
        local_handles=[local_handle_1],
        remote_candidates=[cand_1],
    )
    assert plan_current.not_published is True
    assert plan_current.reuse == (local_handle_1,)
    assert plan_current.missing == ()

    plan_second_missing = build_gap_plan(
        request_id="req-3",
        as_of_date="2026-12-13",
        document_kind="prospectus",
        entity="中微公司",
        market="CN",
        local_handles=[local_handle_1],
        remote_candidates=[cand_1, cand_2],
    )
    assert plan_second_missing.not_published is False
    assert plan_second_missing.reuse == (local_handle_1,)
    assert plan_second_missing.missing == (cand_2,)

    # End-to-end latest_as_of: metadata-only (allow_download=False) AND download (allow_download=True).
    catalog = _make_catalog(tmp_path, entity="中微公司", market="CN", security_id="688012")
    try:
        adapter = _StaticAdapter((cand_1,), payload=_make_pdf_bytes("中微公司\n首次公开发行股票招股说明书\n证券代码：688012"))
        svc = _service(catalog, adapter)

        gap_only = svc.ensure(
            SourceRequest(
                entity="中微公司",
                market="CN",
                security_id="688012",
                document_kind="prospectus",
                as_of_date="2026-12-13",
                mode="latest_as_of",
                allow_download=False,
            )
        )
        assert gap_only.status is SourceEnsureStatus.GAP, gap_only.to_dict()
        assert gap_only.acquisition.gap_plan is not None
        assert gap_only.acquisition.gap_plan.not_published is False
        assert len(gap_only.acquisition.gap_plan.missing) == 1
        assert gap_only.acquisition.gap_plan.reuse == ()
        assert adapter.fetch_calls == 0

        imported = svc.ensure(
            SourceRequest(
                entity="中微公司",
                market="CN",
                security_id="688012",
                document_kind="prospectus",
                as_of_date="2026-12-13",
                mode="latest_as_of",
                allow_download=True,
            )
        )
        assert imported.status is SourceEnsureStatus.IMPORTED, imported.to_dict()
        assert imported.acquisition.gap_plan is not None
        assert imported.acquisition.gap_plan.not_published is False
        assert len(imported.acquisition.gap_plan.missing) == 1

        # Re-running metadata-only latest_as_of after import now reports reuse + not_published=True.
        gap_after = svc.ensure(
            SourceRequest(
                entity="中微公司",
                market="CN",
                security_id="688012",
                document_kind="prospectus",
                as_of_date="2026-12-13",
                mode="latest_as_of",
                allow_download=False,
            )
        )
        assert gap_after.status is SourceEnsureStatus.GAP, gap_after.to_dict()
        assert gap_after.acquisition.gap_plan is not None
        assert gap_after.acquisition.gap_plan.not_published is True
        assert len(gap_after.acquisition.gap_plan.reuse) == 1
        assert gap_after.acquisition.gap_plan.missing == ()
    finally:
        catalog.close()


def test_r1_p1_5_bse_pinned_prospectus_passes_top_level_primary_issuer_conflict_while_unpinned_blocks(
    tmp_path,
) -> None:
    """BSE pinned latest_as_of prospectus passes top-level primary_issuer_conflict; unpinned blocks fail-closed."""
    catalog = _make_catalog(tmp_path, entity="北交所样本", market="CN", security_id="920808", exchange="BSE")
    try:
        # Place an unregistered old-code BSE PDF directly in the company directory so
        # _discover_source_groups raises top-level local["reason"] == "primary_issuer_conflict".
        company_dir = catalog.config.roots[0].path / "北交所样本"
        company_dir.mkdir(parents=True, exist_ok=True)
        (company_dir / "872808_2023_annual.pdf").write_bytes(
            _make_cn_pdf_bytes("北交所样本\n2023年年度报告\n证券代码：872808")
        )

        cand = DownloadCandidate(
            candidate_id="cninfo:bse-ipo-920808",
            provider="cninfo",
            provider_document_id="bse-ipo-920808",
            market="CN",
            entity="北交所样本",
            title="北交所样本向不特定合格投资者公开发行股票招股说明书",
            source_url="https://static.cninfo.com.cn/finalpage/2023-05-01/bse-ipo-920808.pdf",
            document_kind="prospectus",
            filing_date="2023-05-01",
            fiscal_year=None,
            fiscal_period=None,
            form_type=None,
            language="zh-CN",
            security_id="920808",
        )
        adapter = _StaticAdapter(
            (cand,),
            payload=_make_pdf_bytes("北交所样本\n首次公开发行股票招股说明书\n证券代码：920808"),
        )
        svc = _service(catalog, adapter)

        unpinned_req = SourceRequest(
            entity="北交所样本",
            market="CN",
            security_id="920808",
            document_kind="prospectus",
            as_of_date="2026-12-13",
            mode="latest_as_of",
            allow_download=True,
        )
        prepared = prepare_local_source(catalog, unpinned_req)
        assert prepared["blocks_download"] is True
        assert prepared["reason"] == "primary_issuer_conflict", prepared

        # Unpinned request MUST remain 100% fail-closed (0 discover, 0 fetch).
        blocked = svc.ensure(unpinned_req)
        assert blocked.status is SourceEnsureStatus.MISSING, blocked.to_dict()
        assert blocked.acquisition.local_preparation["reason"] == "primary_issuer_conflict"
        assert adapter.discover_calls == 0 and adapter.fetch_calls == 0

        # Pinned request with empty diagnostics MUST still fail closed!
        pinned_req = replace(unpinned_req, provider="cninfo", provider_document_id="bse-ipo-920808")
        empty_diag_conflict = {
            "status": "blocked",
            "reason": "primary_issuer_conflict",
            "blocks_download": True,
            "diagnostics": [],
        }
        assert svc.coordinator._local_block_defers_to_post_discovery(pinned_req, empty_diag_conflict) is False
        assert svc.coordinator._local_block_allows_exact_download(pinned_req, empty_diag_conflict) is False

        # Pinned latest_as_of prospectus SUCCEEDS end-to-end past the old-code 872808 file!
        imported = svc.ensure(pinned_req)
        assert imported.status is SourceEnsureStatus.IMPORTED, imported.to_dict()
        assert adapter.discover_calls == 1 and adapter.fetch_calls == 1
        assert imported.resolution.matches[0].provider_document_id == "bse-ipo-920808"
    finally:
        catalog.close()


def test_r1_p2_2_hard_block_diagnostics_never_defer_to_external_discovery(tmp_path, monkeypatch) -> None:
    """Hard-block diagnostics never defer to external provider discovery (0 discover, 0 fetch)."""
    catalog = _make_catalog(tmp_path, entity="中微公司", market="CN", security_id="688012")
    try:
        ref, _ = _seed_doc(
            catalog,
            company_dir="中微公司",
            filename="2025_annual.pdf",
            body=_make_pdf_bytes("中微公司\n2025年年度报告\n证券代码：688012"),
            sidecar={
                "company_name": "中微公司",
                "market": "CN",
                "security_id": "688012",
                "document_kind": "annual_report",
                "fiscal_year": 2025,
                "fiscal_period": "FY",
            },
        )
        cand = DownloadCandidate(
            candidate_id="cninfo:acc-1",
            provider="cninfo",
            provider_document_id="acc-1",
            market="CN",
            entity="中微公司",
            title="中微公司2025年年度报告",
            source_url="https://static.cninfo.com.cn/finalpage/2026-04-20/acc-1.pdf",
            document_kind="annual_report",
            filing_date="2026-04-20",
            fiscal_year=2025,
            fiscal_period="FY",
            form_type="annual_report",
            language="zh-CN",
            security_id="688012",
        )
        pinned_req = SourceRequest(
            entity="中微公司",
            market="CN",
            security_id="688012",
            document_kind="annual_report",
            fiscal_year=2025,
            fiscal_period="FY",
            provider="cninfo",
            provider_document_id="acc-1",
            as_of_date="2026-12-13",
            mode="exact",
            allow_download=True,
        )

        for hard_reason in ("content_sha256_mismatch", "publication_after_as_of", "root_admission_denied"):
            adapter = _StaticAdapter((cand,), payload=_make_pdf_bytes("payload"))
            svc = _service(catalog, adapter)
            local_hard = {
                "status": "unavailable" if hard_reason == "content_sha256_mismatch" else "blocked",
                "reason": "local_metadata_gap",
                "blocks_download": True,
                "operations": [],
                "diagnostics": [{"document_id": ref.document_id, "reason": hard_reason}],
            }
            assert svc.coordinator._local_block_defers_to_post_discovery(pinned_req, local_hard) is False
            monkeypatch.setattr(
                "company_wiki.source_catalog.acquisition.prepare_local_source_operation",
                lambda *args, _local=local_hard, **kwargs: _local,
            )
            if hard_reason == "content_sha256_mismatch":
                with pytest.raises(SourceReadError, match="content_sha256_mismatch"):
                    svc.ensure(pinned_req)
            else:
                res = svc.ensure(pinned_req)
                assert res.status is SourceEnsureStatus.MISSING
                assert hard_reason in res.acquisition.local_preparation["causes"]
            assert adapter.discover_calls == 0 and adapter.fetch_calls == 0
    finally:
        catalog.close()


def test_r1_p2_3_hk_prospectus_rejects_explicit_fiscal_period() -> None:
    """HK prospectus discovery returns [] only when both form_type and fiscal_period are unset."""

    class _NeverCalledClient:
        def resolve_company(self, *args, **kwargs):
            raise AssertionError("client must not be called")

        def list_report_candidates(self, *args, **kwargs):
            raise AssertionError("client must not be called")

    unpinned_hk = SourceRequest(
        entity="腾讯控股",
        market="HK",
        security_id="00700",
        document_kind="prospectus",
        as_of_date="2026-12-13",
        mode="latest_as_of",
        allow_download=False,
    )
    assert discover_hk(unpinned_hk, _NeverCalledClient(), query_type=SimpleNamespace) == []

    with pytest.raises(DayuBridgeError) as exc_info:
        discover_hk(
            replace(unpinned_hk, fiscal_period="FY"),
            _NeverCalledClient(),
            query_type=SimpleNamespace,
        )
    assert exc_info.value.error_code == "unsupported_hk_period"
