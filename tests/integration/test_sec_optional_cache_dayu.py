"""G03: Dayu cache hints must not veto independent SEC evidence."""

from __future__ import annotations

from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
import hashlib
import json
import logging

import pytest

from company_wiki.source_catalog.models import RootSpec, RouteSpec
from company_wiki.source_catalog.source_reader import SourceVersionReader
from integration.test_legacy_local_reconcile import DATA, business, prepare
from integration.test_legacy_local_reconcile import lake as lake


def _group(lake, *, explicit_adapter):
    portfolio = lake.config.project_root / "portfolio"
    group = portfolio / "ACME/filings/fil_0000012345-26-000007"
    group.mkdir(parents=True)
    primary = group / "original.htm"
    primary.write_bytes(DATA)
    digest = hashlib.sha256(DATA).hexdigest()
    cache = group / "meta.json"
    cache.write_text(
        json.dumps({
            "company_id": "12345",
            "ticker": "ACME",
            "accession_number": "0000012345-26-000007",
            "primary_document": primary.name,
            "form_type": "10-Q",
            "report_date": "2025-12-31",
            "filing_date": "2026-01-28",
            "ingest_complete": True,
            "is_deleted": False,
            "files": [{"name": primary.name, "sha256": digest, "size": len(DATA)}],
        }),
        encoding="utf-8",
    )
    lake.config = replace(
        lake.config,
        roots=(*lake.config.roots, RootSpec(
            "portfolio", portfolio, "dayu_portfolio",
            adapter_id="dayu_filing_v1" if explicit_adapter else None,
        )),
        reusable_root_kinds=("company_raw", "dayu_portfolio"),
    )
    return primary, cache


@pytest.mark.parametrize("explicit_adapter", [False, True], ids=["legacy", "configured"])
def test_known_dayu_original_survives_broken_cache_during_latest_discovery(
    lake, caplog, explicit_adapter,
):
    original, cache = _group(lake, explicit_adapter=explicit_adapter)
    original.with_name("attached.htm").write_bytes(b"<html><body>Exhibit.</body></html>")
    first = prepare(lake)
    assert first["status"] == "ready", first
    cache.write_bytes(b"{broken SEC cache contents")
    request = business(mode="latest_as_of")
    assert asdict(SourceVersionReader(lake).query_local(request).matches[0]) == first["source_ref"]
    with caplog.at_level(logging.WARNING):
        result = prepare(lake, mode="latest_as_of")
    assert result["status"] == "ready", result
    assert result["source_ref"] == first["source_ref"]
    assert result["download_events"] == 0 and not result["blocks_download"]
    assert "local_metadata_unreadable" in caplog.text
    assert "broken SEC cache contents" not in caplog.text
    assert original.read_bytes() == DATA and cache.read_bytes() == b"{broken SEC cache contents"


@pytest.mark.parametrize("explicit_adapter", [False, True], ids=["legacy", "configured"])
@pytest.mark.parametrize("damaged_cache", [
    b"{broken SEC cache",
    b'{"primary_document":5,"ingest_complete":"maybe"}',
    b'{"primary_document":"company-20251231.xsd","ingest_complete":true}',
], ids=["invalid-json", "invalid-fields", "stale-companion"])
def test_unique_cold_dayu_original_with_broken_cache_is_proved_from_bytes(
    lake, explicit_adapter, damaged_cache,
):
    original, cache = _group(lake, explicit_adapter=explicit_adapter)
    original.with_name("company-20251231.xbrl.xml").write_bytes(b"<xbrl />")
    original.with_name("company-20251231.xsd").write_bytes(b"<schema />")
    cache.write_bytes(damaged_cache)
    today = datetime.now(UTC).date()
    past = (today - timedelta(days=1)).isoformat()
    first = prepare(lake, as_of_date=past)
    assert first["status"] != "ready" and first["blocks_download"], first
    assert first["download_events"] == 0
    assert SourceVersionReader(lake).query_local(business(as_of_date=past)).status == "not_found"
    discovered = prepare(lake, as_of_date=today.isoformat())
    assert discovered["status"] == "ready" and not discovered["blocks_download"], discovered
    assert discovered["source_ref"]["content_sha256"] == hashlib.sha256(DATA).hexdigest()
    assert discovered["download_events"] == 0 and original.read_bytes() == DATA


def test_ambiguous_cold_dayu_group_never_guesses_primary_or_allows_redownload(lake):
    original, cache = _group(lake, explicit_adapter=True)
    second = original.with_name("another.htm")
    same_scope = DATA.replace(b"actual original", b"possible alternative")
    second.write_bytes(same_scope)
    cache.write_bytes(b"{broken SEC cache")
    result = prepare(lake)
    assert result["status"] == "blocked" and result["blocks_download"], result
    assert result["reason"] == "dayu_local_original_ambiguous"
    assert result["download_events"] == 0 and result["source_ref"] is None
    assert original.read_bytes() == DATA and second.read_bytes() == same_scope


def test_exact_filing_proof_survives_a_different_unresolved_group(lake):
    original, _ = _group(lake, explicit_adapter=True)
    other = original.parent.with_name("fil_0000012345-26-000008")
    other.mkdir()
    (other / "meta.json").write_bytes(b"{broken SEC cache")
    for index in (1, 2):
        (other / f"unknown{index}.htm").write_bytes(b"<html><body>Separate filing</body></html>")
    exact = prepare(lake)
    assert exact["status"] == "ready", exact
    assert exact["source_ref"]["content_sha256"] == hashlib.sha256(DATA).hexdigest()
    assert exact["download_events"] == 0
    assert {"reason": "dayu_local_original_ambiguous"} in exact["diagnostics"]
    assert original.read_bytes() == DATA
    latest = prepare(lake, mode="latest_as_of")
    assert latest["status"] == "blocked" and latest["blocks_download"], latest
    assert latest["reason"] == "dayu_local_original_ambiguous"


def test_stale_primary_hint_cannot_displace_registered_original(lake, caplog):
    original, cache = _group(lake, explicit_adapter=True)
    attachment = original.with_name("attached.htm")
    attachment.write_bytes(b"<html><body>Exhibit, not a filing.</body></html>")
    first = prepare(lake)
    assert first["status"] == "ready", first
    declaration = json.loads(cache.read_bytes())
    declaration["primary_document"] = attachment.name
    cache.write_text(json.dumps(declaration), encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        latest = prepare(lake, mode="latest_as_of")
    assert latest["status"] == "ready", latest
    assert latest["source_ref"] == first["source_ref"]
    assert latest["download_events"] == 0 and original.read_bytes() == DATA
    assert "provider_cache_primary_hint_conflict" in caplog.text


def test_dayu_configured_dispatch_does_not_adjudicate_another_route(lake):
    original, _ = _group(lake, explicit_adapter=True)
    root = lake.config.roots[-1]
    other = original.parent.with_name("other_route")
    other.mkdir()
    (other / "meta.json").write_bytes(b"{broken unrelated cache")
    for index in (1, 2):
        (other / f"unknown{index}.htm").write_bytes(b"<html><body>Different route</body></html>")
    prefix = other.relative_to(root.path).as_posix()
    routed = replace(root, routes=(
        RouteSpec(include=(f"{prefix}/**",), adapter_id="sidecar_filing_v1"),
    ))
    lake.config = replace(lake.config, roots=(*lake.config.roots[:-1], routed))
    result = prepare(lake, mode="latest_as_of")
    assert result["status"] == "ready", result
    assert result["source_ref"]["content_sha256"] == hashlib.sha256(DATA).hexdigest()
    assert result["download_events"] == 0 and original.read_bytes() == DATA
