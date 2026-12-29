"""FC-905-a contract: resolution envelope never fabricates review or call counts."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from company_wiki.source_catalog.models import RootSpec  # noqa: E402


def _seed_company(tmp_path: Path, company: str = "Acme",
                  pdoc: str = "doc-a", kind: str = "annual_report") -> Path:
    raw = tmp_path / "companies" / company / "raw" / "financial_reports" / "annual"
    raw.mkdir(parents=True, exist_ok=True)
    (raw / f"{pdoc}.pdf").write_bytes(
        b"%PDF-1.4 " + company.encode("utf-8") + pdoc.encode("utf-8"))
    (raw / f"{pdoc}.pdf.source.json").write_text(json.dumps({
        "market": "CN", "security_id": "601899",
        "source_title": f"{company} 2024", "fiscal_year": 2024,
        "filing_date": "2025-03-20", "form_type": kind,
        "document_kind": kind, "provider": "cninfo",
        "provider_document_id": pdoc,
        "source_url": f"https://provider.example/{pdoc}",
    }, ensure_ascii=False), encoding="utf-8")
    return tmp_path / "companies"


def _catalog(tmp_path: Path, tree: Path):
    from company_wiki.source_catalog import CatalogConfig, SourceCatalog

    return SourceCatalog(
        CatalogConfig(
            project_root=tmp_path,
            catalog_dir=tmp_path / ".source_catalog",
            reusable_root_kinds=("company_raw",),
            roots=(RootSpec("company_raw", tree, "company_raw",
                            priority=10, adapter_id="company_raw_v1",
                            read_only=False, reusable_for_filing=True,
                            canonical_write_target="companies"),),
        )
    )


def _resolve(catalog):
    from company_wiki.source_catalog import SourceRequest, SourceResolver

    return SourceResolver(catalog).resolve(SourceRequest(
        entity="Acme", market="CN", security_id="601899",
        document_kind="annual_report", form_type="annual_report",
        fiscal_year=2024, provider="cninfo", as_of_date="2026-08-11",
        mode="exact",
    ))


def _envelope(catalog, resolution, *, store=None):
    from company_wiki.source_catalog.resolver import build_resolution_envelope

    return build_resolution_envelope(resolution, store=store)


def test_pi03_no_review_is_explicit_not_reviewed(tmp_path):
    tree = _seed_company(tmp_path)
    catalog = _catalog(tmp_path, tree)
    catalog.scan()
    envelope = _envelope(catalog, _resolve(catalog), store=catalog.store)
    assert envelope.prompt_injection_status == "not_reviewed"


def test_pi04_no_store_means_no_fabricated_counts(tmp_path):
    tree = _seed_company(tmp_path)
    catalog = _catalog(tmp_path, tree)
    catalog.scan()
    envelope = _envelope(catalog, _resolve(catalog))  # no store
    assert envelope.prompt_injection_status == "not_reviewed"
    assert envelope.parser_calls is None
    assert envelope.llm_calls is None
