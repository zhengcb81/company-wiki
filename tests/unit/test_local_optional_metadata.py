"""Actual local prepare and ensure boundaries for optional discovery metadata."""

from dataclasses import replace
from pathlib import Path

import pytest

from company_wiki.source_catalog import local_reconcile
from company_wiki.source_catalog.acquisition import AcquisitionCoordinator, AdapterRegistry
from company_wiki.source_catalog.acquisition_journal import AcquisitionJournal
from company_wiki.source_catalog.acquisition_service import SourceAcquisitionService
from company_wiki.source_catalog.acquisition_sidecar import ACQUISITION_SIDECAR_SUFFIX
from company_wiki.source_catalog.canonical_writer import CanonicalSourceWriter
from company_wiki.source_catalog.local_read_budget import LocalPrepareLimits
from company_wiki.source_catalog.source_operation import project_operation_result
from company_wiki.source_catalog.source_reader import SourceVersionReader
from unit.test_local_source_boundaries import NAME, TITLE, cn_lake, cn_request, original_with_text


class _NoProvider:
    name = "no-provider-fixture"
    version = "1.0"

    def discover(self, request):
        raise AssertionError("bounded local verification must not discover a remote original")

    def fetch(self, candidate, staging_dir):
        raise AssertionError("bounded local verification must not download")


def _original(folder):
    original = original_with_text(NAME + "\n" + TITLE + "\n\u8bc1\u5238\u4ee3\u7801\uff1a600999")
    path = folder / "available.pdf"
    path.write_bytes(original.data)
    return path, original


def _ensure_projection(catalog, request):
    provider = _NoProvider()
    service = SourceAcquisitionService(
        coordinator=AcquisitionCoordinator(
            catalog=catalog, adapters=AdapterRegistry(provider, provider, provider),
            staging_root=catalog.config.catalog_dir / "staging",
        ),
        writer=CanonicalSourceWriter(catalog),
        journal=AcquisitionJournal(catalog.config.catalog_dir),
    )
    result = service.ensure(request)
    return project_operation_result(
        {"source_ensure": result.to_dict()}, operation="ensure",
        reader=SourceVersionReader(catalog),
    )


def test_bad_optional_sidecar_leaves_a_body_verified_original_reusable(tmp_path):
    catalog, root = cn_lake(tmp_path)
    try:
        folder = root / NAME
        folder.mkdir()
        raw, original = _original(folder)
        sidecar = raw.with_name(raw.name + ACQUISITION_SIDECAR_SUFFIX)
        sidecar.write_bytes(b"{incomplete optional metadata")
        request = replace(cn_request(), mode="exact")
        prepared = local_reconcile.prepare_local_source(catalog, request)
        assert prepared["status"] == "ready", prepared
        assert any(item["reason"] == "local_metadata_unreadable" for item in prepared["diagnostics"])
        served = _ensure_projection(catalog, replace(request, allow_download=True))
        assert served["status"] == "completed" and served["download_events"] == 0
        assert served["source_ref"]["content_sha256"] == original.ref.content_sha256
        assert raw.read_bytes() == original.data and sidecar.read_bytes() == b"{incomplete optional metadata"
    finally:
        catalog.close()


@pytest.mark.parametrize("kind", ("directory_entries", "directory_groups"))
def test_default_metadata_scan_retains_good_original_and_explicit_limits_stop_incomplete(tmp_path, kind):
    catalog, root = cn_lake(tmp_path)
    try:
        folder = root / NAME
        folder.mkdir()
        raw, original = _original(folder)
        if kind == "directory_entries":
            for i in range(4100):
                (folder / f"ignored-{i:04}.nomedia").touch()
            limits = LocalPrepareLimits(max_discovery_entries=8)
            reason = "local_discovery_entry_limit"
        else:
            raw_subdir = folder / "raw"
            raw_subdir.mkdir()
            for i in range(270):
                (raw_subdir / f"empty-{i:04}").mkdir()
            limits = LocalPrepareLimits(max_discovery_groups=4)
            reason = "local_source_group_limit"
        request = replace(cn_request(), mode="exact")
        incomplete = local_reconcile.prepare_local_source(catalog, request, limits=limits)
        assert (incomplete["status"], incomplete["reason"], incomplete["blocks_download"]) == (
            "unavailable", reason, True,
        )
        assert incomplete["download_events"] == 0 and incomplete["source_ref"] is None
        assert catalog.reader.fetchone("SELECT COUNT(*) FROM documents")[0] == 0
        complete = local_reconcile.prepare_local_source(catalog, request)
        assert complete["status"] == "ready", complete
        assert complete["source_ref"]["content_sha256"] == original.ref.content_sha256
        assert complete["download_events"] == 0 and raw.read_bytes() == original.data
    finally:
        catalog.close()


def test_ensure_projects_placeholder_observation_without_fetching_another_original(tmp_path, monkeypatch):
    catalog, root = cn_lake(tmp_path)
    try:
        folder = root / NAME
        folder.mkdir()
        offline = folder / "offline.pdf"
        offline.write_bytes(b"fixture marks an offline original")
        inode = offline.lstat().st_ino
        monkeypatch.setattr(local_reconcile, "is_hydration_required", lambda info: info.st_ino == inode)
        original_open = Path.open

        def require_no_hydration(path, *args, **kwargs):
            assert path != offline
            return original_open(path, *args, **kwargs)

        monkeypatch.setattr(Path, "open", require_no_hydration)
        request = replace(cn_request(), mode="exact", allow_download=False)
        result = _ensure_projection(catalog, request)
        assert result["status"] == "unavailable" and result["download_events"] == 0
        local = result["local_preparation"]
        assert local["reason"] == "placeholder_not_hydrated" and local["blocks_download"]
        assert local["local_read_budget"]["limits"]["max_candidates"] is None
        assert local["local_read_budget"]["triggered_bound"] is None
        assert str(root) not in str(result)
    finally:
        catalog.close()


def test_ensure_keeps_complete_local_absence_distinct_from_incomplete_discovery(tmp_path):
    catalog, _ = cn_lake(tmp_path)
    try:
        request = replace(cn_request(), mode="exact", allow_download=False)
        result = _ensure_projection(catalog, request)
        assert result["status"] == "not_found" and result["download_events"] == 0
        assert result["source_ref"] is None and "local_preparation" not in result
    finally:
        catalog.close()
