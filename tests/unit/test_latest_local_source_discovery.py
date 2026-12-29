from dataclasses import replace
from pathlib import Path

import pytest
from unit.test_local_source_boundaries import cn_lake, cn_request, original_with_text, NAME
from company_wiki.source_catalog.local_reconcile import prepare_local_source
from company_wiki.source_catalog.source_reader import SourceRef, SourceVersionReader


def test_latest_discovery_does_not_stop_at_first_valid_old_period(tmp_path):
    cat, root = cn_lake(tmp_path)
    try:
        folder = root / NAME
        folder.mkdir()
        expected = None
        for year in (2024, 2026):
            original = original_with_text(NAME + "\n" + str(year) + "\u5e74\u534a\u5e74\u5ea6\u62a5\u544a\n\u8bc1\u5238\u4ee3\u7801\uff1a600999")
            (folder / f"{year}.pdf").write_bytes(original.data)
            if year == 2026:
                expected = original.ref.content_sha256
        request = replace(cn_request(), fiscal_year=None, fiscal_period=None, mode="latest_as_of")
        result = prepare_local_source(cat, request)
        assert result["status"] == "ready", result
        ref = SourceRef(**result["source_ref"])
        assert ref.content_sha256 == expected, SourceVersionReader(cat).describe_version(ref)
    finally:
        cat.close()



def test_latest_prepare_existing_old_catalog_still_discovers_new_original(tmp_path):
    cat, root = cn_lake(tmp_path)
    try:
        folder = root / NAME
        folder.mkdir()
        old = original_with_text(NAME + "\n2024\u5e74\u534a\u5e74\u5ea6\u62a5\u544a\n\u8bc1\u5238\u4ee3\u7801\uff1a600999")
        (folder / "2024.pdf").write_bytes(old.data)
        prepared = prepare_local_source(cat, replace(cn_request(), fiscal_year=2024))
        assert prepared["status"] == "ready", prepared
        new = original_with_text(NAME + "\n2026\u5e74\u534a\u5e74\u5ea6\u62a5\u544a\n\u8bc1\u5238\u4ee3\u7801\uff1a600999")
        (folder / "2026.pdf").write_bytes(new.data)
        result = prepare_local_source(cat, replace(cn_request(), fiscal_year=None, fiscal_period=None, mode="latest_as_of"))
        assert result["status"] == "ready", result
        assert result["source_ref"]["content_sha256"] == new.ref.content_sha256
    finally:
        cat.close()


def test_latest_does_not_pick_registered_revision_before_unregistered_same_period(tmp_path):
    cat, root = cn_lake(tmp_path)
    try:
        folder = root / NAME
        folder.mkdir()
        body = NAME + "\n2026\u5e74\u534a\u5e74\u5ea6\u62a5\u544a\n\u8bc1\u5238\u4ee3\u7801\uff1a600999"
        old = original_with_text(body)
        (folder / "a.pdf").write_bytes(old.data)
        assert prepare_local_source(cat, cn_request())["status"] == "ready"
        revised = original_with_text(body + "\nRevised data")
        (folder / "b.pdf").write_bytes(revised.data)
        result = prepare_local_source(cat, replace(cn_request(), mode="latest_as_of"))
        # Both publication times are unknown; same-day verified opens cannot
        # resolve original chronology. Do not treat a lexical name as a version.
        assert result["status"] == "ambiguous", result
        assert result["blocks_download"] is True and result["source_ref"] is None
    finally:
        cat.close()



def test_latest_bounded_retries_advance_beyond_twenty_old_originals(tmp_path):
    from company_wiki.source_catalog.local_inventory import LocalPrepareLimits
    cat, root = cn_lake(tmp_path)
    try:
        folder = root / NAME
        folder.mkdir()
        expected = None
        for year in [*range(2001, 2021), 2026]:
            original = original_with_text(NAME + "\n" + str(year) + "\u5e74\u534a\u5e74\u5ea6\u62a5\u544a\n\u8bc1\u5238\u4ee3\u7801\uff1a600999")
            (folder / f"{year}.pdf").write_bytes(original.data)
            if year == 2026:
                expected = original.ref.content_sha256
        request = replace(cn_request(), fiscal_year=None, fiscal_period=None, mode="latest_as_of")
        counts = []
        for _attempt in range(24):
            result = prepare_local_source(cat, request, limits=LocalPrepareLimits(max_candidates=4))
            counts.append(cat.reader.fetchone("SELECT COUNT(*) FROM documents")[0])
            if result["status"] == "ready":
                assert result["source_ref"]["content_sha256"] == expected
                break
            assert result["status"] in {"unavailable", "blocked"} and result["blocks_download"], result
            assert result["download_events"] == 0
        assert result["status"] == "ready", (result, counts)
        assert counts[-1] == 21 and max(counts) > min(counts)
    finally:
        cat.close()


def test_latest_existing_proved_source_is_not_vetoed_by_stray_unknown_original(tmp_path):
    cat, root = cn_lake(tmp_path)
    try:
        folder = root / NAME
        folder.mkdir()
        original = original_with_text(NAME + "\n2024\u5e74\u534a\u5e74\u5ea6\u62a5\u544a\n\u8bc1\u5238\u4ee3\u7801\uff1a600999")
        (folder / "2024.pdf").write_bytes(original.data)
        assert prepare_local_source(cat, replace(cn_request(), fiscal_year=2024))["status"] == "ready"
        unknown = original_with_text(NAME + "\nUnresolved content")
        (folder / "unknown.pdf").write_bytes(unknown.data)
        result = prepare_local_source(cat, replace(cn_request(), fiscal_year=None, fiscal_period=None, mode="latest_as_of"))
        assert result["status"] == "ready", result
        assert result["blocks_download"] is False
        assert result["source_ref"]["content_sha256"] == original.ref.content_sha256
        assert any(
            d.get("reason") == "local_candidate_scope_unresolved"
            and d.get("failure_reason") == "local_metadata_incomplete"
            and d.get("source_ref", {}).get("content_sha256") == unknown.ref.content_sha256
            for d in result["diagnostics"]
        ), result
    finally:
        cat.close()



@pytest.mark.parametrize(("local_matches", "mode"), [(1, "exact"), (0, "exact"), (1, "latest_as_of"), (2, "exact")])
def test_placeholder_does_not_hold_an_independently_proved_exact_original(tmp_path, monkeypatch, local_matches, mode):
    from company_wiki.source_catalog import local_reconcile

    cat, root = cn_lake(tmp_path)
    try:
        folder = root / NAME
        folder.mkdir()
        offline = folder / "offline.pdf"
        offline.write_bytes(b"fixture for externally stored bytes")
        inode = offline.lstat().st_ino
        for index in range(local_matches):
            original = original_with_text(NAME + "\n2026年半年度报告\n证券代码：600999" + f"\nDisclosure variant {index}")
            (folder / f"available-{index}.pdf").write_bytes(original.data)
        monkeypatch.setattr(local_reconcile, "is_hydration_required", lambda info: info.st_ino == inode)
        open_path = Path.open

        def no_hydration(path, *args, **kwargs):
            assert path != offline, "delivery must not hydrate an unavailable original"
            return open_path(path, *args, **kwargs)

        monkeypatch.setattr(Path, "open", no_hydration)
        result = prepare_local_source(cat, replace(cn_request(), mode=mode))
        assert result["download_events"] == 0
        if local_matches == 2:
            assert result["status"] == "ambiguous" and result["blocks_download"], result
            assert result["reason"] == "multiple_local_matches"
        elif local_matches == 1 and mode == "exact":
            assert result["status"] == "ready", result
            assert result["source_ref"]["content_sha256"] == original.ref.content_sha256
            assert any(row["reason"] == "placeholder_not_hydrated" for row in result["diagnostics"])
        else:
            assert result["status"] == "unavailable" and result["blocks_download"]
            assert result["reason"] == "placeholder_not_hydrated"
    finally:
        cat.close()
