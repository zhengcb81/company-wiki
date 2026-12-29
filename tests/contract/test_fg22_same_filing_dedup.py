"""FG-22 regression tests: identical (provider, provider_document_id) copies
must deduplicate deterministically instead of deadlocking as AMBIGUOUS, while
genuinely different filings for the same period must remain AMBIGUOUS."""

from __future__ import annotations

import json
from pathlib import Path


from helpers.source_fact_fixture import html as sec_html


def _build_two_copy_catalog(
    tmp_path: Path,
    *,
    accession_a: str,
    accession_b: str,
    pub_a: str | None = "2026-07-29",
    pub_b: str | None = "2026-07-29",
    url_a: str | None = "https://www.sec.gov/Archives/edgar/data/789019/a/msft-20260630.htm",
    url_b: str | None = "https://www.sec.gov/Archives/edgar/data/789019/b/msft-20260630.htm",
):
    from company_wiki.source_catalog import CatalogConfig, RootSpec, SourceCatalog
    from company_wiki.source_catalog.security_identity import SecurityMasterStore, SecurityRecord

    project = tmp_path / "project"
    root = project / "companies"
    dir_a = root / "MSFT" / "raw" / "copy_a"
    dir_b = root / "MSFT" / "raw" / "copy_b"
    dir_a.mkdir(parents=True)
    dir_b.mkdir(parents=True)

    # Slightly different byte lengths (simulating SEC re-download 6-byte delta)
    file_a = dir_a / "2026-07-29_MSFT_2026_10K.htm"
    file_b = dir_b / "2026-07-29_MSFT_2026_10K.htm"
    file_a.write_bytes(sec_html(cik="789019", year=2026, end="2026-06-30", title="Microsoft FY2026 10-K"))
    file_b.write_bytes(sec_html(cik="789019", year=2026, end="2026-06-30", title="Microsoft FY2026 10-K copy B"))

    def _sidecar(accession: str, pub: str | None, url: str | None, retrieved: str) -> dict:
        meta = {
            "market": "US",
            "security_id": "MSFT",
            "company_name": "Microsoft Corporation",
            "document_kind": "annual_report",
            "form_type": "10-K",
            "fiscal_year": 2026,
            "provider": "sec",
            "provider_document_id": accession,
            "accession_number": accession,
            "source_title": "Microsoft 2026 Annual Report",
            "retrieved_at": retrieved,
            "collector_name": "test_collector",
            "collector_version": "1.0.0",
        }
        if pub is not None:
            meta["published_date"] = pub
        if url is not None:
            meta["source_url"] = url
        return meta

    (dir_a / f"{file_a.name}.source.json").write_text(
        json.dumps(_sidecar(accession_a, pub_a, url_a, "2026-07-29T12:00:00Z")),
        encoding="utf-8",
    )
    (dir_b / f"{file_b.name}.source.json").write_text(
        json.dumps(_sidecar(accession_b, pub_b, url_b, "2026-08-06T12:00:00Z")),
        encoding="utf-8",
    )

    security_master = project / ".source_catalog" / "security_master"
    security_master.mkdir(parents=True)
    SecurityMasterStore(security_master).write_market(
        "US",
        (
            SecurityRecord(
                "Microsoft Corporation",
                "US",
                "NASDAQ",
                "MSFT",
                "MSFT",
                ("Microsoft", "Microsoft Corp"),
                True,
                "sec",
                "https://www.sec.gov/files/company_tickers.json",
                "sec:0000789019",
                {"cik": "0000789019"},
            ),
        ),
        retrieved_at="2026-07-29T00:00:00Z",
        sources=("sec",),
    )

    catalog = SourceCatalog(
        CatalogConfig(
            project_root=project,
            catalog_dir=project / ".source_catalog",
            roots=(RootSpec("company_raw", root, "company_raw"),),
        )
    )
    catalog.scan()
    return catalog


def test_resolver_and_reader_dedup_identical_provider_document_id(tmp_path: Path):
    from company_wiki.source_catalog import (
        ResolutionStatus,
        SourceRequest,
        SourceResolver,
        SourceVersionReader,
    )

    catalog = _build_two_copy_catalog(
        tmp_path,
        accession_a="0001193125-26-323660",
        accession_b="0001193125-26-323660",
    )
    try:
        req = SourceRequest(
            entity="MSFT",
            market="US",
            security_id="MSFT",
            document_kind="annual_report",
            form_type="10-K",
            fiscal_year=2026,
            as_of_date="2026-12-29",
        )
        res = SourceResolver(catalog).resolve(req)
        assert res.status in {ResolutionStatus.REUSED_EXACT, ResolutionStatus.REUSED_EQUIVALENT}
        assert len(res.matches) == 1
        assert res.download_required is False

        qres = SourceVersionReader(catalog).query_local(req)
        assert qres.status == "found"
        assert len(qres.matches) == 1
    finally:
        catalog.close()


def test_resolver_and_reader_preserve_ambiguous_for_distinct_filings(tmp_path: Path):
    from company_wiki.source_catalog import (
        ResolutionStatus,
        SourceRequest,
        SourceResolver,
        SourceVersionReader,
    )

    catalog = _build_two_copy_catalog(
        tmp_path,
        accession_a="0001193125-26-111111",
        accession_b="0001193125-26-222222",
    )
    try:
        req = SourceRequest(
            entity="MSFT",
            market="US",
            security_id="MSFT",
            document_kind="annual_report",
            form_type="10-K",
            fiscal_year=2026,
            as_of_date="2026-12-29",
        )
        res = SourceResolver(catalog).resolve(req)
        assert res.status is ResolutionStatus.AMBIGUOUS
        assert len(res.matches) == 2

        qres = SourceVersionReader(catalog).query_local(req)
        assert qres.status == "ambiguous"
        assert len(qres.matches) == 2
    finally:
        catalog.close()
