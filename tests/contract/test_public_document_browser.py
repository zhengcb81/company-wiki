"""Contract for the public, pathless document browse (G-CWP-01).

Focused coverage required by the owner extension card:

- cross document kinds / multi-version documents under one entity;
- fixed-snapshot pagination and deterministic sorting (cursor + snapshot_id);
- same file name with different bytes stays distinct;
- same document_id with two sources/hashes yields distinct version keys and
  each reopens to exactly its own complete SourceRef;
- storage-root migration keeps the same SourceRef resolvable by the owner
  reader and keeps the pinned snapshot valid;
- no catalog (unavailable) and partially unresolvable versions (partial);
- zero physical-path leakage in any response, cursor or snapshot token.
"""

from __future__ import annotations

import base64
from contextlib import closing
from dataclasses import FrozenInstanceError
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from company_wiki.source_catalog import CatalogConfig, RootSpec, SourceCatalog  # noqa: E402
from company_wiki.source_catalog.public_document_browser import (  # noqa: E402
    BROWSE_REQUEST_SCHEMA,
    REOPEN_REQUEST_SCHEMA,
    PublicBrowseError,
    PublicDocumentBrowser,
    document_version_id,
)
from company_wiki.source_catalog.source_reader import (  # noqa: E402
    SourceVersionReader,
)


ENT = "ent-acme"
ENT_BETA = "ent-beta"

ANNUAL = b"%PDF-1.4 acme annual report 2025"
INTERIM = b"%PDF-1.4 acme interim report 2025H1"
PROSPECTUS = b"%PDF-1.4 acme ipo prospectus"
IR_NOTE = b"# investor relations note\nacme ir material"
NEWS = b"acme wins order"
ANNUAL_BETA = b"%PDF-1.4 beta annual report 2025"
FILING_PRIMARY = b"%PDF-1.4 dayu filing original"
FILING_AMENDED = b"%PDF-1.4 dayu filing amended content v2"
SAME_NAME_OTHER_BYTES = b"%PDF-1.4 same name, different bytes"

SOURCES = {
    "annual": ANNUAL,
    "interim": INTERIM,
    "prospectus": PROSPECTUS,
    "ir": IR_NOTE,
    "news": NEWS,
    "beta": ANNUAL_BETA,
    "primary": FILING_PRIMARY,
    "amended": FILING_AMENDED,
    "same_name": SAME_NAME_OTHER_BYTES,
}


def _sha(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _sidecar(*, entity: str = ENT, kind: str, fiscal_year: int | None,
             provider_id: str, filing_date: str = "2026-03-01",
             sha: str | None = None, language: str = "zh",
             market: str = "CN") -> dict:
    result = {
        "schema_version": "1.0",
        "canonical_entity_id": entity,
        "display_name": "Acme" if entity == ENT else "Beta",
        "market": market,
        "security_id": "600000",
        "document_kind": kind,
        "filing_date": filing_date,
        "form_type": "FY",
        "provider": "test",
        "provider_document_id": provider_id,
        "language": language,
    }
    if fiscal_year is not None:
        result["fiscal_year"] = fiscal_year
        result["period_end"] = f"{fiscal_year}-12-31"
    if sha is not None:
        result["content_sha256"] = sha
    return result


def _write_doc(directory: Path, name: str, body: bytes, sidecar: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_bytes(body)
    (directory / f"{name}.source.json").write_text(
        json.dumps(sidecar, ensure_ascii=False), encoding="utf-8",
    )
    return path


def _write_tree(tmp_path: Path) -> None:
    companies = tmp_path / "companies"
    _write_doc(
        companies / "Acme" / "raw" / "financial_reports" / "annual",
        "2025.pdf", ANNUAL,
        _sidecar(kind="annual_report", fiscal_year=2025, provider_id="acme-ar25",
                 filing_date="2026-03-28"),
    )
    _write_doc(
        companies / "Acme" / "raw" / "financial_reports" / "interim",
        "2025H1.pdf", INTERIM,
        _sidecar(kind="semi_annual_report", fiscal_year=2025,
                 provider_id="acme-h125", filing_date="2025-08-30"),
    )
    _write_doc(
        companies / "Acme" / "raw" / "prospectus",
        "ipo.pdf", PROSPECTUS,
        _sidecar(kind="prospectus", fiscal_year=None, provider_id="acme-ipo",
                 filing_date="2021-01-20"),
    )
    _write_doc(
        companies / "Acme" / "raw" / "ir",
        "note.md", IR_NOTE,
        _sidecar(kind="investor_relations", fiscal_year=None,
                 provider_id="acme-ir-1", filing_date="2026-04-01"),
    )
    _write_doc(
        companies / "Acme" / "raw" / "news",
        "order.md", NEWS,
        _sidecar(kind="news", fiscal_year=None, provider_id="acme-news-1",
                 filing_date="2026-04-02", language="en", market="CN"),
    )
    _write_doc(
        companies / "Beta" / "raw" / "financial_reports" / "annual",
        "2025.pdf", ANNUAL_BETA,
        _sidecar(kind="annual_report", fiscal_year=2025, provider_id="beta-ar25",
                 filing_date="2026-03-28", entity=ENT_BETA),
    )
    # Same file NAME, different bytes in a second root.
    _write_doc(
        tmp_path / "dropbox" / "Stock",
        "2025.pdf", SAME_NAME_OTHER_BYTES,
        _sidecar(kind="annual_report", fiscal_year=2025, provider_id="acme-ar25",
                 filing_date="2026-03-28"),
    )
    # dayu portfolio group: one logical filing, two byte versions.
    filing_dir = tmp_path / "portfolio" / "ACME" / "filings" / "fil_x"
    filing_dir.mkdir(parents=True)
    (filing_dir / "fil_x.pdf").write_bytes(FILING_PRIMARY)
    (filing_dir / "fil_x_amended.pdf").write_bytes(FILING_AMENDED)
    (filing_dir / "meta.json").write_text(json.dumps({
        "document_id": "fil_x", "ticker": "ACME", "form_type": "FY",
        "canonical_entity_id": ENT, "display_name": "Acme", "market": "CN",
        "document_kind": "annual_report",
        "fiscal_year": 2024, "filing_date": "2025-03-30",
        "source_provider": "dayu", "source_id": "fil_x",
        "source_language": "en",
        "ingest_complete": True, "primary_document": "fil_x.pdf",
    }, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "portfolio" / "ACME" / "meta.json").write_text(
        json.dumps({"ticker": "ACME", "market": "CN"}), encoding="utf-8",
    )


def _roots(tmp_path: Path) -> tuple[RootSpec, ...]:
    return (
        RootSpec("company_raw", tmp_path / "companies", "company_raw",
                 priority=10, adapter_id="company_raw_v1", read_only=False,
                 reusable_for_filing=True, canonical_write_target="companies"),
        RootSpec("dayu_portfolio", tmp_path / "portfolio", "dayu_portfolio",
                 priority=20, adapter_id="dayu_filing_v1", read_only=True,
                 reusable_for_filing=True),
        RootSpec("dropbox_stock", tmp_path / "dropbox" / "Stock", "directory",
                 priority=30, adapter_id="sidecar_filing_v1", read_only=True,
                 reusable_for_filing=True),
    )


def _config(tmp_path: Path, roots: tuple[RootSpec, ...]) -> CatalogConfig:
    return CatalogConfig(
        project_root=tmp_path,
        catalog_dir=tmp_path / ".source_catalog",
        roots=roots,
        reusable_root_kinds=("company_raw", "dayu_portfolio", "directory"),
    )


def _build(tmp_path: Path) -> SourceCatalog:
    _write_tree(tmp_path)
    catalog = SourceCatalog(_config(tmp_path, _roots(tmp_path)))
    catalog.scan()
    return catalog


def _browse(browser: PublicDocumentBrowser, **overrides) -> dict:
    request = {
        "schema_version": BROWSE_REQUEST_SCHEMA,
        "canonical_entity_id": ENT,
        "market": None,
        "document_kinds": None,
        "fiscal_years": None,
        "language": None,
        "source_statuses": None,
        "limit": None,
        "cursor": None,
        "snapshot_id": None,
    }
    request.update(overrides)
    return browser.browse(request)


def _iter_pages(browser: PublicDocumentBrowser, first: dict, limit: int = 2):
    page = first
    while True:
        yield page
        if page["page"]["next_cursor"] is None:
            return
        page = _browse(browser, limit=limit, cursor=page["page"]["next_cursor"])


def test_catalog_browse_ports_are_typed_pathless_and_match_browser_projection(tmp_path):
    catalog = _build(tmp_path)
    try:
        records = catalog.browse_entity_records(ENT)
        assert records
        assert all(not hasattr(record, "path") for record in records)
        assert all(not hasattr(record, "relative_path") for record in records)
        assert all(not hasattr(record, "absolute_path") for record in records)

        browser = PublicDocumentBrowser(catalog)
        response = _browse(browser)
        projected_ids = {
            item["document_version_id"] for item in response["items"]
        }
        record_ids = {
            document_version_id(
                record.document_id, record.source_id, record.content_sha256,
            )
            for record in records
        }
        assert projected_ids == record_ids

        first = records[0]
        with pytest.raises(FrozenInstanceError):
            first.title = "mutated"

        document_records = catalog.browse_document_records(first.document_id)
        assert {record.source_id for record in document_records} == {
            record.source_id for record in records
            if record.document_id == first.document_id
        }
        identities = {
            (item.document_id, item.source_id, item.content_sha256)
            for item in catalog.iter_original_version_identities()
        }
        assert all(
            (record.document_id, record.source_id, record.content_sha256) in identities
            for record in records
        )
    finally:
        catalog.close()


def test_catalog_projection_preserves_legacy_date_shape_behavior():
    from company_wiki.source_catalog.service import _browse_date_or_none

    # The browse wire contract historically passed through any YYYY-MM-DD-shaped
    # metadata string; stricter calendar validation would be an unplanned API change.
    assert _browse_date_or_none("2025-13-40") == "2025-13-40"
    assert _browse_date_or_none("2025-1-04") is None


def test_catalog_bounds_version_projection_before_python_materialization(tmp_path, monkeypatch):
    catalog = _build(tmp_path)
    try:
        document_id = next(
            row.document_id for row in catalog.browse_entity_records(ENT)
            if row.content_sha256 == _sha(FILING_PRIMARY)
        )
        complete = catalog.browse_document_records(document_id)
        assert len(complete) == 2
        fetchall = catalog.reader.fetchall
        source_batch_sizes = []

        def observe(sql, params=()):
            rows = fetchall(sql, params)
            if rows and {"source_id", "content_sha256", "byte_size"} <= set(rows[0].keys()):
                source_batch_sizes.append(len(rows))
            return rows

        monkeypatch.setattr(catalog.reader, "fetchall", observe)
        (first,) = catalog.browse_document_records(document_id, limit=1)
        assert first == next(row for row in complete if row.primary)
        assert source_batch_sizes == [1]
    finally:
        catalog.close()


# --- happy path: cross-kind, pathless, complete SourceRefs -------------------


def test_browse_covers_all_document_kinds_with_complete_source_refs(tmp_path):
    catalog = _build(tmp_path)
    browser = PublicDocumentBrowser(catalog)
    result = _browse(browser)
    assert result["state"] == "available"
    kinds = {item["document_kind"] for item in result["items"]}
    assert kinds == {
        "annual_report", "semi_annual_report", "prospectus",
        "investor_relations", "news",
    }
    # dayu multi-version: both byte versions of one logical filing present,
    # current first (content-addressed document id from the primary sha)
    annual_items = [i for i in result["items"]
                    if i["document_kind"] == "annual_report"]
    dayu_docs = [i for i in annual_items
                 if i["document_id"].endswith(_sha(FILING_PRIMARY))]
    assert len(dayu_docs) == 2
    assert {i["is_current_version"] for i in dayu_docs} == {True, False}
    assert dayu_docs[0]["is_current_version"] is True
    for item in result["items"]:
        ref = item["source_ref"]
        assert ref["schema_version"] == "2.0"
        assert ref["document_id"] == item["document_id"]
        assert ref["content_sha256"] == _sha(
            SOURCES[_body_key(item)])
        assert ref["byte_size"] == len(SOURCES[_body_key(item)])
        assert ref["mime_type"]
    # facets count the filtered snapshot exactly
    total = result["page"]["total"]
    assert sum(result["facets"]["document_kind"].values()) == total
    assert result["facets"]["document_kind"]["annual_report"] == len(annual_items)
    catalog.close()


def _body_key(item: dict) -> str:
    return {
        _sha(ANNUAL): "annual", _sha(INTERIM): "interim",
        _sha(PROSPECTUS): "prospectus", _sha(IR_NOTE): "ir",
        _sha(NEWS): "news", _sha(ANNUAL_BETA): "beta",
        _sha(FILING_PRIMARY): "primary", _sha(FILING_AMENDED): "amended",
        _sha(SAME_NAME_OTHER_BYTES): "same_name",
    }[item["source_ref"]["content_sha256"]]


def test_entity_scope_excludes_other_companies_and_matches_both_channels(tmp_path):
    catalog = _build(tmp_path)
    browser = PublicDocumentBrowser(catalog)
    result = _browse(browser)
    assert all(i["source_ref"]["content_sha256"] != _sha(ANNUAL_BETA)
               for i in result["items"])
    # path-derived entity key (scanner: ticker:ACME) resolves a subset of
    # the same cabinet; the dropbox document only declares the metadata
    # channel, so the two channels legitimately differ by that doc.
    by_path_key = _browse(browser, canonical_entity_id="ticker:ACME")
    assert by_path_key["state"] == "available"
    assert {i["document_version_id"] for i in by_path_key["items"]} < \
        {i["document_version_id"] for i in result["items"]}
    dayu_current = next(
        i for i in by_path_key["items"]
        if i["document_id"].endswith(_sha(FILING_PRIMARY))
        and i["is_current_version"])
    assert dayu_current["source_ref"]["content_sha256"] == _sha(FILING_PRIMARY)
    beta = _browse(browser, canonical_entity_id=ENT_BETA)
    assert beta["state"] == "available"
    assert {i["source_ref"]["content_sha256"] for i in beta["items"]} == \
        {_sha(ANNUAL_BETA)}
    catalog.close()


# --- stable version identity: same document, different bytes -----------------


def test_same_document_id_dual_sources_get_distinct_version_ids_and_reopen(tmp_path):
    catalog = _build(tmp_path)
    browser = PublicDocumentBrowser(catalog)
    result = _browse(browser, document_kinds=["annual_report"],
                     fiscal_years=[2024])
    items = result["items"]
    assert len(items) == 2
    assert {i["document_id"] for i in items} == {items[0]["document_id"]}
    version_ids = {i["document_version_id"] for i in items}
    assert len(version_ids) == 2
    shas = {i["source_ref"]["content_sha256"] for i in items}
    assert shas == {_sha(FILING_PRIMARY), _sha(FILING_AMENDED)}
    # deterministic token == hash of the complete triple
    for item in items:
        assert item["document_version_id"] == document_version_id(
            item["document_id"], item["source_ref"]["source_id"],
            item["source_ref"]["content_sha256"],
        )
    # exact reopen per frozen version
    for item in items:
        reopened = browser.reopen_document_version({
            "schema_version": REOPEN_REQUEST_SCHEMA,
            "document_version_id": item["document_version_id"],
        })
        assert reopened["state"] == "available"
        assert reopened["document"]["source_ref"] == item["source_ref"]
        assert reopened["document"]["document_id"] == item["document_id"]
    unknown = browser.reopen_document_version(
        "cwpdv1-" + "A" * 43)
    assert unknown["state"] == "not_found"
    catalog.close()


def test_same_name_different_bytes_stays_distinct(tmp_path):
    catalog = _build(tmp_path)
    browser = PublicDocumentBrowser(catalog)
    result = _browse(browser, document_kinds=["annual_report"],
                     fiscal_years=[2025])
    shas = [i["source_ref"]["content_sha256"] for i in result["items"]]
    assert _sha(ANNUAL) in shas
    assert _sha(SAME_NAME_OTHER_BYTES) in shas
    ids = {i["document_id"] for i in result["items"]}
    assert len(ids) == len(result["items"])  # content-addressed documents
    assert _sha(ANNUAL_BETA) not in shas
    catalog.close()


# --- fixed snapshot pagination and deterministic ordering --------------------


def test_snapshot_pagination_is_exact_stable_and_sorted(tmp_path):
    catalog = _build(tmp_path)
    browser = PublicDocumentBrowser(catalog)
    first = _browse(browser, limit=3)
    assert first["page"]["total_status"] == "exact"
    collected = []
    snapshot_ids = set()
    for page in _iter_pages(browser, first, limit=3):
        snapshot_ids.add(page["page"]["snapshot_id"])
        assert page["catalog_revision"] == first["catalog_revision"]
        collected.extend(page["items"])
    assert len(collected) == first["page"]["total"]
    assert len(snapshot_ids) == 1
    # deterministic order: kind ascending groups the cabinet
    kinds = [i["document_kind"] for i in collected]
    assert kinds == sorted(kinds)
    # within one document the current version precedes historical ones
    by_doc: dict[str, list[dict]] = {}
    for item in collected:
        by_doc.setdefault(item["document_id"], []).append(item)
    for items in by_doc.values():
        if len(items) > 1:
            assert items[0]["is_current_version"] is True
            assert items[1]["is_current_version"] is False
    # replay with an explicit snapshot id serves the same page again
    replay = _browse(browser, limit=3, snapshot_id=first["page"]["snapshot_id"])
    assert [i["document_version_id"] for i in replay["items"]] == \
        [i["document_version_id"] for i in first["items"]]
    assert replay["page"]["snapshot_id"] == first["page"]["snapshot_id"]
    catalog.close()


def test_stale_snapshot_is_reported_never_mixed(tmp_path):
    catalog = _build(tmp_path)
    browser = PublicDocumentBrowser(catalog)
    first = _browse(browser, limit=2)
    cursor = first["page"]["next_cursor"]
    assert cursor is not None
    # catalog content changes between pages (a new document is indexed)
    _write_doc(
        tmp_path / "companies" / "Acme" / "raw" / "financial_reports" / "quarterly",
        "2026Q1.pdf", b"%PDF-1.4 acme quarterly 2026Q1",
        _sidecar(kind="quarterly_report", fiscal_year=2026,
                 provider_id="acme-q1-26"),
    )
    catalog.scan()
    second = _browse(browser, limit=2, cursor=cursor)
    assert second["state"] == "stale"
    assert "catalog_revision_changed" in second["reason_codes"]
    assert second["items"] == []
    assert second["catalog_revision"] != first["catalog_revision"]
    # the fresh snapshot restarts pagination coherently
    restart = _browse(browser, limit=2,
                      snapshot_id=second["page"]["snapshot_id"])
    assert restart["state"] in {"available", "partial"}
    assert restart["page"]["total"] == first["page"]["total"] + 1
    catalog.close()


def test_filter_conflicts_and_bad_tokens_are_rejected(tmp_path):
    catalog = _build(tmp_path)
    browser = PublicDocumentBrowser(catalog)
    first = _browse(browser, limit=2)
    with pytest.raises(PublicBrowseError):
        _browse(browser, cursor=first["page"]["next_cursor"],
                document_kinds=["news"])  # conflicts with pinned snapshot
    with pytest.raises(PublicBrowseError):
        _browse(browser, snapshot_id=first["page"]["snapshot_id"],
                canonical_entity_id="company-name:Acme")
    with pytest.raises(PublicBrowseError):
        _browse(browser, cursor="not-a-valid-token")
    with pytest.raises(PublicBrowseError):
        _browse(browser, limit=0)
    with pytest.raises(PublicBrowseError):
        _browse(browser, market="x" * 500)
    with pytest.raises(PublicBrowseError):
        browser.browse({"schema_version": BROWSE_REQUEST_SCHEMA})
    # F-01 (review): a null canonical entity is a blocked request, never an
    # internal crash (CLI must emit the blocked envelope with exit 2).
    with pytest.raises(PublicBrowseError):
        _browse(browser, canonical_entity_id=None)
    catalog.close()


def test_snapshot_filter_replay_is_order_insensitive_and_empty_list_is_unset(tmp_path):
    catalog = _build(tmp_path)
    browser = PublicDocumentBrowser(catalog)
    first = _browse(browser, document_kinds=["annual_report", "news"], limit=3)
    assert first["state"] == "available"
    # F-02 (review): re-sending the same filter SET in a different order is
    # a replay, not a conflict.
    replay = _browse(browser, limit=3,
                     document_kinds=["news", "annual_report"],
                     snapshot_id=first["page"]["snapshot_id"])
    assert [i["document_version_id"] for i in replay["items"]] == \
        [i["document_version_id"] for i in first["items"]]
    # F-04 (review): an empty filter list means "no filter" — same cabinet as
    # an absent filter, on fresh and replayed pages alike.
    unfiltered = _browse(browser, document_kinds=[], limit=3)
    assert unfiltered["page"]["total"] == _browse(browser, limit=3)["page"]["total"]
    catalog.close()


def test_forged_cursor_offset_beyond_total_reports_empty(tmp_path):
    catalog = _build(tmp_path)
    browser = PublicDocumentBrowser(catalog)
    first = _browse(browser, document_kinds=["news"], limit=3)
    assert first["page"]["total"] == 1
    import base64
    import json as _json
    forged = base64.urlsafe_b64encode(_json.dumps({
        "v": 1, "snapshot": first["page"]["snapshot_id"], "offset": 999999,
    }).encode("utf-8")).decode("ascii").rstrip("=")
    # F-03 (review): a past-the-end offset is reported honestly as an empty
    # page, not as a silently "available" zero-item slice.
    page = _browse(browser, cursor=forged)
    assert page["items"] == []
    assert page["state"] == "empty"
    assert "page_offset_beyond_total" in page["reason_codes"]
    assert page["page"]["next_cursor"] is None
    catalog.close()


# --- migration, missing roots, unavailable, empty ----------------------------


def test_root_migration_keeps_source_ref_resolvable_and_snapshot_valid(tmp_path):
    catalog = _build(tmp_path)
    browser = PublicDocumentBrowser(catalog)
    first = _browse(browser)  # full first page keeps the pinned snapshot
    ref = next(i["source_ref"] for i in first["items"]
               if i["processing_state"] == "active"
               and i["source_ref"]["content_sha256"] == _sha(ANNUAL))
    old_revision = first["catalog_revision"]
    catalog.close()
    # migrate the storage tree: new directory, same root ids
    migrated = tmp_path / "migrated"
    migrated.mkdir()
    (tmp_path / "companies").rename(migrated / "companies")
    roots2 = (
        RootSpec("company_raw", migrated / "companies", "company_raw",
                 priority=10, adapter_id="company_raw_v1", read_only=False,
                 reusable_for_filing=True, canonical_write_target="companies"),
        RootSpec("dayu_portfolio", tmp_path / "portfolio", "dayu_portfolio",
                 priority=20, adapter_id="dayu_filing_v1", read_only=True,
                 reusable_for_filing=True),
        RootSpec("dropbox_stock", tmp_path / "dropbox" / "Stock", "directory",
                 priority=30, adapter_id="sidecar_filing_v1", read_only=True,
                 reusable_for_filing=True),
    )
    catalog2 = SourceCatalog(CatalogConfig(
        project_root=tmp_path,
        catalog_dir=tmp_path / ".source_catalog",
        roots=roots2,
        reusable_root_kinds=("company_raw", "dayu_portfolio", "directory"),
    ))
    browser2 = PublicDocumentBrowser(catalog2)
    again = _browse(browser2, limit=2,
                    snapshot_id=first["page"]["snapshot_id"])
    # catalog content is unchanged by a path move: the pinned snapshot holds
    assert again["state"] in {"available", "partial"}
    assert again["catalog_revision"] == old_revision
    # the owner reader resolves the very same SourceRef from the new root
    reader = SourceVersionReader(catalog2)
    receipt = reader.verify_version(_as_ref(ref), purpose="source_export")
    assert receipt.content_sha256 == ref["content_sha256"]
    catalog2.close()


def _as_ref(ref: dict):
    from company_wiki.source_catalog.source_reader import SourceRef
    return SourceRef(**ref)


def test_missing_root_in_config_yields_partial_state(tmp_path):
    catalog = _build(tmp_path)
    catalog.close()
    reduced = SourceCatalog(CatalogConfig(
        project_root=tmp_path,
        catalog_dir=tmp_path / ".source_catalog",
        roots=(
            RootSpec("company_raw", tmp_path / "companies", "company_raw",
                     priority=10, adapter_id="company_raw_v1", read_only=False,
                     reusable_for_filing=True, canonical_write_target="companies"),
        ),
        reusable_root_kinds=("company_raw",),
    ))
    browser = PublicDocumentBrowser(reduced)
    result = _browse(browser)
    assert result["page"]["total"] > 0
    assert any(i["storage_state"] == "not_resolvable" for i in result["items"])
    assert result["state"] == "partial"
    assert "some_versions_not_resolvable" in result["reason_codes"]
    reduced.close()


def test_filters_empty_result_is_reported_as_empty(tmp_path):
    catalog = _build(tmp_path)
    browser = PublicDocumentBrowser(catalog)
    result = _browse(browser, fiscal_years=[1999])
    assert result["state"] == "empty"
    assert result["items"] == []
    assert result["reason_codes"] == ["no_documents_match_filters"]
    assert result["page"]["total"] == 0
    assert result["facets"] == {name: {} for name in (
        "document_kind", "language", "source_status", "market", "fiscal_year")}
    catalog.close()


def _run_cli(config_path: Path, payload: dict | str,
             cwd: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    data = (json.dumps(payload) if isinstance(payload, dict)
            else payload).encode("utf-8")
    return subprocess.run(
        [sys.executable, "-B",
         "-m", "company_wiki.source_catalog.public_document_browser_cli",
         "--config", str(config_path)],
        input=data, capture_output=True, cwd=str(cwd), env=env,
    )


def _write_cli_config(tmp_path: Path) -> Path:
    config_path = tmp_path / "source_catalog.yaml"
    config_path.write_text(json.dumps({
        "schema_version": "1.0",
        "catalog_dir": str(tmp_path / ".source_catalog"),
        "reusable_root_kinds": ["company_raw", "dayu_portfolio", "directory"],
        "roots": [
            {"root_id": "company_raw", "kind": "company_raw",
             "path": str(tmp_path / "companies"), "priority": 10},
            {"root_id": "dayu_portfolio", "kind": "dayu_portfolio",
             "path": str(tmp_path / "portfolio"), "priority": 20},
            {"root_id": "dropbox_stock", "kind": "directory",
             "path": str(tmp_path / "dropbox" / "Stock"), "priority": 30},
        ],
    }), encoding="utf-8")
    return config_path


def test_missing_catalog_is_unavailable_via_cli(tmp_path):
    empty_root = tmp_path / "none"
    empty_root.mkdir()
    config_path = tmp_path / "source_catalog.yaml"
    config_path.write_text(json.dumps({
        "schema_version": "1.0",
        "catalog_dir": str(tmp_path / ".missing_catalog"),
        "reusable_root_kinds": ["company_raw"],
        "roots": [{
            "root_id": "company_raw", "kind": "company_raw",
            "path": str(empty_root), "priority": 10,
        }],
    }), encoding="utf-8")
    request = json.dumps({
        "schema_version": BROWSE_REQUEST_SCHEMA,
        "canonical_entity_id": ENT,
        "market": None, "document_kinds": None, "fiscal_years": None,
        "language": None, "source_statuses": None,
        "limit": None, "cursor": None, "snapshot_id": None,
    })
    proc = _run_cli(config_path, request, tmp_path)
    assert proc.returncode == 2
    error = json.loads(proc.stderr.decode("utf-8").splitlines()[-1])
    assert error["state"] == "unavailable"


# --- CLI end-to-end and zero path leakage ------------------------------------


def test_cli_browse_and_reopen_roundtrip(tmp_path):
    catalog = _build(tmp_path)
    catalog.close()
    config_path = _write_cli_config(tmp_path)

    def run(payload: dict | str) -> subprocess.CompletedProcess:
        return _run_cli(config_path, payload, tmp_path)

    browse_request = {
        "schema_version": BROWSE_REQUEST_SCHEMA,
        "canonical_entity_id": ENT,
        "market": None, "document_kinds": None, "fiscal_years": None,
        "language": None, "source_statuses": None,
        "limit": 4, "cursor": None, "snapshot_id": None,
    }
    proc = run(browse_request)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout.decode("utf-8"))
    assert result["state"] in {"available", "partial"}
    assert result["page"]["total"] >= 8

    reopen_request = {
        "schema_version": REOPEN_REQUEST_SCHEMA,
        "document_version_id": result["items"][0]["document_version_id"],
    }
    proc = run(reopen_request)
    assert proc.returncode == 0, proc.stderr
    reopened = json.loads(proc.stdout.decode("utf-8"))
    assert reopened["state"] == "available"
    assert reopened["document"]["source_ref"] == result["items"][0]["source_ref"]

    bad = dict(browse_request, limit=0)
    proc = run(bad)
    assert proc.returncode == 2
    assert json.loads(proc.stderr.decode("utf-8").splitlines()[-1])["state"] \
        == "blocked"

    # F-01 (review RED): a null canonical entity is a blocked request with
    # the error envelope — never an internal traceback with exit 1.
    proc = run(dict(browse_request, canonical_entity_id=None))
    assert proc.returncode == 2, proc.stderr
    assert json.loads(proc.stderr.decode("utf-8").splitlines()[-1]) == {
        "schema_version": "company-wiki-public-document-browse/1",
        "state": "blocked",
        "reason": "invalid_canonical_entity_id",
    }

    # duplicate JSON keys are rejected
    proc = _run_cli(
        config_path,
        json.dumps(browse_request)[:-1] + ',"limit":4,"limit":4}',
        tmp_path,
    )
    assert proc.returncode == 2
    assert json.loads(proc.stderr.decode("utf-8").splitlines()[-1])["state"] \
        == "blocked"
    _assert_no_path_leak(json.dumps(result) + json.dumps(reopened), tmp_path)


@pytest.mark.parametrize(
    ("entry", "reason"),
    [("request", "invalid_request"), ("snapshot", "invalid_snapshot_id")],
)
def test_cli_reports_json_decoder_stack_failure_without_traceback(tmp_path, monkeypatch, capsys, entry, reason):
    from io import BytesIO
    from types import SimpleNamespace

    from company_wiki import wire_json
    from company_wiki.source_catalog import document_browser_command as cli

    catalog = _build(tmp_path)
    catalog.close()
    config_path = _write_cli_config(tmp_path)
    if entry == "request":
        targeted_json = json.dumps({"schema_version": BROWSE_REQUEST_SCHEMA})
        request_json = targeted_json
    else:
        targeted_json = json.dumps({"v": 1, "entity": ENT})
        token = base64.urlsafe_b64encode(targeted_json.encode("utf-8"))
        request_json = json.dumps({
            "schema_version": BROWSE_REQUEST_SCHEMA,
            "canonical_entity_id": ENT,
            "market": None, "document_kinds": None, "fiscal_years": None,
            "language": None, "source_statuses": None, "limit": None, "cursor": None,
            "snapshot_id": token.decode().rstrip("="),
        })

    loads = wire_json.json.loads

    def fail_one_decode(raw, *args, **kwargs):
        if raw == targeted_json:
            raise RecursionError("simulated runtime stack limit")
        return loads(raw, *args, **kwargs)

    monkeypatch.setattr(wire_json.json, "loads", fail_one_decode)
    monkeypatch.setattr(cli.sys, "stdin", SimpleNamespace(buffer=BytesIO(request_json.encode("utf-8"))))
    assert cli.main(["--config", str(config_path)]) == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert json.loads(output.err) == {
        "schema_version": "company-wiki-public-document-browse/1",
        "state": "blocked",
        "reason": reason,
    }
    _assert_no_path_leak(output.err, tmp_path)


def test_invalid_catalog_locator_does_not_advertise_resolvable_original(tmp_path):
    with closing(_build(tmp_path)) as catalog:
        browser = PublicDocumentBrowser(catalog)
        original_sha = _sha(ANNUAL)
        before = next(item for item in _browse(browser)["items"]
                      if item["source_ref"]["content_sha256"] == original_sha)
        assert before["storage_state"] == "resolvable"
        ref = before["source_ref"]
        with catalog.store.transaction() as connection:
            connection.execute(
                "UPDATE locations SET relative_path=? WHERE document_id=? AND source_id=?",
                ("../escape.pdf", ref["document_id"], ref["source_id"]),
            )
        result = _browse(browser)
        after = next(item for item in result["items"] if item["source_ref"] == ref)
        assert result["state"] == "partial"
        assert after["storage_state"] == "not_resolvable"
        assert browser.reopen_document_version(before["document_version_id"])["document"] == after
        _assert_no_path_leak(json.dumps(after), tmp_path)


def _assert_no_path_leak(payload: str, tmp_path: Path) -> None:
    for marker in (
        str(tmp_path), str(tmp_path.resolve()), "relative_path",
        "absolute_path", "catalog.sqlite3", "source_catalog.yaml",
    ):
        assert marker not in payload, marker


def test_browse_response_never_leaks_paths_or_locations(tmp_path):
    catalog = _build(tmp_path)
    browser = PublicDocumentBrowser(catalog)
    result = _browse(browser, limit=2)
    payload = json.dumps(result, ensure_ascii=True)
    for marker in (
        str(tmp_path), str(tmp_path.resolve()), "relative_path",
        "absolute_path", ".source_catalog", "catalog.sqlite3",
        "companies", "portfolio", "dropbox", os.sep if os.sep != "/" else "never",
    ):
        assert marker not in payload, marker
    for item in result["items"]:
        version_id = item["document_version_id"]
        assert "/" not in version_id and "\\" not in version_id
        assert version_id.startswith("cwpdv1-")
        assert version_id.isascii()
    # cursors and snapshot tokens carry no path either
    page2 = _browse(browser, limit=1)
    tokens = json.dumps([
        result["page"]["snapshot_id"], page2["page"]["snapshot_id"],
        page2["page"]["next_cursor"],
    ])
    for marker in (str(tmp_path), str(tmp_path.resolve()), os.sep, "companies"):
        assert marker not in tokens, marker
    catalog.close()


# --- read-only security_hints & display_name fallback bridge -----------------


def _record_verified_assertion(
    catalog: SourceCatalog,
    *,
    assertion_id: str,
    body: bytes,
    entity: str | None,
    market: str | None,
    security_id: str,
    supersedes: str | None = None,
    visibility_state: str = "active",
    decision: str = "verified",
) -> None:
    digest = _sha(body)
    doc_id = f"urn:company-wiki:document:sha256:{digest}"
    src_id = f"urn:company-wiki:source:sha256:{digest}"
    with catalog.store.transaction() as connection:
        connection.execute(
            """INSERT INTO source_metadata_assertions(
                assertion_id, source_id, document_id, entity, market, security_id,
                document_kind, content_sha256, evidence_basis, evidence_json,
                decision, supersedes_assertion_id, created_at, created_by,
                schema_version, visibility_state
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                assertion_id, src_id, doc_id, entity, market, security_id,
                "annual_report", digest, "source-facts", "{}",
                decision, supersedes, "2026-04-01T00:00:00Z", "test",
                "1.0", visibility_state,
            ),
        )


def _hint_sidecar(
    *,
    security_id: str | None = None,
    market: str | None = None,
    kind: str = "annual_report",
    fiscal_year: int | None = 2025,
    provider_id: str = "p1",
    canonical_entity_id: str | None = None,
    display_name: str | None = None,
) -> dict:
    payload: dict = {
        "schema_version": "1.0",
        "document_kind": kind,
        "filing_date": "2026-03-30",
        "form_type": "FY",
        "provider": "test",
        "provider_document_id": provider_id,
        "language": "zh",
    }
    if security_id is not None:
        payload["security_id"] = security_id
    if market is not None:
        payload["market"] = market
    if fiscal_year is not None:
        payload["fiscal_year"] = fiscal_year
        payload["period_end"] = f"{fiscal_year}-12-31"
    if canonical_entity_id is not None:
        payload["canonical_entity_id"] = canonical_entity_id
    if display_name is not None:
        payload["display_name"] = display_name
    return payload


def _build_hint_catalog(tmp_path: Path) -> tuple[SourceCatalog, dict[str, bytes]]:
    companies = tmp_path / "companies"
    dropbox = tmp_path / "dropbox" / "Stock"

    docs: dict[str, bytes] = {
        "csc_cn_ar": b"%PDF-1.4 csc financial cn 601066 annual",
        "csc_cn_res": b"%PDF-1.4 csc financial cn 601066 research",
        "csc_cn_dup": b"%PDF-1.4 csc financial cn 601066 shared with dropbox",
        "tencent_hk_ar": b"%PDF-1.4 tencent hk 00700 annual",
        "tencent_hk_tok": b"%PDF-1.4 tencent hk 00700 token only",
        "tencent_cn_tag": b"%PDF-1.4 tencent cn-tagged broker research",
        "cn_000700": b"%PDF-1.4 cn 000700 unrelated company",
        "byd_null_mkt": b"%PDF-1.4 byd 002594 null market assertion",
        "catl_ar": b"%PDF-1.4 catl 300750 annual",
        "catl_no_tok": b"%PDF-1.4 catl note without ticker token",
        "other_shidai": b"%PDF-1.4 unrelated shidai company doc",
        "superseded_doc": b"%PDF-1.4 superseded assertion doc",
        "unresolved_only": b"%PDF-1.4 unresolved dropbox doc with 601066",
        "us_msft_doc": b"%PDF-1.4 msft us 10-k via ticker entity",
        "cn_abcd_doc": b"%PDF-1.4 cn doc under ascii ticker entity ABCD",
        "us_ge_doc": b"%PDF-1.4 ge us 10-k",
        "cn_ge_doc": b"%PDF-1.4 unrelated cn doc with ge token",
        "us_v_assert": b"%PDF-1.4 visa us 1-char assertion doc",
        "us_v_tok_only": b"%PDF-1.4 unrelated us doc with 1-char v token",
        "legacy_ceid_doc": b"%PDF-1.4 legacy canonical entity id doc",
    }

    _write_doc(
        companies / "中信建投" / "raw" / "annual",
        "2025.pdf", docs["csc_cn_ar"],
        _hint_sidecar(security_id="601066", market="CN", provider_id="csc-ar"),
    )
    _write_doc(
        companies / "中信建投" / "raw" / "research",
        "res.pdf", docs["csc_cn_res"],
        _hint_sidecar(security_id="601066", market="CN", kind="broker_research",
                      fiscal_year=None, provider_id="csc-res"),
    )
    # Same bytes in both company_raw and dropbox -> has BOTH resolved and unresolved:* entities.
    _write_doc(
        companies / "中信建投" / "raw" / "news",
        "shared.pdf", docs["csc_cn_dup"],
        _hint_sidecar(security_id="601066", market="CN", kind="news",
                      fiscal_year=None, provider_id="csc-dup"),
    )
    _write_doc(
        dropbox, "shared.pdf", docs["csc_cn_dup"],
        _hint_sidecar(security_id="601066", market="CN", kind="news",
                      fiscal_year=None, provider_id="csc-dup-dbx"),
    )
    # Unresolved-only doc in dropbox carrying ticker 601066 -> MUST be excluded.
    _write_doc(
        dropbox, "unresolved_601066.pdf", docs["unresolved_only"],
        _hint_sidecar(security_id="601066", market="CN", kind="broker_research",
                      fiscal_year=None, provider_id="dbx-unres"),
    )

    _write_doc(
        companies / "腾讯" / "raw" / "annual",
        "2025.pdf", docs["tencent_hk_ar"],
        _hint_sidecar(security_id="00700", market="HK", provider_id="tc-ar"),
    )
    _write_doc(
        companies / "腾讯" / "raw" / "ir",
        "ir.pdf", docs["tencent_hk_tok"],
        _hint_sidecar(security_id="00700", market="HK", kind="investor_relations",
                      fiscal_year=None, provider_id="tc-ir"),
    )
    _write_doc(
        companies / "腾讯" / "raw" / "research",
        "cn_res.pdf", docs["tencent_cn_tag"],
        _hint_sidecar(security_id="00700", market="CN", kind="broker_research",
                      fiscal_year=None, provider_id="tc-cn-res"),
    )
    _write_doc(
        companies / "无关A股" / "raw" / "annual",
        "2025.pdf", docs["cn_000700"],
        _hint_sidecar(security_id="000700", market="CN", provider_id="cn-000700"),
    )

    _write_doc(
        companies / "比亚迪" / "raw" / "annual",
        "2025.pdf", docs["byd_null_mkt"],
        _hint_sidecar(security_id="002594", market=None, provider_id="byd-ar"),
    )

    _write_doc(
        companies / "宁德时代" / "raw" / "annual",
        "2025.pdf", docs["catl_ar"],
        _hint_sidecar(security_id="300750", market="CN", provider_id="catl-ar"),
    )
    _write_doc(
        companies / "宁德时代" / "raw" / "news",
        "update.pdf", docs["catl_no_tok"],
        _hint_sidecar(security_id=None, market="CN", kind="news",
                      fiscal_year=None, provider_id="catl-news"),
    )
    _write_doc(
        companies / "时代新材" / "raw" / "annual",
        "2025.pdf", docs["other_shidai"],
        _hint_sidecar(security_id="600458", market="CN", provider_id="shidai-ar"),
    )

    _write_doc(
        companies / "更正样本" / "raw" / "annual",
        "2025.pdf", docs["superseded_doc"],
        _hint_sidecar(security_id=None, market="CN", provider_id="sup-ar"),
    )

    # US ticker:MSFT entity match (no security_id sidecar) + CN market doc under ticker:ABCD
    # + US 2-char alpha ticker GE + CN doc with token "ge"
    _write_doc(
        companies / "MSFT" / "raw" / "annual",
        "2025.pdf", docs["us_msft_doc"],
        _hint_sidecar(security_id=None, market="US", provider_id="us-msft"),
    )
    _write_doc(
        companies / "ABCD" / "raw" / "news",
        "note.pdf", docs["cn_abcd_doc"],
        _hint_sidecar(security_id=None, market="CN", kind="news",
                      fiscal_year=None, provider_id="cn-abcd"),
    )
    _write_doc(
        companies / "GeneralElectric" / "raw" / "annual",
        "2025.pdf", docs["us_ge_doc"],
        _hint_sidecar(security_id="GE", market="US", provider_id="us-ge"),
    )
    _write_doc(
        companies / "某A股" / "raw" / "news",
        "ge.pdf", docs["cn_ge_doc"],
        _hint_sidecar(security_id="GE", market="CN", kind="news",
                      fiscal_year=None, provider_id="cn-ge"),
    )

    # 1-char US ticker "V": assertion-backed matches, bare token-only does not
    _write_doc(
        companies / "Visa" / "raw" / "annual",
        "2025.pdf", docs["us_v_assert"],
        _hint_sidecar(security_id="V", market="US", provider_id="v-ar"),
    )
    _write_doc(
        companies / "OtherUS" / "raw" / "news",
        "note.pdf", docs["us_v_tok_only"],
        _hint_sidecar(security_id="V", market="US", kind="news",
                      fiscal_year=None, provider_id="v-tok"),
    )

    # Document carrying a legacy canonical_entity_id different from StockWiki ENT_...
    _write_doc(
        companies / "万华化学" / "raw" / "annual",
        "2025.pdf", docs["legacy_ceid_doc"],
        _hint_sidecar(
            security_id="600309", market="CN", provider_id="wh-ar",
            canonical_entity_id="ent-legacy-old-id", display_name="万华化学",
        ),
    )

    catalog = SourceCatalog(_config(tmp_path, _roots(tmp_path)))
    catalog.scan()

    _record_verified_assertion(
        catalog, assertion_id="a-csc-cn", body=docs["csc_cn_ar"],
        entity="中信建投", market="CN", security_id="601066",
    )
    _record_verified_assertion(
        catalog, assertion_id="a-tc-hk", body=docs["tencent_hk_ar"],
        entity="腾讯控股", market="HK", security_id="00700",
    )
    _record_verified_assertion(
        catalog, assertion_id="a-byd-null", body=docs["byd_null_mkt"],
        entity="比亚迪", market=None, security_id="002594",
    )
    _record_verified_assertion(
        catalog, assertion_id="a-catl-cn", body=docs["catl_ar"],
        entity="宁德时代", market="CN", security_id="300750",
    )
    _record_verified_assertion(
        catalog, assertion_id="a-sup-old", body=docs["superseded_doc"],
        entity="更正样本", market="CN", security_id="300750",
    )
    _record_verified_assertion(
        catalog, assertion_id="a-sup-new", body=docs["superseded_doc"],
        entity="更正样本", market="CN", security_id="300751",
        supersedes="a-sup-old",
    )
    _record_verified_assertion(
        catalog, assertion_id="a-visa-us", body=docs["us_v_assert"],
        entity="Visa Inc.", market="US", security_id="V",
    )
    return catalog, docs


def test_browse_request_optional_hint_fields_validation(tmp_path):
    with closing(_build(tmp_path)) as catalog:
        browser = PublicDocumentBrowser(catalog)

        # Existing 10-field request passes unchanged.
        baseline = _browse(browser)
        assert baseline["state"] == "available"

        # Unknown extra field is still rejected with request_fields_not_exact.
        with pytest.raises(PublicBrowseError, match="request_fields_not_exact"):
            _browse(browser, unknown_field="nope")

        # Null / empty optional hint fields are accepted cleanly.
        assert _browse(browser, security_hints=None, display_name=None)["page"]["total"] \
            == baseline["page"]["total"]
        assert _browse(browser, security_hints=[], display_name=None)["page"]["total"] \
            == baseline["page"]["total"]

        # Up to 16 security_hints dicts (including omitted market) are accepted.
        sixteen = [{"market": "cn", "ticker": f"6000{i:02d}"} for i in range(15)] + [
            {"ticker": "MSFT"},
        ]
        assert _browse(browser, security_hints=sixteen)["state"] == "available"

        # Invalid security_hints payloads are rejected cleanly.
        for bad_hints in (
            "300750",
            {"market": "CN", "ticker": "300750"},
            [{"market": "CN", "ticker": f"6000{i:02d}"} for i in range(17)],
            ["300750"],
            [{"market": "CN"}],
            [{"market": "CN", "ticker": ""}],
            [{"market": "CN", "ticker": "   "}],
            [{"market": "CN", "ticker": 300750}],
            [{"market": "CN", "ticker": "X" * 33}],
            [{"market": "", "ticker": "300750"}],
            [{"market": 123, "ticker": "300750"}],
            [{"market": "M" * 33, "ticker": "300750"}],
            [{"market": "CN", "ticker": "300750", "extra": "bad"}],
        ):
            with pytest.raises(PublicBrowseError, match="invalid_security_hints"):
                _browse(browser, security_hints=bad_hints)

        # Invalid display_name payloads are rejected cleanly.
        for bad_name in ("", "   ", 123, ["Acme"], "A" * 201):
            with pytest.raises(PublicBrowseError, match="invalid_display_name"):
                _browse(browser, display_name=bad_name)


def test_browse_merges_and_deduplicates_direct_entity_and_hints(tmp_path):
    """When hints are supplied alongside a direct canonical_entity_id, both direct
    records and hint-matched records are merged and deduplicated cleanly."""
    with closing(_build(tmp_path)) as catalog:
        browser = PublicDocumentBrowser(catalog)

        # Direct entity (ENT = Acme) has Acme docs; hints matching Beta merge
        # Beta's doc without duplicating Acme's docs.
        direct = _browse(browser, canonical_entity_id=ENT)
        direct_ids = [item["document_version_id"] for item in direct["items"]]
        assert len(direct_ids) == len(set(direct_ids))

        merged_overlap = _browse(
            browser,
            canonical_entity_id=ENT,
            display_name="Acme",
        )
        merged_overlap_ids = [item["document_version_id"] for item in merged_overlap["items"]]
        assert len(merged_overlap_ids) == len(set(merged_overlap_ids))
        assert set(merged_overlap_ids) == set(direct_ids)

        merged_union = _browse(
            browser,
            canonical_entity_id=ENT,
            display_name="Beta",
        )
        assert merged_union["state"] == "available"
        union_ids = [item["document_version_id"] for item in merged_union["items"]]
        assert len(union_ids) == len(set(union_ids))
        assert set(direct_ids) < set(union_ids)
        assert any(
            item["source_ref"]["content_sha256"] == _sha(ANNUAL_BETA)
            for item in merged_union["items"]
        )


def test_browse_hint_fallback_assertions_tokens_hk_padding_and_no_cross_market_leakage(tmp_path):
    catalog, docs = _build_hint_catalog(tmp_path)
    try:
        browser = PublicDocumentBrowser(catalog)

        # HK 06066 must NOT leak CN 601066 (中信建投 A-share) documents.
        hk_06066 = _browse(
            browser,
            canonical_entity_id="ENT_csc-hk-0001",
            security_hints=[{"market": "HK", "ticker": "06066"}],
        )
        assert hk_06066["state"] == "empty"
        assert hk_06066["items"] == []

        # CN 601066 matches assertion + token + resolved+unresolved dual-linked doc,
        # and strictly excludes unresolved-only dropbox doc.
        cn_601066 = _browse(
            browser,
            canonical_entity_id="ENT_csc-cn-0001",
            security_hints=[{"market": "CN", "ticker": "601066"}],
        )
        assert cn_601066["state"] == "available"
        cn_shas = {item["source_ref"]["content_sha256"] for item in cn_601066["items"]}
        assert cn_shas == {
            _sha(docs["csc_cn_ar"]),
            _sha(docs["csc_cn_res"]),
            _sha(docs["csc_cn_dup"]),
        }
        assert _sha(docs["unresolved_only"]) not in cn_shas

        # HK leading-zero padding ("700" / "0700" / "00700") matches HK 00700 docs
        # and excludes CN 000700 and CN-market-tagged 00700 docs.
        expected_hk_shas = {_sha(docs["tencent_hk_ar"]), _sha(docs["tencent_hk_tok"])}
        for hk_ticker in ("700", "0700", "00700"):
            hk_res = _browse(
                browser,
                canonical_entity_id="ENT_tencent-hk",
                security_hints=[{"market": "HK", "ticker": hk_ticker}],
            )
            assert hk_res["state"] == "available", hk_ticker
            got_shas = {item["source_ref"]["content_sha256"] for item in hk_res["items"]}
            assert got_shas == expected_hk_shas, hk_ticker

        # NULL-market verified assertion (002594) matches CN/002594.
        byd_res = _browse(
            browser,
            canonical_entity_id="ENT_byd-cn",
            security_hints=[{"market": "CN", "ticker": "002594"}],
        )
        assert {i["source_ref"]["content_sha256"] for i in byd_res["items"]} == {
            _sha(docs["byd_null_mkt"]),
        }

        # Superseded assertion: old 300750 assertion no longer matches; new 300751 does.
        catl_only = _browse(
            browser,
            canonical_entity_id="ENT_catl-cn",
            security_hints=[{"market": "CN", "ticker": "300750"}],
        )
        assert _sha(docs["superseded_doc"]) not in {
            i["source_ref"]["content_sha256"] for i in catl_only["items"]
        }
        sup_new = _browse(
            browser,
            canonical_entity_id="ENT_sup-new",
            security_hints=[{"market": "CN", "ticker": "300751"}],
        )
        assert {i["source_ref"]["content_sha256"] for i in sup_new["items"]} == {
            _sha(docs["superseded_doc"]),
        }

        # US ticker:MSFT entity match via entities.entity_id = 'ticker:MSFT',
        # and ticker:ABCD with market='CN' excluded for market='US'.
        us_msft = _browse(
            browser,
            canonical_entity_id="ENT_us-msft",
            security_hints=[{"market": "US", "ticker": "MSFT"}],
        )
        assert {i["source_ref"]["content_sha256"] for i in us_msft["items"]} == {
            _sha(docs["us_msft_doc"]),
        }
        us_abcd = _browse(
            browser,
            canonical_entity_id="ENT_us-abcd",
            security_hints=[{"market": "US", "ticker": "ABCD"}],
        )
        assert us_abcd["state"] == "empty"
        assert us_abcd["items"] == []

        # US 2-char alpha ticker matches US GE and excludes CN doc with token "ge".
        us_ge = _browse(
            browser,
            canonical_entity_id="ENT_us-ge",
            security_hints=[{"market": "US", "ticker": "GE"}],
        )
        assert {i["source_ref"]["content_sha256"] for i in us_ge["items"]} == {
            _sha(docs["us_ge_doc"]),
        }

        # US 1-char ticker "V" matches assertion-backed doc only, not bare token-only doc.
        us_v = _browse(
            browser,
            canonical_entity_id="ENT_us-visa",
            security_hints=[{"market": "US", "ticker": "V"}],
        )
        assert {i["source_ref"]["content_sha256"] for i in us_v["items"]} == {
            _sha(docs["us_v_assert"]),
        }
    finally:
        catalog.close()


def test_browse_hint_fallback_display_name_and_cn_legal_name_corroboration(tmp_path):
    catalog, docs = _build_hint_catalog(tmp_path)
    try:
        browser = PublicDocumentBrowser(catalog)

        # Exact display_name matches company-name:宁德时代 even without security_hints.
        exact = _browse(
            browser,
            canonical_entity_id="ENT_catl-exact",
            display_name="宁德时代",
        )
        assert {i["source_ref"]["content_sha256"] for i in exact["items"]} == {
            _sha(docs["catl_ar"]),
            _sha(docs["catl_no_tok"]),
        }

        # Full CN legal name WITH matching ticker pulls in all docs of company-name:宁德时代
        # (including catl_no_tok) without touching unrelated 时代新材.
        corroborated = _browse(
            browser,
            canonical_entity_id="ENT_catl-full",
            security_hints=[{"market": "CN", "ticker": "300750"}],
            display_name="宁德时代新能源科技股份有限公司",
        )
        corroborated_shas = {
            i["source_ref"]["content_sha256"] for i in corroborated["items"]
        }
        assert corroborated_shas == {
            _sha(docs["catl_ar"]),
            _sha(docs["catl_no_tok"]),
        }
        assert _sha(docs["other_shidai"]) not in corroborated_shas

        # Full CN legal name WITHOUT security_hints or with WRONG ticker NEVER guesses.
        no_ticker = _browse(
            browser,
            canonical_entity_id="ENT_catl-no-hints",
            display_name="宁德时代新能源科技股份有限公司",
        )
        assert no_ticker["state"] == "empty"
        assert no_ticker["items"] == []

        wrong_ticker = _browse(
            browser,
            canonical_entity_id="ENT_catl-wrong-ticker",
            security_hints=[{"market": "CN", "ticker": "999999"}],
            display_name="宁德时代新能源科技股份有限公司",
        )
        assert wrong_ticker["state"] == "empty"
        assert wrong_ticker["items"] == []

        # Never match unresolved:* entity by display_name.
        unres = _browse(
            browser,
            canonical_entity_id="ENT_unres-attempt",
            display_name="Unresolved (dropbox_stock)",
        )
        assert unres["state"] == "empty"
        assert unres["items"] == []
    finally:
        catalog.close()


def test_browse_hint_fallback_cwp_adapter_contract_pagination_reopen_and_cli(tmp_path):
    catalog, docs = _build_hint_catalog(tmp_path)
    try:
        browser = PublicDocumentBrowser(catalog)

        # CwpSourceAdapter contract: canonical_entity.requested_key == entity_id
        # and canonical_entity.canonical_entity_id in (None, entity_id), even when
        # a matched doc carries a different legacy canonical_entity_id in metadata.
        ent_wh = "ENT_006748fe-0000-4000-8000-000000000004"
        wh_res = _browse(
            browser,
            canonical_entity_id=ent_wh,
            security_hints=[{"market": "CN", "ticker": "600309"}],
            display_name="万华化学集团股份有限公司",
        )
        assert wh_res["state"] == "available"
        assert wh_res["page"]["total"] == 1
        assert wh_res["canonical_entity"]["requested_key"] == ent_wh
        assert wh_res["canonical_entity"]["canonical_entity_id"] in (None, ent_wh)
        assert wh_res["canonical_entity"]["canonical_entity_id"] is None

        # Exact reopen_document_version roundtrip on fallback-browsed item.
        item0 = wh_res["items"][0]
        reopened = browser.reopen_document_version({
            "schema_version": REOPEN_REQUEST_SCHEMA,
            "document_version_id": item0["document_version_id"],
        })
        assert reopened["state"] == "available"
        assert reopened["document"]["document_version_id"] == item0["document_version_id"]
        assert reopened["document"]["source_ref"] == item0["source_ref"]
        assert reopened["document"]["source_ref"]["content_sha256"] == _sha(
            docs["legacy_ceid_doc"]
        )

        # Snapshot/cursor pagination stays pinned cleanly across hint-browsed pages.
        ent_csc = "ENT_csc-paged-0001"
        hints_csc = [{"market": "CN", "ticker": "601066"}]
        page1 = _browse(
            browser,
            canonical_entity_id=ent_csc,
            security_hints=hints_csc,
            limit=2,
        )
        assert page1["page"]["total"] == 3
        assert len(page1["items"]) == 2
        assert page1["page"]["next_cursor"] is not None
        page2 = _browse(
            browser,
            canonical_entity_id=ent_csc,
            security_hints=hints_csc,
            limit=2,
            cursor=page1["page"]["next_cursor"],
        )
        assert page2["state"] == "available"
        assert len(page2["items"]) == 1
        assert page2["page"]["next_cursor"] is None
        assert page2["catalog_revision"] == page1["catalog_revision"]
        all_ids = [i["document_version_id"] for i in page1["items"] + page2["items"]]
        assert len(set(all_ids)) == 3
    finally:
        catalog.close()

    # CLI roundtrip + zero-write check + zero path leak.
    config_path = _write_cli_config(tmp_path)
    db_path = tmp_path / ".source_catalog" / "catalog.sqlite3"
    before_bytes = db_path.read_bytes()
    cli_req = {
        "schema_version": BROWSE_REQUEST_SCHEMA,
        "canonical_entity_id": "ENT_99ebb735-0000-4000-8000-000000000001",
        "market": None, "document_kinds": None, "fiscal_years": None,
        "language": None, "source_statuses": None,
        "limit": 10, "cursor": None, "snapshot_id": None,
        "security_hints": [{"market": "CN", "ticker": "300750"}],
        "display_name": "宁德时代新能源科技股份有限公司",
    }
    proc = _run_cli(config_path, cli_req, tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert db_path.read_bytes() == before_bytes
    cli_res = json.loads(proc.stdout.decode("utf-8"))
    assert cli_res["state"] == "available"
    assert cli_res["page"]["total"] == 2
    _assert_no_path_leak(json.dumps(cli_res), tmp_path)

    bad_proc = _run_cli(config_path, dict(cli_req, security_hints="bad"), tmp_path)
    assert bad_proc.returncode == 2
    assert json.loads(bad_proc.stderr.decode("utf-8").splitlines()[-1]) == {
        "schema_version": "company-wiki-public-document-browse/1",
        "state": "blocked",
        "reason": "invalid_security_hints",
    }


# --- BCP-47 language prefix matching -----------------------------------------


def test_browse_language_filter_matches_bcp47_prefixes_case_insensitively(tmp_path):
    companies = tmp_path / "companies"
    base_dir = companies / "Acme" / "raw" / "financial_reports" / "annual"
    lang_docs: dict[str, bytes] = {
        "zh": b"%PDF-1.4 acme lang zh",
        "zh-CN": b"%PDF-1.4 acme lang zh-CN",
        "zh-Hans": b"%PDF-1.4 acme lang zh-Hans",
        "zh-HK": b"%PDF-1.4 acme lang zh-HK",
        "zh-TW": b"%PDF-1.4 acme lang zh-TW",
        "zh-CN-x-custom": b"%PDF-1.4 acme lang zh-CN-x-custom",
        "en": b"%PDF-1.4 acme lang en",
        "en-US": b"%PDF-1.4 acme lang en-US",
        "en-GB": b"%PDF-1.4 acme lang en-GB",
    }
    for idx, (lang, body) in enumerate(lang_docs.items(), start=1):
        _write_doc(
            base_dir,
            f"doc_{idx}.pdf",
            body,
            _sidecar(
                kind="annual_report",
                fiscal_year=2024,
                provider_id=f"acme-lang-{idx}",
                filing_date="2025-03-15",
                language=lang,
            ),
        )
    # Also include a document with language=None in sidecar (omitted).
    no_lang_body = b"%PDF-1.4 acme lang missing"
    no_lang_sidecar = _sidecar(
        kind="annual_report",
        fiscal_year=2024,
        provider_id="acme-lang-none",
        filing_date="2025-03-15",
    )
    del no_lang_sidecar["language"]
    _write_doc(base_dir, "doc_none.pdf", no_lang_body, no_lang_sidecar)

    catalog = SourceCatalog(_config(tmp_path, _roots(tmp_path)))
    catalog.scan()
    try:
        browser = PublicDocumentBrowser(catalog)

        def shas_for(languages: list[str] | None) -> set[str]:
            res = _browse(browser, language=languages)
            return {item["source_ref"]["content_sha256"] for item in res["items"]}

        # "zh" matches all zh* BCP-47 tags without matching en* or None.
        expected_zh = {
            _sha(lang_docs[tag])
            for tag in ("zh", "zh-CN", "zh-Hans", "zh-HK", "zh-TW", "zh-CN-x-custom")
        }
        zh_res = _browse(browser, language=["zh"])
        assert zh_res["state"] == "available"
        assert zh_res["page"]["total"] == len(expected_zh)
        assert {i["source_ref"]["content_sha256"] for i in zh_res["items"]} == expected_zh
        assert _sha(lang_docs["en"]) not in expected_zh
        assert _sha(no_lang_body) not in {
            i["source_ref"]["content_sha256"] for i in zh_res["items"]
        }

        # Case-insensitive matching ("ZH" matches "zh-CN", "zh-HK", "zh", ...).
        assert shas_for(["ZH"]) == expected_zh

        # Exact region tag "zh-CN" matches ONLY "zh-CN" and "zh-CN-..." (NOT "zh-TW", "zh-HK", "zh").
        expected_zh_cn = {
            _sha(lang_docs["zh-CN"]),
            _sha(lang_docs["zh-CN-x-custom"]),
        }
        assert shas_for(["zh-CN"]) == expected_zh_cn
        assert shas_for(["zh-cn"]) == expected_zh_cn
        assert _sha(lang_docs["zh-TW"]) not in shas_for(["zh-CN"])
        assert _sha(lang_docs["zh"]) not in shas_for(["zh-CN"])

        # "en" matches "en", "en-US", "en-GB" and excludes all zh* and None.
        expected_en = {_sha(lang_docs[tag]) for tag in ("en", "en-US", "en-GB")}
        assert shas_for(["en"]) == expected_en
        assert shas_for(["EN"]) == expected_en

        # Combined filter matches union of requested BCP-47 tags.
        assert shas_for(["zh-TW", "en-GB"]) == {
            _sha(lang_docs["zh-TW"]),
            _sha(lang_docs["en-GB"]),
        }
    finally:
        catalog.close()


def test_matches_language_bcp47_edge_cases():
    from company_wiki.source_catalog.models import CatalogBrowseVersion

    def make_version(language: str | None) -> CatalogBrowseVersion:
        return CatalogBrowseVersion(
            document_id="doc-1",
            source_id="src-1",
            content_sha256="a" * 64,
            byte_size=10,
            mime_type="application/pdf",
            primary=True,
            ordinal=1,
            title="Test",
            document_kind="annual_report",
            published_date="2025-03-15",
            source_status="active",
            fiscal_year=2024,
            period_start="2024-01-01",
            period_end="2024-12-31",
            language=language,
            market="CN",
            canonical_entity_id=ENT,
            display_name="Acme",
            first_seen_at="2025-03-15T00:00:00Z",
            roles=("original",),
            resolvable=True,
        )

    def matches(actual: str | None, requested: list[str] | None) -> bool:
        filters = {
            "market": None,
            "document_kinds": None,
            "fiscal_years": None,
            "language": requested,
            "source_statuses": None,
        }
        return PublicDocumentBrowser._matches(filters, make_version(actual))

    # None or empty language never matches an active language filter,
    # and still matches when no language filter is active.
    assert matches(None, None) is True
    assert matches(None, ["zh"]) is False
    assert matches("", ["zh"]) is False
    assert matches("   ", ["zh"]) is False

    # BCP-47 subtag boundary: "zh" matches "zh" and "zh-*" but NOT "zhx".
    assert matches("zh", ["zh"]) is True
    assert matches("zh-CN", ["zh"]) is True
    assert matches("ZH-Hans", ["zh"]) is True
    assert matches("zh-HK", ["ZH"]) is True
    assert matches("zh-TW", ["zh"]) is True
    assert matches("zhx", ["zh"]) is False
    assert matches("en", ["zh"]) is False

    # Specific region tag "zh-CN" matches "zh-CN" and "zh-CN-..." only.
    assert matches("zh-CN", ["zh-CN"]) is True
    assert matches("zh-cn", ["ZH-CN"]) is True
    assert matches("zh-CN-x-custom", ["zh-CN"]) is True
    assert matches("zh-TW", ["zh-CN"]) is False
    assert matches("zh", ["zh-CN"]) is False

    # English subtag prefixes.
    assert matches("en", ["en"]) is True
    assert matches("en-US", ["en"]) is True
    assert matches("en-GB", ["en"]) is True
    assert matches("en-US", ["en-GB"]) is False
    assert matches("zh-CN", ["en"]) is False


def test_browse_optional_filter_keys_default_to_none_and_unknown_keys_blocked(tmp_path):
    with closing(_build(tmp_path)) as catalog:
        browser = PublicDocumentBrowser(catalog)
        full = _browse(browser)
        minimal = browser.browse({
            "schema_version": BROWSE_REQUEST_SCHEMA,
            "canonical_entity_id": ENT,
        })
        assert minimal["state"] == "available"
        assert minimal["page"]["total"] == full["page"]["total"]
        assert [i["document_version_id"] for i in minimal["items"]] == [
            i["document_version_id"] for i in full["items"]
        ]

        # Subset of optional filters works cleanly.
        filtered = browser.browse({
            "schema_version": BROWSE_REQUEST_SCHEMA,
            "canonical_entity_id": ENT,
            "document_kinds": ["annual_report"],
            "limit": 2,
        })
        assert filtered["state"] == "available"
        assert len(filtered["items"]) <= 2
        assert all(i["document_kind"] == "annual_report" for i in filtered["items"])

        # Missing required keys or passing unknown keys still raises request_fields_not_exact.
        with pytest.raises(PublicBrowseError, match="request_fields_not_exact"):
            browser.browse({"schema_version": BROWSE_REQUEST_SCHEMA})
        with pytest.raises(PublicBrowseError, match="request_fields_not_exact"):
            browser.browse({"canonical_entity_id": ENT})
        with pytest.raises(PublicBrowseError, match="request_fields_not_exact"):
            browser.browse({
                "schema_version": BROWSE_REQUEST_SCHEMA,
                "canonical_entity_id": ENT,
                "unexpected_key": True,
            })


def test_browse_entity_records_uses_single_join_query_and_reopen_uses_o1_cache(
    tmp_path, monkeypatch,
):
    with closing(_build(tmp_path)) as catalog:
        # 1) Single-JOIN SQL verification: browse_entity_records must NOT execute
        # an N+1 loop over documents.
        queries: list[str] = []
        orig_fetchall = catalog.reader.fetchall

        def spy_fetchall(sql, params=()):
            queries.append(sql)
            return orig_fetchall(sql, params)

        monkeypatch.setattr(catalog.reader, "fetchall", spy_fetchall)
        records = catalog.browse_entity_records(ENT)
        assert len(records) >= 5
        # Only 1 entity-document-version JOIN query (instead of 1 + N per-document queries).
        assert len(queries) == 1

        # 2) O(1) reopen lookup: prime cache once, then subsequent reopens must
        # NOT rescan iter_original_version_identities.
        browser = PublicDocumentBrowser(catalog)
        items = _browse(browser)["items"]
        assert len(items) >= 2
        first_reopen = browser.reopen_document_version({
            "schema_version": REOPEN_REQUEST_SCHEMA,
            "document_version_id": items[0]["document_version_id"],
        })
        assert first_reopen["state"] == "available"
        assert first_reopen["document"]["source_ref"] == items[0]["source_ref"]

        def fail_full_scan():
            raise AssertionError("reopen must use cached O(1) identity index")

        monkeypatch.setattr(catalog, "iter_original_version_identities", fail_full_scan)
        second_reopen = browser.reopen_document_version({
            "schema_version": REOPEN_REQUEST_SCHEMA,
            "document_version_id": items[1]["document_version_id"],
        })
        assert second_reopen["state"] == "available"
        assert second_reopen["document"]["source_ref"] == items[1]["source_ref"]
        monkeypatch.undo()

        # 3) Cache invalidation after a new scan: newly scanned doc reopens cleanly.
        new_body = b"%PDF-1.4 acme newly scanned filing 2026"
        _write_doc(
            tmp_path / "companies" / "Acme" / "raw" / "financial_reports" / "annual",
            "2026_new.pdf",
            new_body,
            _sidecar(
                kind="annual_report",
                fiscal_year=2026,
                provider_id="acme-ar26-new",
                filing_date="2026-04-15",
            ),
        )
        catalog.scan()
        refreshed_items = _browse(browser)["items"]
        new_item = next(
            i for i in refreshed_items
            if i["source_ref"]["content_sha256"] == _sha(new_body)
        )
        reopened_new = browser.reopen_document_version({
            "schema_version": REOPEN_REQUEST_SCHEMA,
            "document_version_id": new_item["document_version_id"],
        })
        assert reopened_new["state"] == "available"
        assert reopened_new["document"]["source_ref"] == new_item["source_ref"]
