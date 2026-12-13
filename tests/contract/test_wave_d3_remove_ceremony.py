"""Contract tests for Wave D3: remove reading/parsing/export ceremony & tighten-only caps.

Covers all 4 Wave D3 items plus core safety rails:
1. NarrativeTransportReader default read trusts published SHA-256-verified bundle
   + current catalog manifest without re-opening/re-parsing raw PDF/HTML, while
   supporting explicit opt-in ``verify_replay=True`` and keeping artifact tamper /
   identity / as-of gates 100% strict.
2. Document understanding ``resolve_limits`` across decision_dependencies,
   layout_hints, and structure honors explicit larger finite integer limits (e.g.
   for 500+ page annual reports) while strictly validating positive/non-negative
   finite integers.
3. Source contract ``SourceExportBundleV2`` and ``compatibility`` allow clean
   additive wire fields (required-subset validation) while keeping required
   fields, SHA-256 digests, and pathless wire guarantees strict.
4. ``filing_scope_qualification.source_issuer_identity`` allows verified
   delisted/inactive issuers (CN/HK/US) to read historical filings with
   ``inactive_issuer`` diagnostics while keeping CIK/ticker conflict checks
   100% fail-closed.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from company_wiki.automation.narrative_transport import NarrativeTransportReader
from company_wiki.automation.narrative_transport_contracts import (
    NarrativeReadRequest,
    NarrativeTransportError,
)
from company_wiki.document_understanding.decision_dependencies import (
    contract as dd_contract,
)
from company_wiki.document_understanding.layout_hints import (
    contract as lh_contract,
)
from company_wiki.document_understanding.structure import (
    contract as st_contract,
)
from company_wiki.source_catalog import (
    CatalogConfig,
    RootSpec,
    SourceCatalog,
    SourceReadError,
    SourceVersionReader,
)
from company_wiki.source_catalog.filing_scope_qualification import (
    SourceScopeQualification,
    source_issuer_identity,
)
from company_wiki.source_catalog.resolver import SourceRequest
from company_wiki.source_catalog.security_identity import (
    SecurityMasterStore,
    SecurityRecord,
)
from company_wiki.source_contract import (
    SourceContractCompatibilityError,
    SourceExportBundleV2,
    SourceExportError,
    load_compatibility_policy,
    validate_compatibility_policy,
)
from support.narrative_transport_fixture import published_fixture


def _sha256_json(value: object) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _rehash_v2_wire(wire: dict) -> None:
    payload = {
        key: value for key, value in wire.items() if key not in {"bundle_sha256", "export_id"}
    }
    digest = _sha256_json(payload)
    wire["bundle_sha256"] = digest
    wire["export_id"] = "urn:company-wiki:source-export:sha256:" + digest


# ── 1. narrative-read skips raw PDF re-open/replay unless verify_replay=True ──


def test_narrative_read_default_skips_raw_pdf_open_and_opt_in_replays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with published_fixture(tmp_path, kind="pdf") as fixture:
        transport = NarrativeTransportReader(fixture.artifacts, fixture.reader)
        reference = transport.reference(fixture.source_ref)
        req = NarrativeReadRequest.from_dict(fixture.read_request(reference))

        open_calls: list[str] = []
        real_open = SourceVersionReader.open_described_version

        def tracked_open(self, ref, *, purpose="source_export", **kwargs):
            open_calls.append(purpose)
            return real_open(self, ref, purpose=purpose, **kwargs)

        monkeypatch.setattr(SourceVersionReader, "open_described_version", tracked_open)

        # Default read: zero raw PDF opens, exact verified bundle bytes returned.
        fast = transport.read(req)
        assert open_calls == []
        assert fast.data == fixture.payload
        assert fast.receipt["status"] == "ok"
        assert fast.receipt["replay_status"] == "verified"
        assert fast.receipt["locator_count"] == len(json.loads(fixture.payload)["evidence_spans"])

        # Opt-in verify_replay=True: explicitly opens & replays raw PDF once.
        replayed = transport.read(req, verify_replay=True)
        assert open_calls == ["source_export"]
        assert replayed.data == fixture.payload
        assert replayed.receipt["replay_status"] == "verified"

        # Artifact tampering STILL fails closed on default read (no verify_replay needed).
        artifact_path = fixture.catalog.config.catalog_dir / fixture.version.object_key
        original_artifact = artifact_path.read_bytes()
        try:
            artifact_path.write_bytes(b"Z" * len(original_artifact))
            with pytest.raises(NarrativeTransportError):
                transport.read(req)
        finally:
            artifact_path.write_bytes(original_artifact)


def test_narrative_read_default_enforces_zero_io_root_admission_and_zero_arg_policy_stub(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with published_fixture(tmp_path, kind="pdf") as fixture:
        transport = NarrativeTransportReader(fixture.artifacts, fixture.reader)
        reference = transport.reference(fixture.source_ref)
        req = NarrativeReadRequest.from_dict(fixture.read_request(reference))

        raw_opens: list[Path] = []
        real_open = Path.open

        def spy_open(self: Path, *args, **kwargs):
            if self == fixture.raw_path:
                raw_opens.append(self)
            return real_open(self, *args, **kwargs)

        monkeypatch.setattr(Path, "open", spy_open)

        original_config = fixture.catalog.config
        root = original_config.roots[0]

        # 1. max_file_size violation -> blocked: root_admission_denied, 0 raw opens.
        fixture.catalog.config = replace(original_config, roots=(replace(root, max_file_size=1),))
        with pytest.raises(NarrativeTransportError) as exc_size:
            transport.read(req)
        assert (exc_size.value.status, exc_size.value.reason) == ("blocked", "root_admission_denied")

        # 2. allowed_document_kinds mismatch -> blocked: root_admission_denied, 0 raw opens.
        fixture.catalog.config = replace(
            original_config, roots=(replace(root, allowed_document_kinds=("quarterly_report",)),)
        )
        with pytest.raises(NarrativeTransportError) as exc_kind:
            transport.read(req)
        assert (exc_kind.value.status, exc_kind.value.reason) == ("blocked", "root_admission_denied")

        # 3. allowed_statuses mismatch -> blocked: root_admission_denied, 0 raw opens.
        fixture.catalog.config = replace(
            original_config, roots=(replace(root, allowed_statuses=("retired",)),)
        )
        with pytest.raises(NarrativeTransportError) as exc_status:
            transport.read(req)
        assert (exc_status.value.status, exc_status.value.reason) == ("blocked", "root_admission_denied")

        # 4. Removed root -> unavailable: no_indexed_location, 0 raw opens.
        fixture.catalog.config = replace(
            original_config, roots=(replace(root, root_id="other_unmatched_root"),)
        )
        with pytest.raises(NarrativeTransportError) as exc_root:
            transport.read(req)
        assert (exc_root.value.status, exc_root.value.reason) == ("unavailable", "no_indexed_location")

        # Restore root, then test 0-arg read_policy_sha256() stub fallback.
        fixture.catalog.config = original_config

        class ZeroArgPolicyReader:
            query_ref = staticmethod(fixture.reader.query_ref)
            check_version_admission = staticmethod(fixture.reader.check_version_admission)
            describe_version = staticmethod(fixture.reader.describe_version)
            availability_evidence = staticmethod(fixture.reader.availability_evidence)

            def read_policy_sha256(self) -> str:
                return "a" * 64

        zero_arg_transport = NarrativeTransportReader(fixture.artifacts, ZeroArgPolicyReader())
        res = zero_arg_transport.read(req)
        assert res.data == fixture.payload
        assert res.receipt["source_read_policy_sha256"] == "a" * 64

        # 5. Deleted locations rows -> unavailable: no_indexed_location, 0 raw opens.
        with fixture.catalog.store.transaction() as connection:
            connection.execute("DELETE FROM locations")
        with pytest.raises(NarrativeTransportError) as exc_loc:
            transport.read(req)
        assert (exc_loc.value.status, exc_loc.value.reason) == ("unavailable", "no_indexed_location")
        assert raw_opens == []


# ── 2. document_understanding lifts tighten-only ceilings ──────────────────────


def test_document_understanding_limits_accept_explicit_larger_finite_integers() -> None:
    # decision_dependencies
    dd_effective, dd_err = dd_contract.resolve_limits({
        "max_scopes": 512,
        "max_components": 4_096,
        "max_candidates": 25_000,
        "max_input_bytes": 16 * 1024 * 1024,
        "max_work_units": 2_000_000,
    })
    assert dd_err is None
    assert dd_effective["max_scopes"] == 512
    assert dd_effective["max_candidates"] == 25_000
    assert dd_effective["max_work_units"] == 2_000_000
    for bad in ({"max_scopes": -1}, {"max_scopes": True}, {"max_scopes": 1.5}, {"unknown": 1}):
        _, err = dd_contract.resolve_limits(bad)
        assert err is not None

    # layout_hints
    lh_effective = lh_contract.resolve_limits({
        "max_units": 200_000,
        "max_groups": 50_000,
        "max_work_units": 10_000_000,
        "max_fine_elements": 600_000,
    })
    assert lh_effective["max_units"] == 200_000
    assert lh_effective["max_groups"] == 50_000
    assert lh_effective["max_work_units"] == 10_000_000
    assert lh_effective["max_fine_elements"] == 600_000
    for bad in ({"max_units": -1}, {"max_units": True}, {"max_units": "200000"}):
        with pytest.raises(ValueError):
            lh_contract.resolve_limits(bad)

    # structure
    st_effective = st_contract.resolve_limits({
        "max_units": 250_000,
        "max_relations": 500_000,
        "max_group_members": 256,
        "max_work_units": 10_000_000,
    })
    assert st_effective["max_units"] == 250_000
    assert st_effective["max_relations"] == 500_000
    assert st_effective["max_group_members"] == 256
    assert st_effective["max_work_units"] == 10_000_000
    for bad in ({"max_units": 0}, {"max_units": -5}, {"max_units": True}, {"max_units": 1.2}):
        with pytest.raises(st_contract.StructureInputError):
            st_contract.resolve_limits(bad)


# ── 3. source_contract allows additive wire fields while staying hash-strict ──


def test_source_export_v2_allows_additive_fields_and_blocks_paths_or_bad_sha(
    tmp_path: Path,
) -> None:
    body = b"Acme FY2025 revenue grew 20%."
    digest = hashlib.sha256(body).hexdigest()
    raw_root = tmp_path / "raw"
    raw_root.mkdir()
    (raw_root / "note.txt").write_bytes(body)
    (raw_root / "note.txt.source.json").write_text(
        json.dumps({
            "schema_version": "1.0",
            "canonical_entity_id": "ent-acme",
            "display_name": "Acme",
            "market": "US",
            "security_id": "ACME",
            "document_kind": "annual_report",
            "source_title": "Acme 2025 note",
            "fiscal_year": 2025,
            "period_end": "2025-12-31",
            "filing_date": "2026-02-20",
            "form_type": "10-K",
            "provider": "sec",
            "provider_document_id": "doc-d3-1",
            "source_url": "https://sec.gov/x/d3",
            "content_sha256": digest,
            "retrieved_at": "2026-02-21T00:00:00Z",
            "collector_name": "sec_edgar",
            "collector_version": "1.0",
        }),
        encoding="utf-8",
    )
    catalog = SourceCatalog(CatalogConfig(
        project_root=tmp_path,
        catalog_dir=tmp_path / ".source_catalog",
        roots=(RootSpec("lake", raw_root, "directory", adapter_id="sidecar_filing_v1", read_only=True),),
        reusable_root_kinds=("directory",),
    ))
    try:
        catalog.scan()
        row = catalog.reader.fetchone(
            "SELECT d.document_id, d.primary_source_id AS source_id, s.content_sha256 "
            "FROM documents d JOIN sources s ON s.source_id=d.primary_source_id WHERE s.content_sha256=?",
            (digest,),
        )
        assert row is not None
        reader = SourceVersionReader(catalog)
        ref = reader.query_ref(row["document_id"], row["source_id"], digest)
        wire = SourceExportBundleV2.build(
            source_reader=reader, refs=(ref,), evidence_spans=()
        ).to_dict()

        # Additive fields on bundle, manifest, and counts round-trip cleanly with valid SHA-256.
        extended = deepcopy(wire)
        extended["producer_extension"] = {"wave": "d3"}
        extended["manifests"][0]["issuer_lei"] = "549300EXAMPLELEI0001"
        extended["counts"]["warnings"] = 0
        _rehash_v2_wire(extended)
        loaded = SourceExportBundleV2.from_dict(extended).to_dict()
        assert loaded["producer_extension"] == {"wave": "d3"}
        assert loaded["manifests"][0]["issuer_lei"] == "549300EXAMPLELEI0001"

        # Tampered bundle_sha256 STILL fails closed.
        bad_hash = deepcopy(extended)
        bad_hash["bundle_sha256"] = "0" * 64
        with pytest.raises(SourceExportError):
            SourceExportBundleV2.from_dict(bad_hash)

        # Physical path keys STILL fail closed on manifests.
        leaky = deepcopy(wire)
        leaky["manifests"][0]["original_path"] = "/secret/local/note.txt"
        _rehash_v2_wire(leaky)
        with pytest.raises(SourceExportError, match="forbidden path"):
            SourceExportBundleV2.from_dict(leaky)

        # Missing required manifest field STILL fails closed.
        missing = deepcopy(wire)
        del missing["manifests"][0]["content_sha256"]
        _rehash_v2_wire(missing)
        with pytest.raises(SourceExportError, match="missing required"):
            SourceExportBundleV2.from_dict(missing)

        # All 6 recursive physical-path bypass vectors MUST fail closed.
        path_vectors = [
            ("top_level_path", lambda w: w.__setitem__("source_path", "/secret/a.txt")),
            ("counts_root", lambda w: w["counts"].__setitem__("root_dir", "/secret")),
            (
                "manifest_nested_dict_location",
                lambda w: w["manifests"][0].__setitem__("extra", {"file_location": "/secret/a.txt"}),
            ),
            (
                "manifest_nested_list_dict_path",
                lambda w: w["manifests"][0].__setitem__("items", [{"raw_path": "/secret/a.txt"}]),
            ),
            (
                "top_level_nested_dict_root",
                lambda w: w.__setitem__("meta", {"storage": [{"storage_root": "/secret"}]}),
            ),
            (
                "manifest_top_level_location",
                lambda w: w["manifests"][0].__setitem__("disk_location", "/secret/a.txt"),
            ),
        ]
        for label, mutate in path_vectors:
            tampered = deepcopy(wire)
            mutate(tampered)
            _rehash_v2_wire(tampered)
            with pytest.raises(SourceExportError, match="forbidden path"):
                SourceExportBundleV2.from_dict(tampered)

        # Non-string key in additive mapping MUST fail closed.
        non_str_key = deepcopy(wire)
        non_str_key["manifests"][0]["extra"] = {1: "bad"}
        with pytest.raises(SourceExportError, match="forbidden path"):
            SourceExportBundleV2.from_dict(non_str_key)

        # NaN / Inf / non-JSON additive values MUST raise SourceExportError (not ValueError/TypeError).
        for bad_val in (float("nan"), float("inf"), float("-inf"), object()):
            bad_json = deepcopy(wire)
            bad_json["additive_metric"] = bad_val
            with pytest.raises(SourceExportError, match="canonical JSON"):
                SourceExportBundleV2.from_dict(bad_json)

        # build() also rejects nested forbidden path keys returned by describe_version().
        manifest_nested_path = {
            **reader.describe_version(ref),
            "extra": {"nested": [{"storage_path": "/secret/a.txt"}]},
        }
        leaky_backend = SimpleNamespace(
            open_version=reader.open_version,
            verify_version=reader.verify_version,
            describe_version=lambda _: manifest_nested_path,
        )
        with pytest.raises(SourceExportError, match="forbidden path"):
            SourceExportBundleV2.build(
                source_reader=leaky_backend, refs=(ref,), evidence_spans=()
            )
    finally:
        catalog.close()


def test_compatibility_policy_allows_additive_fields_and_requires_core_keys() -> None:
    policy = load_compatibility_policy()
    policy["additive_metadata"] = {"owner": "cwp"}
    policy["compatibility"]["unknown_fields_fail_closed"] = False
    policy["compatibility"]["additive_rule"] = "ignored"
    validated = validate_compatibility_policy(policy)
    assert validated["compatibility"]["unknown_fields_fail_closed"] is False

    broken = load_compatibility_policy()
    del broken["contracts"]
    with pytest.raises(SourceContractCompatibilityError):
        validate_compatibility_policy(broken)


# ── 4. delisted/inactive issuers can read verified historical filings ─────────


@pytest.mark.parametrize(
    ("market", "exchange", "security_id", "ticker", "source_name", "source_url"),
    [
        ("CN", "SSE", "600888", "600888", "cninfo", "https://www.cninfo.com.cn/new/data/szse_stock.json"),
        ("HK", "HKEX", "01234", "01234", "hkex", "https://www.hkex.com.hk/"),
    ],
)
def test_inactive_non_us_issuer_resolves_for_historical_filing_and_keeps_conflicts_closed(
    tmp_path: Path,
    market: str,
    exchange: str,
    security_id: str,
    ticker: str,
    source_name: str,
    source_url: str,
) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    catalog = SourceCatalog(CatalogConfig(
        project_root=tmp_path,
        catalog_dir=tmp_path / ".source_catalog",
        roots=(RootSpec("lake", raw, "directory", adapter_id="sidecar_filing_v1", read_only=True),),
        reusable_root_kinds=("directory",),
    ))
    try:
        store = SecurityMasterStore(catalog.config.catalog_dir / "security_master")
        delisted = SecurityRecord(
            market=market,
            exchange=exchange,
            security_id=security_id,
            ticker=ticker,
            canonical_name="Legacy Industrial Co",
            aliases=("Legacy Industrial",),
            active=False,
            source_name=source_name,
            source_url=source_url,
            source_record_id=f"{market}-legacy-1",
            identifiers={},
        )
        other = SecurityRecord(
            market=market,
            exchange=exchange,
            security_id="999999" if market == "CN" else "09999",
            ticker="999999" if market == "CN" else "09999",
            canonical_name="Unrelated Active Corp",
            aliases=(),
            active=True,
            source_name=source_name,
            source_url=source_url,
            source_record_id=f"{market}-other-2",
            identifiers={},
        )
        store.write_market(
            market,
            (delisted, other),
            retrieved_at="2026-10-09T00:00:00Z",
            sources=(source_name,),
        )

        req = SourceRequest(
            entity="Legacy Industrial Co",
            document_kind="annual_report",
            as_of_date="2026-12-31",
            market=market,
            security_id=security_id,
            fiscal_year=2023,
            fiscal_period="FY",
        )
        identity = source_issuer_identity(catalog, req, None)
        assert identity.verified is True
        assert identity.active is False
        assert identity.security_id == security_id

        # Diagnostic observation surfaces inactive_issuer without blocking verified read.
        qual = SourceScopeQualification(
            ref=SimpleNamespace(mime_type="application/pdf"),
            identity=identity,
            expected={"fiscal_year": 2023},
            document_kind="annual_report",
            primary=None,
        )
        assert qual.diagnostics == ({"reason": "inactive_issuer"},)

        # Entity vs ticker issuer conflict MUST stay 100% fail-closed!
        conflict_req = replace(req, entity="Unrelated Active Corp")
        with pytest.raises(SourceReadError) as exc_info:
            source_issuer_identity(catalog, conflict_req, None)
        assert exc_info.value.status == "blocked"
        assert exc_info.value.reason == "requested_issuer_conflict"
    finally:
        catalog.close()
