"""Contracts for the multi-root, source-only document catalog."""

from __future__ import annotations

import hashlib
import importlib
import json
from pathlib import Path
import sqlite3

import pytest


def _catalog_module():
    return importlib.import_module("company_wiki.source_catalog")


def _snapshot(root: Path) -> tuple[tuple[str, int, int, str], ...]:
    rows = []
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        stat = path.stat()
        rows.append(
            (
                path.relative_to(root).as_posix(),
                stat.st_size,
                stat.st_mtime_ns,
                hashlib.sha256(path.read_bytes()).hexdigest(),
            )
        )
    return tuple(rows)


def _write_dayu_filing(portfolio: Path) -> Path:
    filing = portfolio / "ACME" / "filings" / "fil_0001"
    filing.mkdir(parents=True)
    primary = filing / "annual.htm"
    primary.write_text(
        "<html><body><h1>ACME Annual Report</h1><p>Revenue was 100.</p></body></html>",
        encoding="utf-8",
    )
    attachment = filing / "facts.xml"
    attachment.write_text("<facts><revenue>100</revenue></facts>", encoding="utf-8")
    meta = {
        "ticker": "ACME",
        "document_id": "fil_0001",
        "source_title": "ACME 2025 Annual Report",
        "form_type": "10-K",
        "filing_date": "2026-02-20",
        "fiscal_year": 2025,
        "primary_document": "annual.htm",
        "selected_primary_document": "annual.htm",
        "ingest_complete": True,
        "source_url": "https://example.invalid/acme/fil_0001",
        "files": [
            {"name": "annual.htm", "source": "original"},
            {"name": "facts.xml", "source": "original"},
        ],
    }
    (filing / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False), encoding="utf-8"
    )
    return primary


def _config(module, *, project: Path, company: Path, dropbox: Path, portfolio: Path):
    return module.CatalogConfig(
        project_root=project,
        catalog_dir=project / ".source_catalog",
        roots=(
            module.RootSpec("company_raw", company, "company_raw", priority=10),
            module.RootSpec("dropbox_stock", dropbox, "directory", priority=30),
            module.RootSpec("dayu_portfolio", portfolio, "dayu_portfolio", priority=20),
        ),
    )


def test_scan_deduplicates_content_but_preserves_every_location_and_dayu_bundle(
    tmp_path,
):
    module = _catalog_module()
    project = tmp_path / "project"
    company = project / "companies"
    dropbox = tmp_path / "Dropbox" / "Stock"
    portfolio = tmp_path / "dayu" / "portfolio"
    company_file = company / "Acme" / "raw" / "reports" / "2025 annual.txt"
    company_file.parent.mkdir(parents=True)
    company_file.write_text(
        "ACME annual source text. Revenue was 100.", encoding="utf-8"
    )
    dropbox.mkdir(parents=True)
    (dropbox / "Acme duplicate.txt").write_bytes(company_file.read_bytes())
    (dropbox / "tool.py").write_text("raise SystemExit", encoding="utf-8")
    _write_dayu_filing(portfolio)
    before = (_snapshot(company), _snapshot(dropbox), _snapshot(portfolio))

    catalog = module.SourceCatalog(
        _config(
            module,
            project=project,
            company=company,
            dropbox=dropbox,
            portfolio=portfolio,
        )
    )
    report = catalog.scan()
    status = catalog.status()

    assert report.files_seen == 5
    assert report.locations_active == 5
    assert report.files_excluded == 1
    assert status["sources"] == 4
    assert status["documents"] == 2
    assert status["active_locations"] == 5
    duplicate = catalog.query(text="Acme", limit=20)
    annual = [row for row in duplicate if row["title"] == "2025 annual"]
    assert len(annual) == 1
    assert len(annual[0]["locations"]) == 2
    dayu = [row for row in duplicate if row["title"] == "ACME 2025 Annual Report"]
    assert dayu[0]["document_kind"] == "annual_report"
    assert dayu[0]["source_status"] == "active"
    assert {item["role"] for item in dayu[0]["locations"]} == {
        "original_primary",
        "original_attachment",
        "metadata",
    }
    assert (_snapshot(company), _snapshot(dropbox), _snapshot(portfolio)) == before


def test_repeated_empty_source_is_a_known_quarantine_and_recovers(tmp_path):
    module = _catalog_module()
    project = tmp_path / "project"
    company = project / "companies"
    dropbox = tmp_path / "Dropbox" / "Stock"
    portfolio = tmp_path / "dayu" / "portfolio"
    company.mkdir(parents=True)
    dropbox.mkdir(parents=True)
    portfolio.mkdir(parents=True)
    source = (
        dropbox
        / "医疗器械选股20250622"
        / "data"
        / "Product_Revenue_Forecast_Model.xlsx"
    )
    source.parent.mkdir(parents=True)
    source.write_bytes(b"")
    catalog = module.SourceCatalog(
        _config(
            module,
            project=project,
            company=company,
            dropbox=dropbox,
            portfolio=portfolio,
        )
    )

    first = catalog.scan()
    second = catalog.scan()

    assert first.errors == 1
    assert first.new_errors == 1
    assert first.known_quarantined == 0
    assert second.errors == 1
    assert second.new_errors == 0
    assert second.known_quarantined == 1
    assert second.error_details == (
        {
            "root_id": "dropbox_stock",
            "relative_path": "医疗器械选股20250622/data/Product_Revenue_Forecast_Model.xlsx",
            "error": "SourceManifestError: source file is empty",
            "unchanged": True,
        },
    )

    source.write_bytes(b"valid workbook placeholder")
    recovered = catalog.scan()

    assert recovered.errors == 0
    assert recovered.new_errors == 0
    assert recovered.known_quarantined == 0


def test_exact_duplicate_index_marks_canonical_and_extra_original_locations(tmp_path):
    module = _catalog_module()
    project = tmp_path / "project"
    company = project / "companies"
    dropbox = tmp_path / "Dropbox" / "Stock"
    portfolio = tmp_path / "dayu" / "portfolio"
    company_file = (
        company / "Acme" / "raw" / "financial_reports" / "annual" / "2025 annual.txt"
    )
    company_file.parent.mkdir(parents=True)
    company_file.write_text("ACME FY2025 audited annual report.", encoding="utf-8")
    dropbox.mkdir(parents=True)
    duplicate_file = dropbox / "renamed-by-another-downloader.txt"
    duplicate_file.write_bytes(company_file.read_bytes())
    portfolio.mkdir(parents=True)
    before = (_snapshot(company), _snapshot(dropbox), _snapshot(portfolio))
    catalog = module.SourceCatalog(
        _config(
            module,
            project=project,
            company=company,
            dropbox=dropbox,
            portfolio=portfolio,
        )
    )

    catalog.scan()

    document = catalog.query(text="2025 annual", limit=10)[0]
    assert document["duplicate_status"] == "exact_copy"
    assert document["exact_original_copy_count"] == 2
    assert document["exact_duplicate_location_count"] == 1
    assert document["exact_duplicate_group_id"].startswith(
        "urn:company-wiki:duplicate:exact:sha256:"
    )
    original_locations = [
        item for item in document["locations"] if item["role"] == "original_primary"
    ]
    canonical = [item for item in original_locations if item["is_canonical"]]
    copies = [
        item
        for item in original_locations
        if item["duplicate_relation"] == "exact_copy"
    ]
    assert len(canonical) == 1
    assert canonical[0]["root_id"] == "company_raw"
    assert canonical[0]["canonical_location_id"] == canonical[0]["location_id"]
    assert len(copies) == 1
    assert copies[0]["root_id"] == "dropbox_stock"
    assert copies[0]["canonical_location_id"] == canonical[0]["location_id"]
    assert (_snapshot(company), _snapshot(dropbox), _snapshot(portfolio)) == before


def test_shared_sidecar_blob_is_not_an_exact_document_duplicate(tmp_path):
    """Metadata-only bundles (only meta.json, no preferred file) are not
    indexed at all (Phase 15.4), so identical sidecar blobs can never become
    exact document duplicates."""
    module = _catalog_module()
    project = tmp_path / "project"
    portfolio = tmp_path / "dayu" / "portfolio"
    first = portfolio / "ACME" / "filings" / "fil_one"
    second = portfolio / "BETA" / "filings" / "fil_two"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    for directory in (first, second):
        (directory / "meta.json").write_text("{}", encoding="utf-8")
    catalog = module.SourceCatalog(
        module.CatalogConfig(
            project_root=project,
            catalog_dir=project / ".source_catalog",
            roots=(module.RootSpec("dayu", portfolio, "dayu_portfolio"),),
        )
    )

    catalog.scan()

    assert catalog.status()["sources"] == 0
    assert catalog.status()["documents"] == 0


def test_scan_is_idempotent_and_tombstones_missing_locations_without_deleting_sources(
    tmp_path,
):
    module = _catalog_module()
    project = tmp_path / "project"
    source_root = tmp_path / "sources"
    source_root.mkdir()
    source = source_root / "report.txt"
    source.write_text("Immutable report body.", encoding="utf-8")
    config = module.CatalogConfig(
        project_root=project,
        catalog_dir=project / ".source_catalog",
        roots=(module.RootSpec("external", source_root, "directory"),),
    )
    catalog = module.SourceCatalog(config)

    first = catalog.scan()
    with catalog.store.transaction() as connection:
        connection.execute(
            "INSERT INTO scan_runs(run_id,started_at,status) VALUES('stale-run','2026-01-01T00:00:00Z','running')"
        )
    second = catalog.scan()
    assert second.files_hashed == 0
    assert second.files_reused == 1
    assert catalog.status()["sources"] == 1
    assert first.locations_active == second.locations_active == 1
    assert (
        catalog.store.fetchone("SELECT status FROM scan_runs WHERE run_id='stale-run'")[
            "status"
        ]
        == "interrupted"
    )

    source.unlink()
    third = catalog.scan()
    status = catalog.status()
    assert third.locations_missing == 1
    assert status["sources"] == 1
    assert status["active_locations"] == 0
    assert status["missing_locations"] == 1


def test_scan_run_is_committed_before_enumeration_progress(tmp_path):
    module = _catalog_module()
    project = tmp_path / "project"
    source_root = tmp_path / "sources"
    source_root.mkdir()
    (source_root / "report.txt").write_text("source evidence", encoding="utf-8")
    catalog = module.SourceCatalog(
        module.CatalogConfig(
            project_root=project,
            catalog_dir=project / ".source_catalog",
            roots=(module.RootSpec("external", source_root, "directory"),),
        )
    )
    visible_runs = []

    def observe_progress(**details):
        if details["detail"] != "enumerating root external" or visible_runs:
            return
        with sqlite3.connect(catalog.config.database_path) as connection:
            visible_runs.extend(
                connection.execute(
                    "SELECT run_id,status FROM scan_runs WHERE status='running'"
                ).fetchall()
            )

    report = catalog.scan(progress=observe_progress)

    assert visible_runs == [(report.run_id, "running")]


def test_enumeration_exception_persists_an_interrupted_scan_run(tmp_path, monkeypatch):
    module = _catalog_module()
    import company_wiki.source_catalog.scanner as scanner

    project = tmp_path / "project"
    source_root = tmp_path / "sources"
    source_root.mkdir()
    catalog = module.SourceCatalog(
        module.CatalogConfig(
            project_root=project,
            catalog_dir=project / ".source_catalog",
            roots=(module.RootSpec("external", source_root, "directory"),),
        )
    )

    def fail_enumeration(*_args, **_kwargs):
        raise RuntimeError("enumeration fixture failure")

    monkeypatch.setattr(scanner, "_scan_root_v1", fail_enumeration)

    with pytest.raises(RuntimeError, match="enumeration fixture failure"):
        catalog.scan()

    run = catalog.store.fetchone(
        "SELECT status,completed_at FROM scan_runs ORDER BY started_at DESC LIMIT 1"
    )
    assert run is not None
    assert run["status"] == "interrupted"
    assert run["completed_at"]


def test_dayu_metadata_only_bundle_is_not_indexed(tmp_path):
    """A dayu bundle with only meta.json (no preferred file) must NOT be
    indexed as a placeholder document (Phase 15.4): re-scanning a stale dayu
    portfolio must never re-create identity-less, byte-less documents."""
    module = _catalog_module()
    project = tmp_path / "project"
    portfolio = tmp_path / "dayu" / "portfolio"
    filing = portfolio / "ACME" / "filings" / "fil_meta_only"
    filing.mkdir(parents=True)
    (filing / "meta.json").write_text(
        json.dumps(
            {
                "ticker": "ACME",
                "document_id": "fil_meta_only",
                "source_title": "Metadata-only filing",
                "form_type": "10-K",
                "ingest_complete": True,
            }
        ),
        encoding="utf-8",
    )
    catalog = module.SourceCatalog(
        module.CatalogConfig(
            project_root=project,
            catalog_dir=project / ".source_catalog",
            roots=(module.RootSpec("dayu", portfolio, "dayu_portfolio"),),
        )
    )

    catalog.scan()

    assert catalog.query(limit=10) == []


def test_config_templates_resolve_without_embedding_machine_specific_absolute_paths(
    tmp_path, monkeypatch
):
    module = _catalog_module()
    project = tmp_path / "project"
    profile = tmp_path / "profile"
    monkeypatch.setenv("USERPROFILE", str(profile))
    config_path = project / "config" / "source_catalog.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        """
schema_version: '1.0'
catalog_dir: '${PROJECT_ROOT}/.source_catalog'
roots:
  - root_id: company_raw
    kind: company_raw
    path: '${PROJECT_ROOT}/companies'
  - root_id: dropbox_stock
    kind: directory
    path: '${USER_PROFILE}/Dropbox/Stock'
""".strip(),
        encoding="utf-8",
    )

    config = module.load_catalog_config(config_path, project_root=project)

    assert config.catalog_dir == project / ".source_catalog"
    assert config.roots[0].path == project / "companies"
    assert config.roots[1].path == profile / "Dropbox" / "Stock"


def test_cli_dry_run_is_read_only_and_real_scan_is_queryable(tmp_path, capsys):
    _catalog_module()
    from company_wiki.source_catalog.cli import main

    project = tmp_path / "project"
    source_root = tmp_path / "sources"
    source_root.mkdir()
    (source_root / "report.txt").write_text(
        "Source-only report text.", encoding="utf-8"
    )
    config_path = project / "config" / "source_catalog.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        f"""
schema_version: '1.0'
catalog_dir: '${{PROJECT_ROOT}}/.source_catalog'
roots:
  - root_id: source
    kind: directory
    path: '{source_root.as_posix()}'
""".strip(),
        encoding="utf-8",
    )

    assert (
        main(["--config", str(config_path), "scan", "--dry-run", "--root-id", "source"])
        == 0
    )
    dry_payload = json.loads(capsys.readouterr().out)
    assert dry_payload["files_seen"] == 1
    assert not (project / ".source_catalog").exists()

    assert main(["--config", str(config_path), "scan"]) == 0
    capsys.readouterr()
    assert main(["--config", str(config_path), "query", "--text", "report"]) == 0
    query_payload = json.loads(capsys.readouterr().out)
    assert query_payload[0]["title"] == "report"


def test_catalog_writer_lock_and_repeatable_processing_batches(tmp_path):
    module = _catalog_module()
    from company_wiki.source_catalog.lock import CatalogOperationLock

    project = tmp_path / "project"
    source_root = tmp_path / "sources"
    source_root.mkdir()
    for number in range(3):
        (source_root / f"report-{number}.txt").write_text(
            f"Source-only report number {number}.", encoding="utf-8"
        )
    catalog = module.SourceCatalog(
        module.CatalogConfig(
            project_root=project,
            catalog_dir=project / ".source_catalog",
            roots=(module.RootSpec("source", source_root, "directory"),),
        )
    )

    catalog.scan()
    with CatalogOperationLock(catalog.config.catalog_dir, operation="test-holder"):
        with pytest.raises(module.CatalogOperationLockedError):
            catalog.scan()

    first = catalog.backfill_text_fingerprints(limit=1)
    second = catalog.backfill_text_fingerprints(limit=1)
    assert first.completed == 1
    assert second.completed == 1
