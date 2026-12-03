"""CWP source-owner tests for cold-read transcript views of one exact carrier."""

from dataclasses import replace
import hashlib
import json
from pathlib import Path

import pytest

from company_wiki.source_catalog import CatalogConfig, CanonicalSourceWriter, RootSpec, SourceCatalog, SourceRequest
from company_wiki.source_catalog.read_budget import ReadBudget
from company_wiki.source_catalog.source_reader import SourceVersionReader
from company_wiki.source_contract import SourceReadError
from company_wiki.source_catalog.transcript_projection import (
    TranscriptProjectionError,
    open_transcript_views,
    project_transcript_views,
)


def _prepare_carrier(tmp_path):
    companies = tmp_path / "companies"
    companies.mkdir()
    config = CatalogConfig(
        project_root=tmp_path, catalog_dir=tmp_path / "catalog",
        roots=(RootSpec("company_raw", companies, "company_raw", priority=10,
                        adapter_id="company_raw_v1"),),
    )
    catalog = SourceCatalog(config)
    catalog.scan()
    writer = CanonicalSourceWriter(catalog)
    base = {"symbol": "MSFT", "year": 2026, "quarter": 3}
    rows = [
        {**base, "symbol": "OTHER", "date": "2026-07-18", "content": "Unrelated scope 中文"},
        {**base, "date": "2026-07-20 16:00:00", "content": 'CEO: 亚洲 rollout\nAnalyst: Is growth planned?'},
        {**base, "date": "2026-07-22T10:00:00Z", "content": "CEO: Revised evidence\nAnalyst: Separate edition."},
        {**base, "date": "2026-08-01", "content": "CEO: Future report."},
    ]
    rows.append(dict(rows[1]))  # Duplicate metadata retains one logical view.
    original = json.dumps(rows, ensure_ascii=False, indent=2).encode("utf-8")
    writer.staging_root.mkdir(parents=True, exist_ok=True)
    staged = writer.staging_root / "provider-capture.json"
    staged.write_bytes(original)
    parent = writer.import_shared_original_staged(
        request_id="fixture-capture", document_kind="investor_call_transcript",
        title="Original transcript carrier", source_url=None, publisher="Fixture",
        staged_path=staged, content_sha256=hashlib.sha256(original).hexdigest(),
        byte_size=len(original), mime_type="application/json", retrieved_at="2026-07-29T12:00:00Z",
        capture_receipt={}, provenance_extensions={}, market="US", language="en",
    )
    request = SourceRequest(
        entity="Microsoft", market="US", security_id="MSFT", document_kind="investor_call_transcript",
        fiscal_year=2026, fiscal_period="Q3", as_of_date="2026-07-29",
    )
    return catalog, config, parent, request, original


def test_reopens_distinct_scoped_views_from_one_exact_original(tmp_path, monkeypatch):
    catalog, config, parent, request, original = _prepare_carrier(tmp_path)
    opened = []
    native_open = SourceVersionReader.open_version

    def tracked(reader, ref, **kwargs):
        opened.append(ref)
        return native_open(reader, ref, **kwargs)

    monkeypatch.setattr(SourceVersionReader, "open_version", tracked)
    try:
        views = project_transcript_views(catalog, parent.source_ref, request=request)
        assert opened == [parent.source_ref]
        assert [view.record.pointer for view in views] == ["/1/content", "/2/content"]
        assert len({view.projection_id for view in views}) == 2
        assert all(view.source_ref == parent.source_ref for view in views)
        repeated = project_transcript_views(catalog, parent.source_ref,
                                            request=replace(request, as_of_date="2026-07-31"))
        assert repeated == views
    finally:
        catalog.close()

    cold = SourceCatalog(config)
    try:
        opened.clear()
        budget = ReadBudget(max_bytes=len(original))
        result = open_transcript_views(cold, [view.projection_id for view in views], budget=budget)
        assert budget.bytes_read == len(original)
        assert opened == [parent.source_ref]
        assert [entry.view for entry in result] == list(views)
        assert [entry.material.text_utf8.splitlines()[0] for entry in result] == [
            "CEO: 亚洲 rollout", "CEO: Revised evidence",
        ]
        assert result[0].material.original_sha256 == parent.source_ref.content_sha256
        first = result[0].material.lines[0]
        second = result[1].material.lines[0]
        assert first.source_byte_end < second.source_byte_start
        assert original[first.source_byte_start:first.source_byte_end].decode() == "CEO: 亚洲 rollout"
        assert original[second.source_byte_start:second.source_byte_end].decode() == "CEO: Revised evidence"
        assert all(entry.view.extractor_version == entry.material.extractor_version for entry in result)
        assert all(entry.view.publication_date is None for entry in result)
        assert all(entry.view.as_of_cutoff_verified is False for entry in result)

    finally:
        cold.close()

    assert Path(parent.canonical_path).read_bytes() == original
    stored_originals = [item for item in (tmp_path / "companies").rglob("*.json")
                        if not item.name.endswith(".source.json")]
    assert stored_originals == [Path(parent.canonical_path)]
    descriptors = list((config.catalog_dir / "transcript-views").glob("*.json"))
    assert len(descriptors) == 2
    assert all(b"Revised evidence" not in item.read_bytes() for item in descriptors)


def test_unknown_period_and_pre_call_views_do_not_get_promoted(tmp_path):
    catalog, _, parent, request, _ = _prepare_carrier(tmp_path)
    try:
        assert project_transcript_views(catalog, parent.source_ref,
            request=replace(request, fiscal_period="Q4")) == ()
        assert project_transcript_views(catalog, parent.source_ref,
            request=replace(request, as_of_date="2026-07-19")) == ()
    finally:
        catalog.close()


def test_tampered_projection_remains_unavailable_without_replacing_the_original(tmp_path):
    catalog, config, parent, request, original = _prepare_carrier(tmp_path)
    try:
        view = project_transcript_views(catalog, parent.source_ref, request=request)[0]
        digest = view.projection_id.rsplit(":", 1)[-1]
        projection = config.catalog_dir / "transcript-views" / f"{digest}.json"
        bad = json.loads(projection.read_bytes())
        bad["record"]["pointer"] = "/0/content"
        projection.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(TranscriptProjectionError, match="projection"):
            open_transcript_views(catalog, [view.projection_id])
        assert Path(parent.canonical_path).read_bytes() == original
    finally:
        catalog.close()


def test_cold_read_still_enforces_actual_original_byte_budget(tmp_path):
    catalog, _, parent, request, original = _prepare_carrier(tmp_path)
    try:
        views = project_transcript_views(catalog, parent.source_ref, request=request)
        budget = ReadBudget(max_bytes=len(original) - 1)
        with pytest.raises(SourceReadError, match="budget_exceeded"):
            open_transcript_views(catalog, [view.projection_id for view in views], budget=budget)
    finally:
        catalog.close()


def test_projection_cannot_read_substituted_original(tmp_path):
    catalog, _, parent, request, original = _prepare_carrier(tmp_path)
    try:
        views = project_transcript_views(catalog, parent.source_ref, request=request)
        Path(parent.canonical_path).write_bytes(original.replace(b"rollout", b"rollups"))
        with pytest.raises(SourceReadError):
            open_transcript_views(catalog, [view.projection_id for view in views])
    finally:
        catalog.close()
