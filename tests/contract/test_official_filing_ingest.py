"""Contract tests for generic official IR / international-exchange filing ingestion."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from company_wiki.source_catalog.canonical_writer import (
    CanonicalImportStatus,
    CanonicalSourceWriter,
)
from company_wiki.source_catalog.catalog_command import execute
from company_wiki.source_catalog.catalog_facade import SourceCatalog
from company_wiki.source_catalog.config import load_catalog_config
from company_wiki.source_catalog.download_budget import AcquisitionLimits
from company_wiki.source_catalog.official_filing_ingest import (
    OfficialFilingIngestError,
    OfficialFilingIngestRequest,
    ingest_official_filing,
)
from company_wiki.source_catalog.resolver import ResolutionStatus, SourceRequest, SourceResolver

_VALID_PDF = b"%PDF-1.7\n1 0 obj << /Type /Catalog >> endobj\n" + b"A" * 512 + b"\n%%EOF\n"


def _make_catalog(tmp_path: Path) -> tuple[SourceCatalog, Path, Path]:
    companies_dir = tmp_path / "companies"
    companies_dir.mkdir(parents=True)
    catalog_dir = tmp_path / ".source_catalog"
    staging_dir = catalog_dir / "staging"
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir(parents=True)
    cfg_file = cfg_dir / "source_catalog.yaml"
    cfg_file.write_text(
        "\n".join(
            [
                'schema_version: "1.0"',
                'catalog_dir: "${PROJECT_ROOT}/.source_catalog"',
                "reusable_root_kinds: [company_raw]",
                "roots:",
                "  - root_id: company_raw",
                "    kind: company_raw",
                '    path: "${PROJECT_ROOT}/companies"',
                "    priority: 10",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    config = load_catalog_config(cfg_file, project_root=tmp_path)
    return SourceCatalog(config), staging_dir, cfg_file


def test_official_http_ingest_commits_international_pdf_and_deduplicates(tmp_path: Path) -> None:
    catalog, staging_dir, _cfg_file = _make_catalog(tmp_path)
    writer = CanonicalSourceWriter(catalog, staging_root=staging_dir)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=_VALID_PDF,
            headers={"Content-Type": "application/pdf", "ETag": '"umg-fy2025"'},
            request=request,
        )

    transport = httpx.MockTransport(handler)
    req = OfficialFilingIngestRequest(
        entity="Universal Music Group",
        market="NL",
        security_id="UMG.AS",
        document_kind="annual_report",
        title="UMG 2025 Annual Report",
        source_url="https://investors.universalmusic.com/reports/umg-2025-annual-report.pdf",
        publisher="Universal Music Group IR",
        filing_date="2026-03-18",
        fiscal_year=2025,
        fiscal_period="FY",
        language="en",
        allow_loopback=True,
    )

    first = ingest_official_filing(writer=writer, request=req, transport=transport)
    assert first.status is CanonicalImportStatus.IMPORTED_NEW
    assert Path(first.canonical_path).is_file()
    assert Path(first.canonical_path).read_bytes() == _VALID_PDF
    assert first.provenance_path is not None and Path(first.provenance_path).is_file()

    # Subsequent resolution via SourceResolver finds the newly registered NL/UMG.AS report.
    resolved = SourceResolver(catalog).resolve(
        SourceRequest(
            entity="Universal Music Group",
            market="NL",
            security_id="UMG.AS",
            document_kind="annual_report",
            fiscal_year=2025,
            as_of_date="2027-01-01",
        )
    )
    assert resolved.status in {ResolutionStatus.REUSED_EXACT, ResolutionStatus.REUSED_EQUIVALENT}
    assert resolved.matches
    assert resolved.matches[0].content_sha256 == first.content_sha256

    # Re-ingesting identical bytes deduplicates cleanly without duplicating files.
    second = ingest_official_filing(writer=writer, request=req, transport=transport)
    assert second.status is CanonicalImportStatus.DEDUPLICATED_AFTER_DOWNLOAD
    assert second.content_sha256 == first.content_sha256


def test_official_http_ingest_rejects_html_disguised_as_pdf(tmp_path: Path) -> None:
    catalog, staging_dir, _cfg_file = _make_catalog(tmp_path)
    writer = CanonicalSourceWriter(catalog, staging_root=staging_dir)

    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            content=b"<!doctype html><html><body>Just a moment...</body></html>" + b"x" * 200,
            headers={"Content-Type": "application/pdf"},
            request=request,
        )
    )
    req = OfficialFilingIngestRequest(
        entity="Siegfried Holding AG",
        market="CH",
        security_id="SFZN.SW",
        document_kind="annual_report",
        title="Siegfried Annual Report 2025",
        source_url="https://www.siegfried.ch/investors/ar-2025.pdf",
        filing_date="2026-02-20",
        fiscal_year=2025,
        allow_loopback=True,
    )

    with pytest.raises(OfficialFilingIngestError) as exc_info:
        ingest_official_filing(writer=writer, request=req, transport=transport)
    assert exc_info.value.error_code == "official_pdf_magic_invalid"
    assert list((tmp_path / "companies").rglob("*.pdf")) == []


def test_official_http_ingest_enforces_byte_budget(tmp_path: Path) -> None:
    catalog, staging_dir, _cfg_file = _make_catalog(tmp_path)
    writer = CanonicalSourceWriter(catalog, staging_root=staging_dir)

    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            content=_VALID_PDF,
            headers={"Content-Type": "application/pdf", "Content-Length": str(len(_VALID_PDF))},
            request=request,
        )
    )
    req = OfficialFilingIngestRequest(
        entity="Chroma ATE",
        market="TW",
        security_id="2360.TW",
        document_kind="annual_report",
        title="Chroma 2025 Annual Report",
        source_url="https://www.chromaate.com/ir/ar-2025.pdf",
        filing_date="2026-04-15",
        fiscal_year=2025,
        allow_loopback=True,
    )
    with pytest.raises(OfficialFilingIngestError) as exc_info:
        ingest_official_filing(
            writer=writer,
            request=req,
            limits=AcquisitionLimits(max_response_bytes=128, max_seconds=10.0, max_cost_usd="0"),
            transport=transport,
        )
    assert exc_info.value.error_code == "byte_budget_exceeded"


def test_official_ingest_cli_local_file_and_rejects_bad_url(tmp_path: Path, capsys) -> None:
    _catalog, _staging_dir, cfg_file = _make_catalog(tmp_path)
    local_pdf = tmp_path / "siegfried_h1_2026.pdf"
    local_pdf.write_bytes(_VALID_PDF)

    rc = execute(
        [
            "--config",
            str(cfg_file),
            "import-official-filing",
            "--entity",
            "Siegfried Holding AG",
            "--market",
            "CH",
            "--security-id",
            "SFZN.SW",
            "--document-kind",
            "semi_annual_report",
            "--title",
            "Siegfried Half-Year Report 2026",
            "--source-url",
            "https://www.siegfried.ch/investors/hy-2026.pdf",
            "--filing-date",
            "2026-08-20",
            "--fiscal-year",
            "2026",
            "--fiscal-period",
            "H1",
            "--language",
            "en",
            "--local-file",
            str(local_pdf),
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "imported_new"
    assert Path(payload["canonical_path"]).is_file()

    bad_rc = execute(
        [
            "--config",
            str(cfg_file),
            "import-official-filing",
            "--entity",
            "Siegfried Holding AG",
            "--document-kind",
            "annual_report",
            "--title",
            "Bad Scheme",
            "--source-url",
            "file:///etc/passwd",
            "--local-file",
            str(local_pdf),
        ]
    )
    assert bad_rc == 1
