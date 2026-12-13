"""Contract tests for Wave D2 residual download gates, ceilings, and live-date reads.

Covers:
1. Unpinned exact (mode="exact" and default mode=None) and latest_as_of downloads
   passing local scan limits and strictly unrelated non-target metadata noise,
   while staying 100% fail-closed on target-period conflicts, malformed
   diagnostics, lookup errors, tampering, wrong-issuer, root admission denial,
   and ambiguity.
2. Raised 100 MiB default download budget (preserving explicit caller caps),
   100 MB / 120s legacy CN PDF recovery ceiling (preserving >100 MB refusal),
   aligned >128 MiB byte caps in official_source_command and official_json_subject,
   and unchanged 256 MiB LocalPrepareLimits.max_bytes.
3. Live/current reads (as_of_date >= today_utc) restoring and querying undated
   filings without publication_date_unknown blocks while keeping historical
   Point-in-Time backtests (as_of_date < today_utc) and same-period undated
   ambiguity strictly enforced.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

import pymupdf as fitz
import pytest

from company_wiki.source_catalog import (
    CatalogConfig,
    RootSpec,
    SourceCatalog,
    SourceReadError,
    SourceRef,
    SourceVersionReader,
)
from company_wiki.source_catalog.acquisition import (
    AcquisitionCoordinator,
    AcquisitionStatus,
    AdapterRegistry,
    DownloadCandidate,
    DownloadReceipt,
)
from company_wiki.source_catalog.acquisition_journal import AcquisitionJournal
from company_wiki.source_catalog.acquisition_service import SourceAcquisitionService
from company_wiki.source_catalog.assertion_service import restore_document_facts
from company_wiki.source_catalog.canonical_writer import CanonicalSourceWriter
from company_wiki.source_catalog.cn_primary_issuer import MAX_BYTES as CN_MAX_BYTES
from company_wiki.source_catalog.download_budget import (
    DEFAULT_RESPONSE_BYTES,
    AcquisitionBudget,
    AcquisitionLimits,
)
from company_wiki.source_catalog.local_inventory import observe_document
from company_wiki.source_catalog.local_prepare_limits import LocalPrepareLimits
from company_wiki.source_catalog.official_json_subject import (
    SourceSubjectError,
    validate_import_request_v2,
)
from company_wiki.source_catalog import official_source_command
from company_wiki.source_catalog.public_legacy_source_recovery import (
    recover_legacy_source,
)
from company_wiki.source_catalog.qualification import latest_source_index
from company_wiki.source_catalog.resolver import SourceRequest
from company_wiki.source_catalog.security_identity import (
    SecurityMasterStore,
    SecurityRecord,
)
from company_wiki.source_catalog.store import retire_document


def _pdf_bytes(text: str) -> bytes:
    with fitz.open() as pdf:
        pdf.new_page().insert_text((30, 40), text)
        return pdf.tobytes(no_new_id=True)


class _AnnualAdapter:
    name = "wave-d2-fixture"
    version = "1.0.0"
    supports_acquisition_budget = True

    def __init__(self, *, year: int = 2026, period: str = "FY", filing_date: str = "2026-04-15") -> None:
        self.year = year
        self.period = period
        self.filing_date = filing_date
        self.discover_calls = 0
        self.fetch_calls = 0

    def discover(self, request: SourceRequest):
        self.discover_calls += 1
        year = request.fiscal_year or self.year
        period = request.fiscal_period or self.period
        return (
            DownloadCandidate(
                candidate_id=f"d2:{request.market}:{year}:{period}",
                provider="fixture",
                provider_document_id=f"{request.market}-{year}-{period}",
                market=request.market or "HK",
                entity=request.entity,
                title=f"{request.entity} {year} {period} Annual Report",
                source_url=f"https://example.test/{request.market}/{year}/{period}.pdf",
                document_kind=request.document_kind,
                fiscal_year=year,
                fiscal_period=period,
                form_type=request.document_kind,
                filing_date=self.filing_date,
                language="en",
                security_id=request.security_id,
            ),
        )

    def discover_bounded(self, request: SourceRequest, budget: AcquisitionBudget):
        budget.ensure_open()
        return self.discover(request)

    def fetch(self, candidate: DownloadCandidate, staging_dir: Path) -> DownloadReceipt:
        self.fetch_calls += 1
        staging_dir.mkdir(parents=True, exist_ok=True)
        body = _pdf_bytes(f"{candidate.entity} {candidate.fiscal_year} {candidate.fiscal_period}")
        staged = staging_dir / "original.pdf"
        staged.write_bytes(body)
        return DownloadReceipt(
            candidate_id=candidate.candidate_id,
            provider=candidate.provider,
            provider_document_id=candidate.provider_document_id,
            source_url=candidate.source_url,
            staged_path=str(staged),
            content_sha256=hashlib.sha256(body).hexdigest(),
            byte_size=len(body),
            mime_type="application/pdf",
            retrieved_at="2026-12-13T00:00:00Z",
            http_status=200,
            adapter_name=self.name,
            adapter_version=self.version,
        )

    def fetch_bounded(
        self, candidate: DownloadCandidate, staging_dir: Path, budget: AcquisitionBudget
    ) -> DownloadReceipt:
        budget.ensure_open()
        receipt = self.fetch(candidate, staging_dir)
        budget.consume_response_bytes(receipt.byte_size)
        return receipt


def _make_catalog(tmp_path: Path, *, market: str = "HK", security_id: str = "01234") -> SourceCatalog:
    companies = tmp_path / "companies"
    companies.mkdir(exist_ok=True)
    catalog = SourceCatalog(
        CatalogConfig(
            project_root=tmp_path,
            catalog_dir=tmp_path / ".source_catalog",
            roots=(RootSpec("company_raw", companies, "company_raw", adapter_id="company_raw_v1"),),
        )
    )
    catalog.scan()
    master = SecurityMasterStore(catalog.config.catalog_dir / "security_master")
    master.write_market(
        market,
        (
            SecurityRecord(
                "Acme",
                market,
                "HKEX" if market == "HK" else "SSE",
                security_id,
                security_id,
                (),
                True,
                "official",
                "https://official.example/securities",
                f"issuer-{security_id}",
                {},
            ),
        ),
        retrieved_at="2026-12-01T00:00:00Z",
        sources=("official",),
    )
    return catalog


def _make_service(catalog: SourceCatalog, adapter: _AnnualAdapter) -> SourceAcquisitionService:
    coordinator = AcquisitionCoordinator(
        catalog=catalog,
        adapters=AdapterRegistry(cn=adapter, hk=adapter, us=adapter),
        staging_root=catalog.config.catalog_dir / "staging",
    )
    return SourceAcquisitionService(
        coordinator=coordinator,
        writer=CanonicalSourceWriter(catalog),
        journal=AcquisitionJournal(catalog.config.catalog_dir),
    )


def _seed_local_doc(
    catalog: SourceCatalog,
    *,
    filename: str,
    body: bytes,
    sidecar: dict | None = None,
    facts: dict | None = None,
) -> SourceRef:
    folder = catalog.config.roots[0].path / "Acme"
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
    ref = SourceRef(
        document_id=row["document_id"],
        source_id=row["source_id"],
        content_sha256=row["content_sha256"],
        byte_size=int(row["byte_size"]),
        mime_type=str(row["mime_type"]),
    )
    if facts is not None:
        evidence = {
            key: {"locator": f"fixture:/{key}", "value": value}
            for key, value in facts.items()
        }
        catalog.record_source_facts(ref=ref, facts=facts, evidence=evidence)
    return ref


# ---------------------------------------------------------------------------
# Target 1: Unpinned exact & latest_as_of unrelated-noise pass-through
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["exact", None, "latest_as_of"])
@pytest.mark.parametrize("scan_reason", ["local_prepare_deadline", "local_candidate_limit"])
def test_unpinned_exact_and_latest_downloads_pass_local_scan_limits(
    tmp_path, monkeypatch, mode, scan_reason
) -> None:
    catalog = _make_catalog(tmp_path)
    try:
        local_reply = {
            "schema_version": "local-source-prepare/1",
            "status": "unavailable",
            "reason": scan_reason,
            "source_ref": None,
            "blocks_download": True,
            "operations": [],
            "diagnostics": [],
            "download_events": 0,
        }
        monkeypatch.setattr(
            "company_wiki.source_catalog.acquisition.prepare_local_source_operation",
            lambda *args, **kwargs: dict(local_reply),
        )
        adapter = _AnnualAdapter(year=2026)
        coordinator = AcquisitionCoordinator(
            catalog=catalog,
            adapters=AdapterRegistry(adapter, adapter, adapter),
            staging_root=catalog.config.catalog_dir / "staging",
        )
        req = SourceRequest(
            entity="Acme",
            market="HK",
            security_id="01234",
            document_kind="annual_report",
            fiscal_year=None if mode == "latest_as_of" else 2026,
            fiscal_period=None if mode == "latest_as_of" else "FY",
            as_of_date="2026-12-13",
            mode=mode,
            allow_download=True,
        )
        decision = coordinator.select_for_ensure(req)
        assert decision.result.status is AcquisitionStatus.SELECTED, decision.result.to_dict()
        assert adapter.discover_calls == 1 and adapter.fetch_calls == 0

        # Read-only latest_as_of (allow_download=False) must remain blocked.
        readonly = replace(req, allow_download=False)
        blocked = coordinator.select_for_ensure(readonly)
        assert blocked.result.status is AcquisitionStatus.MISSING
        assert blocked.result.local_preparation["blocks_download"] is True
    finally:
        catalog.close()


@pytest.mark.parametrize("mode", ["exact", None, "latest_as_of"])
def test_unpinned_exact_and_latest_pass_unrelated_local_noise_end_to_end(tmp_path, mode) -> None:
    """An unrelated unlabeled CN PDF in the issuer directory must not veto downloading the target."""
    catalog = _make_catalog(tmp_path, market="CN", security_id="600999")
    try:
        # Unrelated local PDF with no recognizable periodic cover (document_kind="other").
        unrelated = _pdf_bytes("Acme product catalog brochure with no periodic cover")
        folder = catalog.config.roots[0].path / "Acme"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "brochure.pdf").write_bytes(unrelated)
        catalog.scan()

        adapter = _AnnualAdapter(year=2026, period="FY", filing_date="2026-04-20")
        svc = _make_service(catalog, adapter)
        req = SourceRequest(
            entity="Acme",
            market="CN",
            security_id="600999",
            document_kind="annual_report",
            fiscal_year=None if mode == "latest_as_of" else 2026,
            fiscal_period=None if mode == "latest_as_of" else "FY",
            as_of_date="2026-12-13",
            mode=mode,
            allow_download=True,
        )
        result = svc.ensure(req)
        assert result.status.value == "imported", result.to_dict()
        assert adapter.discover_calls == 1 and adapter.fetch_calls == 1
        assert (folder / "brochure.pdf").read_bytes() == unrelated
    finally:
        catalog.close()


@pytest.mark.parametrize("mode", ["exact", None, "latest_as_of"])
def test_unpinned_downloads_block_fail_closed_on_same_target_period_conflict(tmp_path, mode) -> None:
    """If an indexed local document explicitly matches the target period, noise pass-through stays fail-closed."""
    catalog = _make_catalog(tmp_path)
    try:
        ref = _seed_local_doc(
            catalog,
            filename="2026-conflict.txt",
            body=b"existing local 2026 annual report body",
            sidecar={
                "company_name": "Acme",
                "market": "HK",
                "security_id": "01234",
                "document_kind": "annual_report",
                "fiscal_year": 2026,
                "fiscal_period": "FY",
            },
            facts={
                "entity": "Acme",
                "market": "HK",
                "security_id": "01234",
                "document_kind": "annual_report",
                "fiscal_year": 2026,
                "fiscal_period": "FY",
                "published_date": None,
            },
        )
        local_gap = {
            "schema_version": "local-source-prepare/1",
            "status": "blocked",
            "reason": "local_metadata_gap",
            "source_ref": None,
            "blocks_download": True,
            "operations": [],
            "diagnostics": [
                {
                    "document_id": ref.document_id,
                    "reason": "local_metadata_incomplete",
                    "status": "blocked",
                }
            ],
            "download_events": 0,
        }
        adapter = _AnnualAdapter(year=2026, period="FY", filing_date="2026-04-20")
        coordinator = AcquisitionCoordinator(
            catalog=catalog,
            adapters=AdapterRegistry(adapter, adapter, adapter),
            staging_root=catalog.config.catalog_dir / "staging",
        )
        # Historical PIT backtest keeps the undated 2026 doc out of direct reuse so
        # _prepare_local is reached; verify exact/latest_as_of catch the period conflict.
        req = SourceRequest(
            entity="Acme",
            market="HK",
            security_id="01234",
            document_kind="annual_report",
            fiscal_year=None if mode == "latest_as_of" else 2026,
            fiscal_period=None if mode == "latest_as_of" else "FY",
            as_of_date="2026-06-30",
            mode=mode,
            allow_download=True,
        )
        # Check exact conflict directly against coordinator gate.
        discovered = coordinator.target_request(req, adapter.discover(req)[0])
        assert coordinator._local_block_allows_exact_download(discovered, local_gap) is False
        if mode != "latest_as_of":
            assert coordinator._local_block_defers_to_post_discovery(req, local_gap) is False
    finally:
        catalog.close()


@pytest.mark.parametrize("mode", ["exact", None, "latest_as_of"])
@pytest.mark.parametrize(
    "bad_local",
    [
        {"status": "blocked", "reason": "local_metadata_gap", "blocks_download": True, "diagnostics": []},
        {"status": "blocked", "reason": "local_metadata_gap", "blocks_download": True, "diagnostics": "malformed"},
        {"status": "blocked", "reason": "local_metadata_gap", "blocks_download": True, "diagnostics": [None]},
        {
            "status": "blocked",
            "reason": "local_metadata_gap",
            "blocks_download": True,
            "diagnostics": [{"reason": "local_metadata_incomplete"}],
        },
        {
            "status": "blocked",
            "reason": "local_metadata_gap",
            "blocks_download": True,
            "diagnostics": [{"document_id": 12345, "reason": "local_metadata_incomplete"}],
        },
        {
            "status": "blocked",
            "reason": "local_metadata_gap",
            "blocks_download": True,
            "diagnostics": [{"source_ref": "not-a-dict", "reason": "local_candidate_scope_unresolved"}],
        },
        {
            "status": "blocked",
            "reason": "local_metadata_gap",
            "blocks_download": True,
            "diagnostics": [
                {
                    "document_id": "urn:company-wiki:document:sha256:" + "f" * 64,
                    "reason": "local_metadata_incomplete",
                }
            ],
        },
        {
            "status": "blocked",
            "reason": "local_metadata_gap",
            "blocks_download": True,
            "diagnostics": [
                {
                    "document_id": "urn:company-wiki:document:sha256:" + "1" * 64,
                    "reason": "primary_issuer_conflict",
                }
            ],
        },
        {
            "status": "ambiguous",
            "reason": "local_metadata_gap",
            "blocks_download": True,
            "diagnostics": [{"reason": "inactive_issuer"}],
        },
        {
            "status": "blocked",
            "reason": "root_admission_denied",
            "blocks_download": True,
            "diagnostics": [],
        },
        {
            "status": "blocked",
            "reason": "primary_issuer_conflict",
            "blocks_download": True,
            "diagnostics": [],
        },
    ],
)
def test_unpinned_downloads_fail_closed_on_malformed_or_serious_blocks(
    tmp_path, monkeypatch, mode, bad_local
) -> None:
    catalog = _make_catalog(tmp_path)
    try:
        monkeypatch.setattr(
            "company_wiki.source_catalog.acquisition.prepare_local_source_operation",
            lambda *args, **kwargs: {
                "schema_version": "local-source-prepare/1",
                "source_ref": None,
                "operations": [],
                "download_events": 0,
                **bad_local,
            },
        )
        adapter = _AnnualAdapter()
        coordinator = AcquisitionCoordinator(
            catalog=catalog,
            adapters=AdapterRegistry(adapter, adapter, adapter),
            staging_root=catalog.config.catalog_dir / "staging",
        )
        req = SourceRequest(
            entity="Acme",
            market="HK",
            security_id="01234",
            document_kind="annual_report",
            fiscal_year=None if mode == "latest_as_of" else 2026,
            fiscal_period=None if mode == "latest_as_of" else "FY",
            as_of_date="2026-12-13",
            mode=mode,
            allow_download=True,
        )
        decision = coordinator.select_for_ensure(req)
        assert decision.result.status in {AcquisitionStatus.MISSING, AcquisitionStatus.AMBIGUOUS}
        assert decision.result.local_preparation["blocks_download"] is True
        assert adapter.discover_calls == 0 and adapter.fetch_calls == 0
    finally:
        catalog.close()


def test_lookup_error_in_diagnostic_period_check_fails_closed(tmp_path, monkeypatch) -> None:
    catalog = _make_catalog(tmp_path)
    try:
        ref = _seed_local_doc(catalog, filename="unrelated.pdf", body=_pdf_bytes("Brochure"))
        monkeypatch.setattr(
            catalog.reader,
            "exact_source_version",
            lambda _doc_id: (_ for _ in ()).throw(sqlite3.OperationalError("db locked")),
        )
        adapter = _AnnualAdapter()
        coordinator = AcquisitionCoordinator(
            catalog=catalog,
            adapters=AdapterRegistry(adapter, adapter, adapter),
            staging_root=catalog.config.catalog_dir / "staging",
        )
        req = SourceRequest(
            entity="Acme",
            market="HK",
            security_id="01234",
            document_kind="annual_report",
            fiscal_year=2026,
            fiscal_period="FY",
            as_of_date="2026-12-13",
            mode="exact",
            allow_download=True,
        )
        local_gap = {
            "status": "blocked",
            "reason": "local_metadata_gap",
            "blocks_download": True,
            "diagnostics": [{"document_id": ref.document_id, "reason": "local_metadata_incomplete"}],
        }
        assert coordinator._local_block_allows_exact_download(req, local_gap) is False
    finally:
        catalog.close()


def test_discovery_serious_issuer_conflict_is_not_masked_by_earlier_noise(tmp_path) -> None:
    """When _discover_source_groups sees both benign noise and a wrong-issuer conflict, it blocks fail-closed."""
    from unit.test_local_source_boundaries import NAME, cn_lake, original_with_text

    catalog, raw = cn_lake(tmp_path)
    try:
        folder = raw / NAME
        folder.mkdir(parents=True, exist_ok=True)
        # File A (sorts first): benign unlabeled brochure -> local_metadata_incomplete.
        (folder / "a-brochure.pdf").write_bytes(original_with_text(NAME + "\nProduct overview").data)
        # File B (sorts second): wrong security code -> primary_issuer_conflict.
        (folder / "b-wrong-issuer.pdf").write_bytes(
            original_with_text(NAME + "\n2026年半年度报告\n证券代码：600123").data
        )
        adapter = _AnnualAdapter(year=2026, period="H1", filing_date="2026-08-20")
        svc = _make_service(catalog, adapter)
        req = SourceRequest(
            entity=NAME,
            market="CN",
            security_id="600999",
            document_kind="semi_annual_report",
            fiscal_year=2026,
            fiscal_period="H1",
            as_of_date="2026-12-13",
            mode="exact",
            allow_download=True,
        )
        result = svc.ensure(req)
        assert result.status.value == "missing", result.to_dict()
        assert result.acquisition.local_preparation["blocks_download"] is True
        assert result.acquisition.local_preparation["reason"] == "primary_issuer_conflict"
        assert adapter.discover_calls == 0 and adapter.fetch_calls == 0
    finally:
        catalog.close()


# ---------------------------------------------------------------------------
# Target 2: 100 MiB default download budget, 100 MB legacy recovery, >128 MiB caps
# ---------------------------------------------------------------------------


def test_default_response_bytes_is_100_mib_while_explicit_limits_remain_enforced() -> None:
    assert DEFAULT_RESPONSE_BYTES == 100 * 1024 * 1024
    assert LocalPrepareLimits().max_bytes == 268435456

    default_budget = AcquisitionLimits().start_budget(AcquisitionLimits(), default_seconds=30.0)
    assert default_budget.max_response_bytes == 100 * 1024 * 1024

    explicit_budget = AcquisitionLimits().start_budget(
        AcquisitionLimits(max_response_bytes=8 * 1024 * 1024), default_seconds=30.0
    )
    assert explicit_budget.max_response_bytes == 8 * 1024 * 1024

    operator_capped = AcquisitionLimits(max_response_bytes=32 * 1024 * 1024).start_budget(
        AcquisitionLimits(max_response_bytes=64 * 1024 * 1024), default_seconds=30.0
    )
    assert operator_capped.max_response_bytes == 32 * 1024 * 1024


def test_legacy_recovery_ceiling_raised_to_100_mb_and_120s_while_rejecting_over_100_mb(
    tmp_path, monkeypatch
) -> None:
    from company_wiki.source_catalog import public_legacy_source_recovery as recovery_mod
    from contract.test_public_legacy_source_recovery import build as build_recovery_fixture

    assert CN_MAX_BYTES == 100_000_000
    catalog, original, ref, request = build_recovery_fixture(tmp_path)
    try:
        captured_limits: list[LocalPrepareLimits] = []
        orig_budget_cls = recovery_mod.LocalReadBudget

        def spy_budget(limits: LocalPrepareLimits):
            captured_limits.append(limits)
            return orig_budget_cls(limits)

        monkeypatch.setattr(recovery_mod, "LocalReadBudget", spy_budget)
        preview = recover_legacy_source(catalog, request, operation="preview")
        assert preview["status"] == "ready_to_restore"
        assert len(captured_limits) == 1
        assert captured_limits[0].timeout_seconds == 120.0
        assert captured_limits[0].max_bytes >= 100_000_000

        # A >16 MB CN PDF (e.g. ~17 MB, <= 100 MB cap) passes both the recovery
        # size gate and cn_primary_issuer.pdf_text_pages(data) end-to-end.
        padded_pdf = original.read_bytes() + b"\n%" + (b"0" * 17_000_000) + b"\n"
        assert 16_000_000 < len(padded_pdf) <= 100_000_000
        large_sha = hashlib.sha256(padded_pdf).hexdigest()
        large_ref = replace(ref, byte_size=len(padded_pdf), content_sha256=large_sha)
        monkeypatch.setattr(recovery_mod, "_exact_candidate", lambda _cat, _req: large_ref)
        monkeypatch.setattr(
            recovery_mod,
            "verify_registered_original",
            lambda _cat, _ref, budget=None: type("Orig", (), {"data": padded_pdf, "ref": large_ref})(),
        )
        preview_17mb = recover_legacy_source(catalog, request, operation="preview")
        assert preview_17mb["status"] == "ready_to_restore"

        # A >100 MB CN PDF is still refused with recovery_native_cn_pdf_required.
        too_large_ref = replace(ref, byte_size=100_000_001)
        monkeypatch.setattr(recovery_mod, "_exact_candidate", lambda _cat, _req: too_large_ref)
        with pytest.raises(SourceReadError, match="recovery_native_cn_pdf_required"):
            recover_legacy_source(catalog, request, operation="preview")
    finally:
        catalog.close()


def test_official_import_command_and_v2_subject_align_above_128_mib(tmp_path, monkeypatch) -> None:
    # official_json_subject.validate_import_request_v2 accepts >128 MiB caps.
    large_cap = 200 * 1024 * 1024
    validated = validate_import_request_v2(
        {
            "schema_version": "official-source-import-request/2",
            "request_id": "wave-d2-large-cap",
            "max_bytes": large_cap,
            "content_sha256": "a" * 64,
            "mime_type": "application/json",
            "source_subject": {"kind": "unattributed"},
            "capture_receipt": {
                "capture_method": "local_document",
                "tool_name": "t",
                "tool_call_id": "c",
                "captured_at": "2026-12-13T00:00:00Z",
                "response_bytes": 10,
                "content_sha256": "a" * 64,
            },
        }
    )
    assert validated.max_bytes == large_cap

    for bad_cap in (0, -1, True, "1024", None):
        with pytest.raises(SourceSubjectError, match="invalid_byte_cap"):
            validate_import_request_v2(
                {
                    "schema_version": "official-source-import-request/2",
                    "request_id": "wave-d2-bad-cap",
                    "max_bytes": bad_cap,
                    "content_sha256": "a" * 64,
                    "mime_type": "application/json",
                    "source_subject": {"kind": "unattributed"},
                    "capture_receipt": {
                        "capture_method": "local_document",
                        "tool_name": "t",
                        "tool_call_id": "c",
                        "captured_at": "2026-12-13T00:00:00Z",
                        "response_bytes": 10,
                        "content_sha256": "a" * 64,
                    },
                }
            )

    # official_source_command import accepts max_bytes > 128 MiB (aligned with official_source_flow).
    payload = b"<html><h1>Acme</h1><p>Official release.</p></html>"
    input_file = tmp_path / "release.html"
    input_file.write_bytes(payload)
    cfg = tmp_path / "config" / "source_catalog.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text('schema_version: "1.0"\ncatalog_dir: "cat"\nroots: []\n', encoding="utf-8")
    req_file = tmp_path / "req.json"
    req_file.write_text(
        json.dumps(
            {
                "schema_version": "official-source-import-request/1",
                "request_id": "cmd-large-cap",
                "max_bytes": large_cap,
                "content_sha256": hashlib.sha256(payload).hexdigest(),
                "mime_type": "text/html",
            }
        ),
        encoding="utf-8",
    )
    called: list[int] = []
    monkeypatch.setattr(official_source_command, "load_catalog_config", lambda *a, **k: object())
    monkeypatch.setattr(
        official_source_command,
        "SourceCatalog",
        lambda _cfg: type("C", (), {"close": lambda self: None})(),
    )

    def fake_import(_catalog, *, original, request):
        called.append(request["max_bytes"])
        return {"status": "imported_new", "bytes": len(original)}

    monkeypatch.setattr(official_source_command, "import_official_source", fake_import)
    rc = official_source_command.execute(
        ["--operation", "import", "--config", str(cfg), "--request", str(req_file), "--input-file", str(input_file)]
    )
    assert rc == 0 and called == [large_cap]

    # Non-positive caps remain rejected.
    req_file.write_text(json.dumps({"max_bytes": 0}), encoding="utf-8")
    assert (
        official_source_command.execute(
            ["--operation", "import", "--config", str(cfg), "--request", str(req_file), "--input-file", str(input_file)]
        )
        != 0
    )


# ---------------------------------------------------------------------------
# Target 3: Live restore/query of undated filings vs historical PIT backtests
# ---------------------------------------------------------------------------


def test_restore_document_facts_allows_live_undated_and_blocks_historical_pit(tmp_path) -> None:
    catalog = _make_catalog(tmp_path)
    try:
        ref = _seed_local_doc(
            catalog,
            filename="undated-annual.pdf",
            body=_pdf_bytes("Acme 2025 Annual Report"),
            sidecar={
                "company_name": "Acme",
                "market": "HK",
                "security_id": "01234",
                "document_kind": "annual_report",
                "fiscal_year": 2025,
                "fiscal_period": "FY",
            },
        )
        retire_document(
            catalog.store,
            document_id=ref.document_id,
            reason="source_metadata_insufficient",
            created_by="test-governance",
        )
        obs = observe_document(catalog, ref.document_id)
        facts = {
            "entity": "Acme",
            "market": "HK",
            "security_id": "01234",
            "document_kind": "annual_report",
            "fiscal_year": 2025,
            "fiscal_period": "FY",
            "published_date": None,
        }
        evidence = {
            key: {"locator": f"fixture:/{key}", "value": value}
            for key, value in facts.items()
        }
        today = datetime.now(timezone.utc).date()
        yesterday = (today - timedelta(days=1)).isoformat()

        # Historical PIT backtest (< today) stays strict without availability proof.
        with pytest.raises(SourceReadError, match="publication_date_unknown"):
            restore_document_facts(
                catalog,
                ref=ref,
                facts=facts,
                evidence=evidence,
                retirement_observation=obs,
                as_of_date=yesterday,
            )
        # Omitted as_of_date without availability proof also stays fail-closed.
        with pytest.raises(SourceReadError, match="publication_date_unknown"):
            restore_document_facts(
                catalog,
                ref=ref,
                facts=facts,
                evidence=evidence,
                retirement_observation=obs,
            )

        # Live/current read (as_of_date >= today) restores cleanly without publication_date_unknown.
        restored = restore_document_facts(
            catalog,
            ref=ref,
            facts=facts,
            evidence=evidence,
            retirement_observation=obs,
            as_of_date=today.isoformat(),
        )
        assert restored["status"] == "restored"

        reader = SourceVersionReader(catalog)
        live_query = reader.query_local(
            SourceRequest(
                entity="Acme",
                market="HK",
                security_id="01234",
                document_kind="annual_report",
                fiscal_year=2025,
                fiscal_period="FY",
                as_of_date=today.isoformat(),
            )
        )
        assert live_query.status == "found" and live_query.matches == (ref,)

        pit_query = reader.query_local(
            SourceRequest(
                entity="Acme",
                market="HK",
                security_id="01234",
                document_kind="annual_report",
                fiscal_year=2025,
                fiscal_period="FY",
                as_of_date=yesterday,
            )
        )
        assert pit_query.status == "not_found" and pit_query.matches == ()
        assert pit_query.excluded_candidates[0]["qualification"]["publication_status"] == "unknown"
    finally:
        catalog.close()


def test_latest_source_index_handles_undated_older_or_sole_period_without_losing_same_period_ambiguity(
    tmp_path,
) -> None:
    # Undated older period does not block newer period (both verified and legacy).
    assert (
        latest_source_index(
            [
                {"fiscal_year": 2024, "fiscal_period": "FY", "scope_verified": True, "published_date": None, "source_id": "a"},
                {"fiscal_year": 2025, "fiscal_period": "FY", "scope_verified": True, "published_date": "2026-03-20", "source_id": "b"},
            ]
        )
        == 1
    )
    assert (
        latest_source_index(
            [
                {"fiscal_year": 2024, "fiscal_period": "FY", "scope_verified": False, "published_date": None, "source_id": "a"},
                {"fiscal_year": 2025, "fiscal_period": "FY", "scope_verified": False, "published_date": "2026-03-20", "source_id": "b"},
            ]
        )
        == 1
    )
    assert (
        latest_source_index(
            [
                {"fiscal_year": 2024, "fiscal_period": "FY", "scope_verified": False, "published_date": "2025-03-20", "source_id": "a"},
                {"fiscal_year": 2025, "fiscal_period": "FY", "scope_verified": False, "published_date": None, "source_id": "b"},
            ]
        )
        == 1
    )
    # Sole proven undated period resolves cleanly.
    assert (
        latest_source_index(
            [{"fiscal_year": 2025, "fiscal_period": "FY", "scope_verified": True, "published_date": None, "source_id": "only"}]
        )
        == 0
    )
    # Two versions of the SAME period without dates remain strictly ambiguous.
    assert (
        latest_source_index(
            [
                {"fiscal_year": 2025, "fiscal_period": "FY", "scope_verified": False, "published_date": None, "source_id": "a"},
                {"fiscal_year": 2025, "fiscal_period": "FY", "scope_verified": False, "published_date": "2026-03-20", "source_id": "b"},
            ]
        )
        is None
    )
    assert (
        latest_source_index(
            [
                {"fiscal_year": 2025, "fiscal_period": "FY", "scope_verified": True, "published_date": None, "source_id": "a"},
                {"fiscal_year": 2025, "fiscal_period": "FY", "scope_verified": True, "published_date": None, "source_id": "b"},
            ]
        )
        is None
    )

    # Real catalog live latest_as_of query: undated older 2024 + 2025 picks 2025 cleanly.
    catalog = _make_catalog(tmp_path)
    try:
        _seed_local_doc(
            catalog,
            filename="2024-annual.pdf",
            body=_pdf_bytes("Acme 2024 Annual Report"),
            sidecar={
                "company_name": "Acme",
                "market": "HK",
                "security_id": "01234",
                "document_kind": "annual_report",
                "fiscal_year": 2024,
                "fiscal_period": "FY",
            },
        )
        ref_2025 = _seed_local_doc(
            catalog,
            filename="2025-annual.pdf",
            body=_pdf_bytes("Acme 2025 Annual Report"),
            sidecar={
                "company_name": "Acme",
                "market": "HK",
                "security_id": "01234",
                "document_kind": "annual_report",
                "fiscal_year": 2025,
                "fiscal_period": "FY",
                "filing_date": "2026-03-20",
            },
        )
        today = datetime.now(timezone.utc).date().isoformat()
        query = SourceVersionReader(catalog).query_local(
            SourceRequest(
                entity="Acme",
                market="HK",
                security_id="01234",
                document_kind="annual_report",
                as_of_date=today,
                mode="latest_as_of",
            )
        )
        assert query.status == "found" and query.matches == (ref_2025,), query
    finally:
        catalog.close()


# ---------------------------------------------------------------------------
# Audit R1 regression tests (P0, P1-2, P1-3, P1-4, P2-5)
# ---------------------------------------------------------------------------


def test_p0_unasserted_sidecar_matching_target_period_fails_closed(tmp_path) -> None:
    """An unasserted .source.json sidecar (NO record_source_facts) matching the target period blocks fail-closed."""
    catalog = _make_catalog(tmp_path)
    try:
        # Unasserted sidecarred doc declaring the exact target period 2026 FY.
        same_ref = _seed_local_doc(
            catalog,
            filename="2026-unasserted.txt",
            body=b"unasserted local 2026 annual report",
            sidecar={
                "company_name": "Acme",
                "market": "HK",
                "security_id": "01234",
                "document_kind": "annual_report",
                "fiscal_year": 2026,
                "fiscal_period": "FY",
            },
            facts=None,
        )
        # Unasserted sidecarred doc declaring a DIFFERENT year (2024 FY).
        other_ref = _seed_local_doc(
            catalog,
            filename="2024-unasserted.txt",
            body=b"unasserted local 2024 annual report",
            sidecar={
                "company_name": "Acme",
                "market": "HK",
                "security_id": "01234",
                "document_kind": "annual_report",
                "fiscal_year": 2024,
                "fiscal_period": "FY",
            },
            facts=None,
        )
        assert catalog.store.fetchone("SELECT COUNT(*) n FROM source_metadata_assertions")["n"] == 0

        adapter = _AnnualAdapter(year=2026, period="FY")
        coordinator = AcquisitionCoordinator(
            catalog=catalog,
            adapters=AdapterRegistry(adapter, adapter, adapter),
            staging_root=catalog.config.catalog_dir / "staging",
        )
        req = SourceRequest(
            entity="Acme",
            market="HK",
            security_id="01234",
            document_kind="annual_report",
            fiscal_year=2026,
            fiscal_period="FY",
            as_of_date="2026-12-13",
            mode="exact",
            allow_download=True,
        )
        # Exact target period unasserted sidecar -> matches target -> MUST block!
        assert coordinator._diagnostic_matches_target_period(same_ref.document_id, req) is True
        same_local = {
            "status": "blocked",
            "reason": "local_metadata_gap",
            "blocks_download": True,
            "diagnostics": [{"document_id": same_ref.document_id, "reason": "local_metadata_incomplete"}],
        }
        assert coordinator._local_block_allows_exact_download(req, same_local) is False

        # Different year unasserted sidecar -> does NOT match target -> allowed!
        assert coordinator._diagnostic_matches_target_period(other_ref.document_id, req) is False
        other_local = {
            "status": "blocked",
            "reason": "local_metadata_gap",
            "blocks_download": True,
            "diagnostics": [{"document_id": other_ref.document_id, "reason": "local_metadata_incomplete"}],
        }
        assert coordinator._local_block_allows_exact_download(req, other_local) is True
    finally:
        catalog.close()


@pytest.mark.parametrize("corrupt_json", ["{corrupt", "[]", '{"r4_provenance":"bad"}'])
def test_p0_corrupt_or_disputed_metadata_json_fails_closed(tmp_path, corrupt_json) -> None:
    """Corrupt metadata_json or disputed period declarations must fail closed."""
    catalog = _make_catalog(tmp_path)
    try:
        ref = _seed_local_doc(catalog, filename="brochure.pdf", body=_pdf_bytes("Brochure"))
        with catalog.store.transaction() as conn:
            conn.execute(
                "UPDATE documents SET metadata_json=? WHERE document_id=?",
                (corrupt_json, ref.document_id),
            )
        adapter = _AnnualAdapter()
        coordinator = AcquisitionCoordinator(
            catalog=catalog,
            adapters=AdapterRegistry(adapter, adapter, adapter),
            staging_root=catalog.config.catalog_dir / "staging",
        )
        req = SourceRequest(
            entity="Acme",
            market="HK",
            security_id="01234",
            document_kind="annual_report",
            fiscal_year=2026,
            fiscal_period="FY",
            as_of_date="2026-12-13",
            mode="exact",
            allow_download=True,
        )
        assert coordinator._diagnostic_matches_target_period(ref.document_id, req) is True
    finally:
        catalog.close()


def test_p0_disputed_fiscal_year_and_same_year_null_period_fail_closed(tmp_path) -> None:
    """Disputed r4_provenance period fields and same-year fiscal_period=None must both fail closed."""
    catalog = _make_catalog(tmp_path)
    try:
        # 1. Same-year unasserted sidecar with fiscal_period=None (fiscal_period_unresolved).
        null_period_ref = _seed_local_doc(
            catalog,
            filename="2026-quarter-unknown.txt",
            body=b"quarterly report 2026 with unresolved period",
            sidecar={
                "company_name": "Acme",
                "market": "HK",
                "security_id": "01234",
                "document_kind": "quarterly_report",
                "fiscal_year": 2026,
                "fiscal_period": None,
            },
            facts=None,
        )
        # 2. Disputed fiscal_year in r4_provenance.
        disputed_ref = _seed_local_doc(
            catalog,
            filename="disputed-year.txt",
            body=b"report with disputed year",
            sidecar={
                "company_name": "Acme",
                "market": "HK",
                "security_id": "01234",
                "document_kind": "quarterly_report",
                "fiscal_year": 2024,
                "fiscal_period": "Q1",
            },
            facts=None,
        )
        row = catalog.reader.exact_source_version(disputed_ref.document_id)
        meta = json.loads(row["metadata_json"])
        meta["r4_provenance"] = {
            "fields": {
                "acquisition.fiscal_year": {
                    "conflicts": True,
                    "sources": [{"declared": True, "value": 2024}, {"declared": True, "value": 2026}],
                }
            }
        }
        with catalog.store.transaction() as conn:
            conn.execute(
                "UPDATE documents SET metadata_json=? WHERE document_id=?",
                (json.dumps(meta), disputed_ref.document_id),
            )

        adapter = _AnnualAdapter(year=2026, period="Q1")
        coordinator = AcquisitionCoordinator(
            catalog=catalog,
            adapters=AdapterRegistry(adapter, adapter, adapter),
            staging_root=catalog.config.catalog_dir / "staging",
        )
        req = SourceRequest(
            entity="Acme",
            market="HK",
            security_id="01234",
            document_kind="quarterly_report",
            fiscal_year=2026,
            fiscal_period="Q1",
            as_of_date="2026-12-13",
            mode="exact",
            allow_download=True,
        )
        assert coordinator._diagnostic_matches_target_period(null_period_ref.document_id, req) is True
        assert coordinator._diagnostic_matches_target_period(disputed_ref.document_id, req) is True
    finally:
        catalog.close()


@pytest.mark.parametrize(
    "bad_diagnostics",
    [
        "not-a-list",
        [None],
        [{"document_id": "urn:company-wiki:document:sha256:" + "1" * 64, "reason": "primary_issuer_conflict"}],
        [{"document_id": "urn:company-wiki:document:sha256:" + "2" * 64, "reason": "content_sha256_mismatch"}],
    ],
)
def test_p1_2_scan_limit_rejects_malformed_or_serious_diagnostics(tmp_path, bad_diagnostics) -> None:
    """Scan limits must never pass through when serious or malformed diagnostics were also recorded."""
    req = SourceRequest(
        entity="Acme",
        market="HK",
        security_id="01234",
        document_kind="annual_report",
        fiscal_year=2026,
        fiscal_period="FY",
        as_of_date="2026-12-13",
        mode="exact",
        allow_download=True,
    )
    local_reply = {
        "status": "unavailable",
        "reason": "local_prepare_deadline",
        "blocks_download": True,
        "diagnostics": bad_diagnostics,
    }
    assert AcquisitionCoordinator._local_block_is_scan_limit(req, local_reply) is False


def test_p1_2_discover_source_groups_serious_failure_not_swallowed_by_candidate_limit(tmp_path) -> None:
    """In _discover_source_groups, a serious failure on file 1 is raised instead of a subsequent scan limit."""
    from company_wiki.source_catalog.local_reconcile import prepare_local_source
    from unit.test_local_source_boundaries import NAME, cn_lake, original_with_text

    catalog, raw = cn_lake(tmp_path)
    try:
        folder = raw / NAME
        folder.mkdir(parents=True, exist_ok=True)
        # File 1 (sorts first): wrong security code -> primary_issuer_conflict (uses 2 candidate reads: register + verify).
        (folder / "a-wrong-issuer.pdf").write_bytes(
            original_with_text(NAME + "\n2026年半年度报告\n证券代码：600123").data
        )
        # File 2 (sorts second): hits max_candidates=2 -> would raise local_candidate_limit without P1-2 fix.
        (folder / "b-second.pdf").write_bytes(
            original_with_text(NAME + "\n2025年半年度报告\n证券代码：600999").data
        )
        req = SourceRequest(
            entity=NAME,
            market="CN",
            security_id="600999",
            document_kind="semi_annual_report",
            fiscal_year=2026,
            fiscal_period="H1",
            as_of_date="2026-12-13",
            mode="exact",
            allow_download=True,
        )
        result = prepare_local_source(catalog, req, limits=LocalPrepareLimits(max_candidates=2))
        assert result["blocks_download"] is True
        assert result["reason"] == "primary_issuer_conflict", result
    finally:
        catalog.close()


def test_p1_2_discover_source_groups_serious_failure_not_swallowed_by_deadline(tmp_path, monkeypatch) -> None:
    """A subsequent local_prepare_deadline during restore must not swallow an earlier serious failure."""
    from company_wiki.source_catalog import local_reconcile
    from unit.test_local_source_boundaries import NAME, cn_lake, original_with_text

    catalog, raw = cn_lake(tmp_path)
    try:
        folder = raw / NAME
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "a-wrong-issuer.pdf").write_bytes(
            original_with_text(NAME + "\n2026年半年度报告\n证券代码：600123").data
        )
        (folder / "b-slow.pdf").write_bytes(
            original_with_text(NAME + "\n2025年半年度报告\n证券代码：600999").data
        )
        real_restore = local_reconcile.restore_document_facts
        calls = 0

        def restore_then_timeout(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise SourceReadError("unavailable", "local_prepare_deadline")
            return real_restore(*args, **kwargs)

        monkeypatch.setattr(local_reconcile, "restore_document_facts", restore_then_timeout)
        req = SourceRequest(
            entity=NAME,
            market="CN",
            security_id="600999",
            document_kind="semi_annual_report",
            fiscal_year=2026,
            fiscal_period="H1",
            as_of_date="2026-12-13",
            mode="exact",
            allow_download=True,
        )
        result = local_reconcile.prepare_local_source(catalog, req)
        assert calls == 2
        assert result["blocks_download"] is True
        assert result["reason"] == "primary_issuer_conflict", result
    finally:
        catalog.close()


def test_p1_3_latest_as_of_blocks_when_provider_has_no_newer_candidate_and_same_kind_local_blocked(
    tmp_path, monkeypatch
) -> None:
    """Old active 2024 + blocked 2025 annual report + empty provider discovery must block, NOT serve stale 2024."""
    catalog = _make_catalog(tmp_path)
    try:
        # 1. Active, reusable 2024 annual report.
        ref_2024 = _seed_local_doc(
            catalog,
            filename="2024-annual.pdf",
            body=_pdf_bytes("Acme 2024 Annual Report"),
            sidecar={
                "company_name": "Acme",
                "market": "HK",
                "security_id": "01234",
                "document_kind": "annual_report",
                "fiscal_year": 2024,
                "fiscal_period": "FY",
                "filing_date": "2025-03-20",
            },
            facts={
                "entity": "Acme",
                "market": "HK",
                "security_id": "01234",
                "document_kind": "annual_report",
                "fiscal_year": 2024,
                "fiscal_period": "FY",
                "published_date": "2025-03-20",
            },
        )
        # 2. Blocked retired 2025 annual report (same document_kind; retired so
        # resolve_for_acquisition sees only active 2024 while _prepare_local flags 2025).
        ref_2025 = _seed_local_doc(
            catalog,
            filename="2025-blocked.txt",
            body=b"blocked local 2025 annual report",
            sidecar={
                "company_name": "Acme",
                "market": "HK",
                "security_id": "01234",
                "document_kind": "annual_report",
                "fiscal_year": 2025,
                "fiscal_period": "FY",
            },
            facts=None,
        )
        retire_document(
            catalog.store,
            document_id=ref_2025.document_id,
            reason="source_metadata_insufficient",
            created_by="test-governance",
        )
        # 3. Unrelated brochure (different document_kind="other").
        ref_brochure = _seed_local_doc(catalog, filename="brochure.pdf", body=_pdf_bytes("Brochure"))

        class _EmptyProvider(_AnnualAdapter):
            def discover(self, request: SourceRequest):
                self.discover_calls += 1
                return ()

        adapter = _EmptyProvider()
        coordinator = AcquisitionCoordinator(
            catalog=catalog,
            adapters=AdapterRegistry(adapter, adapter, adapter),
            staging_root=catalog.config.catalog_dir / "staging",
        )
        req = SourceRequest(
            entity="Acme",
            market="HK",
            security_id="01234",
            document_kind="annual_report",
            as_of_date="2026-12-13",
            mode="latest_as_of",
            allow_download=True,
        )

        # Case A: blocked diagnostic is same-kind (2025 annual_report) -> MUST block, NOT return stale 2024 REUSED!
        monkeypatch.setattr(
            "company_wiki.source_catalog.acquisition.prepare_local_source_operation",
            lambda *args, **kwargs: {
                "schema_version": "local-source-prepare/1",
                "status": "blocked",
                "reason": "local_metadata_gap",
                "source_ref": None,
                "blocks_download": True,
                "operations": [],
                "diagnostics": [{"document_id": ref_2025.document_id, "reason": "local_metadata_incomplete"}],
                "download_events": 0,
            },
        )
        blocked = coordinator.select_for_ensure(req)
        assert adapter.discover_calls == 1
        assert blocked.result.status is AcquisitionStatus.MISSING, blocked.result.to_dict()
        assert blocked.result.local_preparation["blocks_download"] is True
        assert blocked.verified_reuse is None

        # Case B (control): blocked diagnostic is unrelated kind (brochure, "other") -> stale check passes, REUSED 2024!
        monkeypatch.setattr(
            "company_wiki.source_catalog.acquisition.prepare_local_source_operation",
            lambda *args, **kwargs: {
                "schema_version": "local-source-prepare/1",
                "status": "blocked",
                "reason": "local_metadata_gap",
                "source_ref": None,
                "blocks_download": True,
                "operations": [],
                "diagnostics": [{"document_id": ref_brochure.document_id, "reason": "local_metadata_incomplete"}],
                "download_events": 0,
            },
        )
        reused = coordinator.select_for_ensure(req)
        assert reused.result.status is AcquisitionStatus.REUSED, reused.result.to_dict()
        assert reused.result.resolution.matches[0].source_id == ref_2024.source_id
    finally:
        catalog.close()


def test_p1_4_informational_only_diagnostics_cannot_bypass_blocked_local_gap(tmp_path) -> None:
    """Informational-only diagnostics (e.g. inactive_issuer) with zero verified documents must fail closed."""
    catalog = _make_catalog(tmp_path)
    try:
        adapter = _AnnualAdapter()
        coordinator = AcquisitionCoordinator(
            catalog=catalog,
            adapters=AdapterRegistry(adapter, adapter, adapter),
            staging_root=catalog.config.catalog_dir / "staging",
        )
        req = SourceRequest(
            entity="Acme",
            market="HK",
            security_id="01234",
            document_kind="annual_report",
            fiscal_year=2026,
            fiscal_period="FY",
            as_of_date="2026-12-13",
            mode="exact",
            allow_download=True,
        )
        local_reply = {
            "status": "blocked",
            "reason": "local_metadata_gap",
            "blocks_download": True,
            "diagnostics": [{"reason": "inactive_issuer"}],
        }
        assert coordinator._local_block_is_unrelated_noise(req, local_reply) is False
        assert coordinator._local_block_allows_exact_download(req, local_reply) is False
    finally:
        catalog.close()


def test_p2_5_giant_max_bytes_raises_invalid_byte_cap_instead_of_overflow(tmp_path) -> None:
    """max_bytes >= sys.maxsize cleanly fails with invalid_byte_cap across all official import owners."""
    from company_wiki.source_catalog.official_source_flow import OfficialSourceError, _byte_cap

    for giant in (sys.maxsize, sys.maxsize + 1, 1 << 100):
        with pytest.raises(OfficialSourceError, match="invalid_byte_cap"):
            _byte_cap(giant)
        with pytest.raises(SourceSubjectError, match="invalid_byte_cap"):
            validate_import_request_v2(
                {
                    "schema_version": "official-source-import-request/2",
                    "request_id": "giant-cap",
                    "max_bytes": giant,
                    "content_sha256": "a" * 64,
                    "mime_type": "application/json",
                    "source_subject": {"kind": "unattributed"},
                    "capture_receipt": {
                        "capture_method": "local_document",
                        "tool_name": "t",
                        "tool_call_id": "c",
                        "captured_at": "2026-12-13T00:00:00Z",
                        "response_bytes": 10,
                        "content_sha256": "a" * 64,
                    },
                }
            )

    assert _byte_cap(sys.maxsize - 1) == sys.maxsize - 1

    input_file = tmp_path / "doc.html"
    input_file.write_bytes(b"<html><body>ok</body></html>")
    cfg = tmp_path / "config" / "source_catalog.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text('schema_version: "1.0"\ncatalog_dir: "cat"\nroots: []\n', encoding="utf-8")
    req_file = tmp_path / "req.json"
    req_file.write_text(json.dumps({"max_bytes": sys.maxsize}), encoding="utf-8")
    rc = official_source_command.execute(
        ["--operation", "import", "--config", str(cfg), "--request", str(req_file), "--input-file", str(input_file)]
    )
    assert rc != 0
