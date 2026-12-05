"""Regression tests for CWP-G07: tolerant readers, open BCP-47/source_class/market, no 256-row cap."""
from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest

from company_wiki.source_catalog.incremental_discovery import IncrementalDiscoveryRequest
from company_wiki.source_catalog.narrative_contracts import (
    NarrativeContractError,
    PhysicalPathLeakError,
    SourceMetadataValue,
    assert_no_physical_paths,
)
from company_wiki.source_catalog.public_legacy_source_recovery import (
    REQUEST_SCHEMA,
    _exact_candidate,
    legacy_source_key,
    validate_request,
)
from company_wiki.source_contract import source_id_for_sha256


def test_cwp_g07_narrative_metadata_accepts_open_language_source_class_and_extensions():
    meta = SourceMetadataValue.from_dict(
        {
            "source_class": "presentation",
            "title": "FY2025 Investor Day",
            "document_kind": "investor_presentation",
            "language": "ja",
            "declared_language": "ja-JP",
            "producer_extension": {"version": 2},
        }
    )
    assert meta.language == "ja"
    assert meta.source_class == "presentation"
    assert meta.declared_language == "ja-JP"
    with pytest.raises(PhysicalPathLeakError):
        assert_no_physical_paths({"producer_extension": {"file_path": "/tmp/secret.pdf"}})
    with pytest.raises(NarrativeContractError):
        SourceMetadataValue.from_dict(
            {"source_class": "filing", "title": None, "document_kind": "annual_report", "language": "bad_lang!"}
        )


def test_cwp_g07_incremental_discovery_accepts_open_market_and_extensions():
    req = IncrementalDiscoveryRequest.from_dict(
        {
            "schema_version": "cwp-incremental-discovery-request/1",
            "request_id": "req-jp-01",
            "identity": {
                "entity": "Toyota Motor",
                "security_id": "7203",
                "identity_scope": None,
                "issuer_link_id": None,
                "extra_identity_hint": "ok",
            },
            "source_market": "JP",
            "document_kinds": ["annual_report"],
            "since_date": "2025-01-01",
            "as_of_date": "2025-12-31",
            "cursor": None,
            "limits": {"max_candidates": 20, "custom_extension": True},
            "future_flag": "ignored",
        }
    )
    assert req.source_market == "JP"
    assert req.identity.entity == "Toyota Motor"


def test_cwp_g07_legacy_recovery_accepts_non_cn_market_extensions_and_400_rows(tmp_path):
    sha = hashlib.sha256(b"japanese-original").hexdigest()
    sid = source_id_for_sha256(sha)
    target_path = str(tmp_path / "companies" / "Toyota" / "2025_annual.pdf")
    req = {
        "schema_version": REQUEST_SCHEMA,
        "legacy_source_id": legacy_source_key(target_path),
        "expected_source_sha256": sha,
        "expected_retirement_observation_sha256": "b" * 64,
        "expected_retirement_audit_ids": ["retire-" + "a" * 32],
        "source_request": {
            "request_id": "req-rec-1",
            "entity": "Toyota Motor",
            "market": "JP",
            "security_id": "7203.T",
            "document_kind": "annual_report",
            "fiscal_year": 2025,
            "fiscal_period": "FY",
            "as_of_date": "2026-01-01",
            "mode": "exact",
            "allow_download": False,
            "extra_scope_key": "ignored",
        },
        "extra_request_key": "ignored",
    }
    scope = validate_request(req)
    assert scope.market == "JP"
    assert scope.security_id == "7203.T"

    rows = [
        {
            "document_id": "doc-target" if i == 399 else f"doc-other-{i}",
            "source_id": sid,
            "root_id": "r1",
            "relative_path": f"Toyota/copy_{i}.pdf",
            "absolute_path": target_path if i == 399 else str(tmp_path / f"other_{i}.pdf"),
            "content_sha256": sha,
            "byte_size": 17,
            "mime_type": "application/pdf",
        }
        for i in range(400)
    ]
    fake_catalog = SimpleNamespace(
        reader=SimpleNamespace(fetchall=lambda *_args, **_kw: rows),
        config=SimpleNamespace(roots=()),
    )
    found = _exact_candidate(fake_catalog, req)
    assert found.document_id == "doc-target"
    assert found.content_sha256 == sha
