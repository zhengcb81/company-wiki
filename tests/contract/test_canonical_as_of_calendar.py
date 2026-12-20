"""Reject impossible UTC calendar values before any issuer proof binding."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from company_wiki.source_catalog import CatalogConfig, RootSpec, SourceCatalog  # noqa: E402
from company_wiki.source_catalog.public_canonical_browser import (  # noqa: E402
    VERIFIED_ISSUER_PROOF_SCHEMA, CanonicalBrowseError, PublicCanonicalBrowser,
    REQUEST_SCHEMA,
)

ENTITY = "ENT_00000000-0000-4000-8000-000000000001"
OTHER_ENTITY = "ENT_00000000-0000-4000-8000-000000000002"


def request(as_of):
    return {
        "schema_version": REQUEST_SCHEMA,
        "canonical_entity_id": ENTITY,
        "listing_id": None, "analysis_subject_id": None, "as_of": as_of,
        "document_kinds": None, "fiscal_years": None, "language": None,
        "limit": 1, "cursor": None, "proof_snapshot_id": None,
    }


def proof(as_of):
    return {
        "schema_version": VERIFIED_ISSUER_PROOF_SCHEMA,
        "entity_id": OTHER_ENTITY,
        "selected_listing_id": None,
        "as_of": as_of,
        "identity_revision": 1,
        "receipt_sha256": "a" * 64,
        "library_revision": "not_provided_no_global_revision",
        "cik": "87654321", "uscc": None, "hk_code": None,
        "source_urns": [],
    }


@pytest.fixture
def browser(tmp_path):
    catalog = SourceCatalog(CatalogConfig(
        project_root=tmp_path, catalog_dir=tmp_path / "catalog",
        roots=(RootSpec("fixture", tmp_path, "company_raw"),),
    ))
    try:
        yield PublicCanonicalBrowser(catalog)
    finally:
        catalog.close()


@pytest.mark.parametrize("value", [
    "2026-02-30T00:00:00Z",
    "2026-02-29T00:00:00Z",
    "2026-13-01T00:00:00Z",
    "2026-10-30T25:00:00Z",
    "2026-10-30T00:60:00Z",
    "0000-01-01T00:00:00+00:00",
])
def test_invalid_calendar_never_reaches_binding(browser, value):
    with pytest.raises(CanonicalBrowseError, match="invalid_as_of"):
        browser.browse({**request(value), "verified_issuer_proof": proof(value)})


@pytest.mark.parametrize("value", [
    "2024-02-29T00:00:00Z",
    "2026-10-30T23:59:59+00:00",
    "2026-10-30T00:00:00.123456Z",
])
def test_valid_utc_calendar_reaches_binding(browser, value):
    result = browser.browse({**request(value), "verified_issuer_proof": proof(value)})
    assert result["binding"]["reason_codes"] == [
        "verified_issuer_proof_query_mismatch"
    ]
