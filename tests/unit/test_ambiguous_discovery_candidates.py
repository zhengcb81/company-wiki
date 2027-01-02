"""Tests for surfacing provider discovery candidates on multi-candidate ambiguity."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from company_wiki.source_catalog import (
    AcquisitionCoordinator,
    AcquisitionStatus,
    AdapterRegistry,
    CatalogConfig,
    DownloadCandidate,
    DownloadReceipt,
    RootSpec,
    SourceCatalog,
    SourceRequest,
)
from company_wiki.source_catalog.source_operation import project_operation_result
from company_wiki.source_catalog.acquisition_service import (
    SOURCE_ENSURE_SCHEMA_VERSION,
    SourceEnsureResult,
    SourceEnsureStatus,
)


class _MultiCandidateCnAdapter:
    name = "cninfo_test"
    version = "1.0.0"

    def discover(self, request: SourceRequest) -> tuple[DownloadCandidate, ...]:
        return (
            DownloadCandidate(
                candidate_id="cninfo:2024:1223000001",
                provider="cninfo",
                provider_document_id="1223000001",
                market="CN",
                entity=request.entity,
                title="健盛集团：2024年年度报告",
                source_url="https://static.cninfo.com.cn/finalpage/2025-03-28/1223000001.PDF",
                document_kind="annual_report",
                form_type="annual_report",
                filing_date="2025-03-28",
                fiscal_year=2024,
                fiscal_period="FY",
                language="zh",
                amended=False,
                security_id=request.security_id,
            ),
            DownloadCandidate(
                candidate_id="cninfo:2024:1223000002",
                provider="cninfo",
                provider_document_id="1223000002",
                market="CN",
                entity=request.entity,
                title="健盛集团：2024年年度报告（修订版）",
                source_url="https://static.cninfo.com.cn/finalpage/2025-04-28/1223000002.PDF",
                document_kind="annual_report",
                form_type="annual_report",
                filing_date="2025-04-28",
                fiscal_year=2024,
                fiscal_period="FY",
                language="zh",
                amended=True,
                security_id=request.security_id,
            ),
        )

    def fetch(self, candidate: DownloadCandidate, staging_dir: Path) -> DownloadReceipt:
        raise AssertionError("fetch must not run on ambiguous multi-candidate discovery")


class _UnusedAdapter:
    name = "unused"
    version = "1.0.0"

    def discover(self, request: SourceRequest) -> tuple[DownloadCandidate, ...]:
        return ()

    def fetch(self, candidate: DownloadCandidate, staging_dir: Path) -> DownloadReceipt:
        raise AssertionError("unused")


class _StubVersionReader:
    def query_ref(self, document_id: str, source_id: str, sha256: str) -> Any:
        raise AssertionError("ambiguous discovery should not query local SourceRef")

    def describe_candidate(self, ref: Any) -> dict[str, object]:
        raise AssertionError("ambiguous discovery should not describe local SourceRef")


def test_ambiguous_cn_discovery_preserves_candidates_and_projects_pathlessly(tmp_path: Path) -> None:
    raw_root = tmp_path / "companies"
    raw_root.mkdir()
    catalog_dir = tmp_path / "catalog"
    staging_dir = tmp_path / "staging"
    config = CatalogConfig(
        project_root=tmp_path,
        catalog_dir=catalog_dir,
        roots=(RootSpec(root_id="companies", path=raw_root, kind="company_raw"),),
    )
    catalog = SourceCatalog(config)
    coordinator = AcquisitionCoordinator(
        catalog=catalog,
        adapters=AdapterRegistry(
            cn=_MultiCandidateCnAdapter(),
            hk=_UnusedAdapter(),
            us=_UnusedAdapter(),
        ),
        staging_root=staging_dir,
    )
    request = SourceRequest(
        entity="健盛集团",
        document_kind="annual_report",
        as_of_date="2027-01-02",
        market="CN",
        security_id="603558.SH",
        fiscal_year=2024,
        allow_download=True,
    )
    decision = coordinator.select_for_ensure(request)
    acq = decision.result
    assert acq.status is AcquisitionStatus.AMBIGUOUS
    assert acq.reason == "adapter_discovery_returned_multiple_candidates"
    assert len(acq.candidates) == 2
    assert [c.provider_document_id for c in acq.candidates] == ["1223000001", "1223000002"]

    ensure_payload = SourceEnsureResult(
        schema_version=SOURCE_ENSURE_SCHEMA_VERSION,
        status=SourceEnsureStatus.AMBIGUOUS,
        acquisition=acq,
        resolution=acq.resolution,
        attempt=None,
    ).to_dict()
    projected = project_operation_result(
        {"source_ensure": ensure_payload},
        operation="ensure",
        reader=_StubVersionReader(),
    )
    assert projected["status"] == "ambiguous"
    assert projected["reason"] == "adapter_discovery_returned_multiple_candidates"
    candidates = projected.get("candidates")
    assert isinstance(candidates, list) and len(candidates) == 2
    assert [c["provider_document_id"] for c in candidates] == ["1223000001", "1223000002"]
    assert [c["published_date"] for c in candidates] == ["2025-03-28", "2025-04-28"]
    assert all(c["provider"] == "cninfo" for c in candidates)
    assert all(c["publication_status"] == "known" for c in candidates)
    assert all(c["exclusion_reason"] == "multiple_candidates" for c in candidates)
    assert all("source_url" not in c and "path" not in c for c in candidates)
