"""R4 phase-B step B03 root-containment and symlink-escape boundary tests."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from company_wiki.source_catalog.models import RootSpec  # noqa: E402
from company_wiki.source_catalog.resolver import (  # noqa: E402
    SourceRequest,
    SourceResolver,
)

BODY = b"%PDF-1.4 r4b03-stable-bytes-payload"
DIGEST = hashlib.sha256(BODY).hexdigest()


def _sidecar() -> dict:
    return {
        "schema_version": "1.0",
        "canonical_entity_id": "ent-acme",
        "display_name": "Acme",
        "market": "US",
        "security_id": "ACME",
        "document_kind": "annual_report",
        "fiscal_year": 2025,
        "period_end": "2025-12-31",
        "filing_date": "2026-02-20",
        "form_type": "10-K",
        "provider": "sec",
        "provider_document_id": "doc-1",
        "source_url": "https://sec.gov/x/2025",
        "content_sha256": DIGEST,
    }


def _scan(tmp_path: Path, roots: list[RootSpec]):
    from company_wiki.source_catalog import CatalogConfig, SourceCatalog

    catalog = SourceCatalog(
        CatalogConfig(
            project_root=tmp_path,
            catalog_dir=tmp_path / ".source_catalog",
            reusable_root_kinds=("company_raw", "directory"),
            roots=tuple(roots),
        )
    )
    catalog.scan()
    return catalog


def _company_root(path: Path) -> RootSpec:
    return RootSpec(
        "company_raw",
        path,
        "company_raw",
        priority=10,
        adapter_id="company_raw_v1",
        read_only=False,
        canonical_write_target="companies",
    )


def _request() -> SourceRequest:
    return SourceRequest(
        entity="Acme",
        market="US",
        security_id="ACME",
        document_kind="annual_report",
        form_type="10-K",
        fiscal_year=2025,
        provider="sec",
        provider_document_id="doc-1",
        as_of_date="2026-08-10",
        mode="exact",
    )


def test_r4b03_a_volume_root_configured_root_contains_its_files(tmp_path):
    """Volume-root containment uses commonpath while rejecting prefix siblings."""
    from types import SimpleNamespace

    from company_wiki.source_catalog.source_location import inside_configured_roots

    volume_root = tmp_path.anchor  # "C:\\" on Windows, "/" on POSIX
    assert volume_root, "the platform must expose a volume anchor"
    anchored = SimpleNamespace(path=volume_root)
    assert inside_configured_roots(tmp_path, (anchored,))
    assert inside_configured_roots(Path(volume_root), (anchored,))

    sibling = SimpleNamespace(path=tmp_path / "companies")
    assert inside_configured_roots(tmp_path / "companies" / "2025.pdf", (sibling,))
    assert not inside_configured_roots(
        tmp_path / "companies_x" / "2025.pdf", (sibling,)
    )


@pytest.mark.requires_symlink
def test_r4b03_symlink_escape_is_refused_where_symlinks_exist(tmp_path):
    """A symlink inside a root that points outside it must never leak bytes."""
    from company_wiki.source_catalog.source_reader import (
        SourceReadError,
        SourceVersionReader,
    )

    root = tmp_path / "companies"
    real = tmp_path / "outside" / "2025.pdf"
    real.parent.mkdir(parents=True, exist_ok=True)
    real.write_bytes(BODY)
    link_dir = root / "Acme" / "raw" / "financial_reports" / "annual"
    link_dir.mkdir(parents=True, exist_ok=True)
    link = link_dir / "2025.pdf"
    try:
        link.symlink_to(real)
    except (OSError, NotImplementedError):
        pytest.skip("host cannot create symlinks (registered limitation)")
    (link_dir / "2025.pdf.source.json").write_text(
        json.dumps(_sidecar(), ensure_ascii=False), encoding="utf-8"
    )
    catalog = _scan(tmp_path, [_company_root(root)])
    result = SourceResolver(catalog).resolve(_request())
    if not result.matches:
        return
    handle = result.matches[0]
    reader = SourceVersionReader(catalog)
    ref = reader.query_ref(handle.document_id, handle.source_id, handle.content_sha256)
    with pytest.raises(SourceReadError):
        reader.read_bytes(ref)
