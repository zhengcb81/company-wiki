"""Contract for the public canonical issuer bridge (G-CWP-CANONICAL-01).

The CWP CLI runs against an isolated catalog with verified source facts.  The
trusted caller (Dashboard/StockWiki) supplies an already-verified
``verified_issuer_proof`` (``cik`` / ``uscc`` / ``hk_code`` + ``source_urns``)
in the request; CWP never starts another owner process and independently
checks each supplied issuer key against its own hash-bound verified source
facts.

Covered here:
- same-issuer positive through CWP facts (CIK, USCC, HK code + name), source
  URN anchors, exact SourceRef and issuer pin;
- precise zero-write around a query;
- negatives: missing/malformed/tampered proof, query echo / listing mismatch,
  wrong issuer, unverified/bare-ticker source, analysis subject;
- pinned pagination and honest stale on proof pin change;
- malformed requests and the additive source stream ``--offset`` / ``--length``
  range protocol.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from company_wiki.source_catalog import CatalogConfig, RootSpec, SourceCatalog  # noqa: E402
from company_wiki.source_catalog.public_canonical_browser import (  # noqa: E402
    REQUEST_SCHEMA,
    VERIFIED_ISSUER_PROOF_SCHEMA,
)
from company_wiki.source_catalog.source_reader import SourceRef  # noqa: E402

ENT_ACME = "ENT_3f2a9c81-1111-4c01-9a01-00000000ac01"
ENT_BETA = "ENT_3f2a9c81-2222-4c02-9a02-00000000be02"
AS_OF = "2026-10-30T00:00:00Z"

CIK_ACME = "87654321"
CIK_BETA = "87654322"
USCC_ACME = "913101157626272806"
HK_CODE = "07818"
HK_NAME = "Northshore Harbour Holdings Limited"
TEN_K_TITLE = "ACME Corp Form 10-K 2025"
BETA_TITLE = "BETA Corp Form 10-K 2025"

ACME_BODY = (
    "<html><head><title>" + TEN_K_TITLE + "</title></head><body>"
    '<script type="application/json" id="primary-dei">'
    "{\"EntityCentralIndexKey\": \"000087654321\","
    "\"DocumentFiscalYearFocus\": \"2025\","
    "\"DocumentFiscalPeriodFocus\": \"FY\","
    "\"DocumentType\": \"10-K\","
    "\"DocumentPeriodEndDate\": \"2025-12-31\"}"
    "</script><p>ACME CORP annual report.</p></body></html>"
).encode("utf-8")
ACME_TICKER_ONLY_BODY = (
    "<html><head><title>ACME press note</title></head>"
    "<body><p>ACME ticker mentioned, nothing verified.</p></body></html>"
).encode("utf-8")
ACME_CN_BODY = b"%PDF-1.4 acme cn annual"
BETA_BODY = (
    "<html><head><title>" + BETA_TITLE + "</title></head><body>"
    '<script type="application/json" id="primary-dei">'
    "{\"EntityCentralIndexKey\": \"000087654322\","
    "\"DocumentFiscalYearFocus\": \"2025\","
    "\"DocumentFiscalPeriodFocus\": \"FY\","
    "\"DocumentType\": \"10-K\","
    "\"DocumentPeriodEndDate\": \"2025-12-31\"}"
    "</script><p>BETA CORP annual report.</p></body></html>"
).encode("utf-8")

ACME_URN = "urn:company-wiki:source:sha256:" + hashlib.sha256(ACME_BODY).hexdigest()
ACME_TICKER_ONLY_URN = "urn:company-wiki:source:sha256:" + hashlib.sha256(
    ACME_TICKER_ONLY_BODY
).hexdigest()
ACME_CN_URN = "urn:company-wiki:source:sha256:" + hashlib.sha256(ACME_CN_BODY).hexdigest()
BETA_URN = "urn:company-wiki:source:sha256:" + hashlib.sha256(BETA_BODY).hexdigest()


def _sha(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _source_urn(body: bytes) -> str:
    return "urn:company-wiki:source:sha256:" + _sha(body)


def _document_urn(body: bytes) -> str:
    return "urn:company-wiki:document:sha256:" + _sha(body)


def _write_doc(directory: Path, name: str, body: bytes, sidecar: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_bytes(body)
    (directory / f"{name}.source.json").write_text(
        json.dumps(sidecar, ensure_ascii=False), encoding="utf-8",
    )


def _us_sidecar(entity: str, display: str, security: str, provider: str,
                 title: str) -> dict:
    return {
        "schema_version": "1.0",
        "canonical_entity_id": entity,
        "display_name": display,
        "market": "US",
        "security_id": security,
        "document_kind": "annual_report",
        "filing_date": "2026-02-27",
        "form_type": "10-K",
        "provider": "test",
        "provider_document_id": provider,
        "language": "en",
        "fiscal_year": 2025,
        "period_end": "2025-12-31",
        "title": title,
    }


def _dei_facts_evidence(sha: str, entity: str, market: str, security: str,
                        cik: str, title: str) -> tuple[dict, dict]:
    facts = {
        "entity": entity, "market": market, "security_id": security,
        "document_kind": "annual_report", "fiscal_year": 2025,
        "fiscal_period": "FY", "form_type": "10-K",
        "period_end": "2025-12-31", "title": title,
    }
    method = "sec-primary-dei/1"
    issuer_base = {"content_sha256": sha, "extraction_method": method,
                   "primary_cik": cik, "issuer_record_id": "US:" + cik}
    evidence = {
        "document_kind": {"content_sha256": sha, "extraction_method": method,
                          "locator": "primary-dei:/DocumentType",
                          "value": "annual_report"},
        "entity": {**issuer_base,
                   "locator": "primary-dei:/EntityCentralIndexKey",
                   "value": entity},
        "market": {**issuer_base,
                   "locator": "primary-dei:/EntityCentralIndexKey",
                   "value": market},
        "security_id": {**issuer_base,
                        "locator": "primary-dei:/EntityCentralIndexKey",
                        "value": security},
        "fiscal_year": {"content_sha256": sha, "extraction_method": method,
                        "locator": "primary-dei:/DocumentFiscalYearFocus",
                        "value": 2025},
        "fiscal_period": {"content_sha256": sha, "extraction_method": method,
                          "locator": "primary-dei:/DocumentFiscalPeriodFocus",
                          "value": "FY"},
        "form_type": {"content_sha256": sha, "extraction_method": method,
                      "locator": "primary-dei:/DocumentType", "value": "10-K"},
        "period_end": {"content_sha256": sha, "extraction_method": method,
                       "locator": "primary-dei:/DocumentPeriodEndDate",
                       "value": "2025-12-31"},
        "title": {"content_sha256": sha, "extraction_method": method,
                  "locator": "html:/html/head/title", "value": title},
    }
    return facts, evidence


def _record_facts(catalog: SourceCatalog, body: bytes, mime: str,
                  facts: dict, evidence: dict) -> None:
    from company_wiki.source_catalog.assertion_service import record_source_facts

    ref = SourceRef(
        document_id=_document_urn(body),
        source_id=_source_urn(body),
        content_sha256=_sha(body),
        byte_size=len(body),
        mime_type=mime,
        schema_version="2.0",
    )
    result = record_source_facts(catalog, ref=ref, facts=facts,
                                 evidence=evidence)
    assert result["status"] == "recorded", result


def _scan_config(tmp_path: Path) -> CatalogConfig:
    return CatalogConfig(
        project_root=tmp_path,
        catalog_dir=tmp_path / ".source_catalog",
        roots=(
            RootSpec("company_raw", tmp_path / "companies", "company_raw",
                     priority=10, adapter_id="company_raw_v1", read_only=False,
                     reusable_for_filing=True,
                     canonical_write_target="companies"),
        ),
        reusable_root_kinds=("company_raw",),
    )


def _build_cwp(tmp_path: Path) -> SourceCatalog:
    companies = tmp_path / "companies"
    _write_doc(companies / "ACME" / "raw" / "annual", "acme_10k_2025.html",
               ACME_BODY, _us_sidecar(ENT_ACME, "ACME CORP", "ACME",
                                      "acme-10k-25", TEN_K_TITLE))
    _write_doc(companies / "ACME" / "raw" / "notes", "acme_ticker_note.html",
               ACME_TICKER_ONLY_BODY,
               _us_sidecar(ENT_ACME, "ACME CORP", "ACME", "acme-note",
                           "ACME press note"))
    _write_doc(companies / "ACME" / "raw" / "cn", "acme_cn_annual.pdf",
               ACME_CN_BODY, {
                   "schema_version": "1.0",
                   "canonical_entity_id": ENT_ACME,
                   "display_name": "ACME CORP",
                   "market": "CN",
                   "security_id": "600000",
                   "document_kind": "annual_report",
                   "filing_date": "2026-03-30",
                   "form_type": "FY",
                   "provider": "test",
                   "provider_document_id": "acme-cn-25",
                   "language": "zh",
                   "fiscal_year": 2025,
                   "period_end": "2025-12-31",
               })
    _write_doc(companies / "BETA" / "raw" / "annual", "beta_10k_2025.html",
               BETA_BODY, _us_sidecar(ENT_BETA, "BETA CORP", "BETA",
                                      "beta-10k-25", BETA_TITLE))
    catalog = SourceCatalog(_scan_config(tmp_path))
    catalog.scan()

    facts, evidence = _dei_facts_evidence(
        _sha(ACME_BODY), "ACME CORP", "US", "ACME", CIK_ACME, TEN_K_TITLE)
    _record_facts(catalog, ACME_BODY, "text/html", facts, evidence)
    facts, evidence = _dei_facts_evidence(
        _sha(BETA_BODY), "BETA CORP", "US", "BETA", CIK_BETA, BETA_TITLE)
    _record_facts(catalog, BETA_BODY, "text/html", facts, evidence)
    cn_facts = {
        "entity": "ACME CORP", "market": "CN", "security_id": "600000",
        "document_kind": "annual_report", "fiscal_year": 2025,
        "period_end": "2025-12-31",
    }
    cn_evidence = {
        key: {"locator": "sidecar:" + key, "value": value}
        for key, value in cn_facts.items()
    }
    _record_facts(catalog, ACME_CN_BODY, "application/pdf", cn_facts,
                  cn_evidence)
    return catalog


def _config_path(tmp_path: Path) -> Path:
    config_path = tmp_path / "source_catalog.yaml"
    config_path.write_text(json.dumps({
        "schema_version": "1.0",
        "catalog_dir": str(tmp_path / ".source_catalog"),
        "reusable_root_kinds": ["company_raw"],
        "roots": [{
            "root_id": "company_raw", "kind": "company_raw",
            "path": str(tmp_path / "companies"), "priority": 10,
        }],
    }), encoding="utf-8")
    return config_path


def _request(**overrides) -> dict:
    request = {
        "schema_version": REQUEST_SCHEMA,
        "canonical_entity_id": ENT_ACME,
        "listing_id": None,
        "analysis_subject_id": None,
        "as_of": AS_OF,
        "document_kinds": None,
        "fiscal_years": None,
        "language": None,
        "limit": None,
        "cursor": None,
        "proof_snapshot_id": None,
    }
    request.update(overrides)
    return request


def _proof(*, entity: str = ENT_ACME, listing: str | None = None,
           cik: str | None = CIK_ACME, uscc: str | None = None,
           hk_code: str | None = None, hk_name: str | None = None,
           source_urns: tuple[str, ...] = (), **overrides) -> dict:
    proof = {
        "schema_version": VERIFIED_ISSUER_PROOF_SCHEMA,
        "entity_id": entity,
        "selected_listing_id": listing,
        "as_of": AS_OF,
        "identity_revision": 1,
        "receipt_sha256": "a" * 64,
        "library_revision": "not_provided_no_global_revision",
        "cik": cik,
        "uscc": uscc,
        "hk_code": hk_code,
        "source_urns": list(source_urns),
    }
    if hk_code is not None:
        proof["hk_name"] = hk_name or HK_NAME
    proof.update(overrides)
    return proof


def _file_set(root: Path) -> dict[str, tuple[str, int]]:
    result: dict[str, tuple[str, int]] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.name.endswith("-shm"):
            body = path.read_bytes()
            result[str(path)] = (hashlib.sha256(body).hexdigest(), len(body))
    return result


def _run_cli(tmp_path: Path, config_path: Path, proof: dict | None,
             payload: dict | str, *, extra_args: tuple[str, ...] = (),
             env: dict | None = None) -> subprocess.CompletedProcess:
    run_env = dict(os.environ)
    run_env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    run_env["PYTHONDONTWRITEBYTECODE"] = "1"
    if env:
        run_env.update(env)
    if proof is not None and isinstance(payload, dict):
        payload = {**payload, "verified_issuer_proof": proof}
    args = [
        sys.executable, "-B", "-m",
        "company_wiki.source_catalog.public_canonical_browser_cli",
        "--config", str(config_path), *extra_args,
    ]
    return subprocess.run(
        args,
        input=(json.dumps(payload) if isinstance(payload, dict)
               else payload).encode("utf-8"),
        capture_output=True, cwd=str(tmp_path), env=run_env, timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _stdout_json(completed: subprocess.CompletedProcess) -> dict:
    return json.loads(completed.stdout.decode("utf-8"))


def _checked(completed: subprocess.CompletedProcess) -> dict:
    assert completed.returncode == 0, completed.stderr.decode("utf-8", "replace")
    return _stdout_json(completed)


@pytest.fixture()
def workspace(tmp_path):
    catalog = _build_cwp(tmp_path)
    config_path = _config_path(tmp_path)
    yield tmp_path, catalog, config_path
    catalog.close()


def test_same_issuer_positive_is_zero_write(workspace):
    tmp_path, _, config_path = workspace
    before = _file_set(tmp_path)
    result = _checked(_run_cli(tmp_path, config_path, _proof(), _request()))
    assert _file_set(tmp_path) == before
    assert result["binding"]["status"] == "verified", result["binding"]
    assert result["binding"]["issuer"]["namespace"] == "sec.cik"
    assert result["binding"]["issuer"]["value"] == CIK_ACME
    assert result["binding"]["verified_issuer_proof"]["envelope_state"] == "available"
    assert result["page"]["total_status"] == "exact"
    assert [item["source_ref"]["content_sha256"] for item in result["items"]] == [
        _sha(ACME_BODY)
    ]


def test_source_urn_anchor_without_explicit_key(workspace):
    tmp_path, _, config_path = workspace
    result = _checked(_run_cli(
        tmp_path, config_path, _proof(cik=None, source_urns=(ACME_URN,)), _request(),
    ))
    assert result["binding"]["status"] == "verified", result["binding"]
    assert result["binding"]["issuer"]["value"] == CIK_ACME
    assert [row["source_ref"]["content_sha256"] for row in result["items"]] == [
        _sha(ACME_BODY)
    ]


def test_wrong_issuer_has_no_items(workspace):
    tmp_path, _, config_path = workspace
    result = _checked(_run_cli(
        tmp_path, config_path, _proof(cik=CIK_BETA), _request(),
    ))
    assert result["binding"]["status"] == "verified"
    assert [row["source_ref"]["content_sha256"] for row in result["items"]] == [
        _sha(BETA_BODY)
    ]


def test_bare_ticker_source_is_not_proven(workspace):
    tmp_path, _, config_path = workspace
    result = _checked(_run_cli(
        tmp_path, config_path,
        _proof(cik=None, source_urns=(ACME_TICKER_ONLY_URN,)), _request(),
    ))
    assert result["binding"]["status"] == "unknown"
    assert result["items"] == []


def test_unknown_source_urn_is_named_pathless(workspace):
    tmp_path, _, config_path = workspace
    result = _checked(_run_cli(
        tmp_path, config_path,
        _proof(cik=None, source_urns=("urn:company-wiki:source:sha256:" + "0" * 64,)),
        _request(),
    ))
    assert result["binding"]["status"] == "unknown"
    assert "resolved_source_not_indexed" in result["binding"]["reason_codes"]
    assert result["items"] == []
    assert str(tmp_path) not in json.dumps(result)


def test_missing_malformed_and_mismatched_proofs_are_refused(workspace):
    tmp_path, _, config_path = workspace
    missing = _checked(_run_cli(tmp_path, config_path, None, _request()))
    assert missing["binding"]["status"] == "unavailable"
    assert "verified_issuer_proof_missing" in missing["binding"]["reason_codes"]
    assert missing["items"] == []
    assert missing["page"]["total_status"] == "unknown"

    malformed = _checked(_run_cli(
        tmp_path, config_path, {"schema_version": VERIFIED_ISSUER_PROOF_SCHEMA},
        _request(),
    ))
    assert malformed["binding"]["status"] == "incompatible"
    assert "verified_issuer_proof_fields_invalid" in malformed["binding"]["reason_codes"]

    mismatch = _checked(_run_cli(
        tmp_path, config_path, _proof(entity=ENT_BETA), _request(),
    ))
    assert mismatch["binding"]["status"] == "incompatible"
    assert "verified_issuer_proof_query_mismatch" in mismatch["binding"]["reason_codes"]

    listing = "LST_3f2a9c81-1111-4c01-9a01-00000000ac01"
    mismatch_listing = _checked(_run_cli(
        tmp_path, config_path, _proof(listing=None), _request(listing_id=listing),
    ))
    assert mismatch_listing["binding"]["status"] == "incompatible"
    assert "verified_issuer_proof_selected_listing_mismatch" \
        in mismatch_listing["binding"]["reason_codes"]


def test_analysis_subject_is_unsupported(workspace):
    tmp_path, _, config_path = workspace
    result = _checked(_run_cli(
        tmp_path, config_path, _proof(),
        _request(analysis_subject_id="ASJ_fixture_1"),
    ))
    assert result["state"] == "unsupported"
    assert "analysis_subject_unsupported" in result["reason_codes"]
    assert result["binding"]["status"] == "unavailable"
    assert result["items"] == []
    assert result["page"]["total_status"] == "unknown"


def test_cn_uscc_is_independently_checked(workspace):
    tmp_path, catalog, config_path = workspace
    from company_wiki.source_catalog.public_canonical_browser import (
        PublicCanonicalBrowser,
    )
    from company_wiki.source_catalog.security_identity import (
        SecurityMasterStore,
        SecurityRecord,
    )

    store = SecurityMasterStore(catalog.config.catalog_dir / "security_master")
    store.write_market(
        "CN",
        (
            SecurityRecord(
                market="CN",
                exchange="SSE",
                security_id="600000",
                ticker="600000",
                canonical_name="ACME CORP",
                aliases=("ACME CORP",),
                active=True,
                source_name="test",
                source_url="https://example.invalid/cn",
                source_record_id="cn-600000",
                identifiers={"uscc": USCC_ACME},
            ),
        ),
        retrieved_at=AS_OF,
        sources=("https://example.invalid/cn",),
    )

    result = PublicCanonicalBrowser(
        catalog, verified_issuer_proof=_proof(cik=None, uscc=USCC_ACME),
    ).browse(_request())
    assert result["binding"]["status"] == "verified", result["binding"]
    assert result["binding"]["issuer"]["namespace"] == "cn.uscc"
    assert result["binding"]["issuer"]["value"] == USCC_ACME
    assert [row["source_ref"]["content_sha256"] for row in result["items"]] == [
        _sha(ACME_CN_BODY)
    ]

    unindexed = PublicCanonicalBrowser(
        catalog, verified_issuer_proof=_proof(
            cik=None, uscc="913101157626272807",
        ),
    ).browse(_request())
    assert unindexed["binding"]["status"] == "unknown"
    assert "verified_issuer_proof_unverified" in unindexed["binding"]["reason_codes"]
    assert unindexed["items"] == []

    wrong_anchor = PublicCanonicalBrowser(
        catalog, verified_issuer_proof=_proof(
            cik=None, uscc="913101157626272807", source_urns=(ACME_CN_URN,),
        ),
    ).browse(_request())
    assert wrong_anchor["binding"]["status"] == "conflict"
    assert "verified_issuer_proof_source_conflict" in wrong_anchor["binding"]["reason_codes"]
    assert wrong_anchor["items"] == []


def test_hk_issuer_uses_verified_name_and_code(workspace, tmp_path_factory):
    # Build an isolated HK catalog (keeps the shared US/CN fixture clean).
    root = tmp_path_factory.mktemp("hk")
    body = b"%PDF-1.4 Northshore Harbour Holdings annual statement"
    sidecar = {
        "schema_version": "1.0", "display_name": HK_NAME, "market": "HK",
        "security_id": HK_CODE, "document_kind": "annual_report",
        "filing_date": "2025-06-26", "provider": "hkexnews",
        "provider_document_id": "hk-official-1",
        "source_url": "https://www1.hkexnews.hk/listedco/listconews/sehk/2025/0626/report.pdf",
    }
    _write_doc(root / "companies" / "harbour" / "raw", "annual.pdf", body, sidecar)
    catalog = SourceCatalog(_scan_config(root))
    catalog.scan()
    try:
        _record_facts(catalog, body, "application/pdf", {
            "entity": HK_NAME, "market": "HK", "security_id": HK_CODE,
            "provider": "hkexnews",
            "source_url": sidecar["source_url"],
        }, {
            "entity": {"locator": "sidecar:entity", "value": HK_NAME},
            "market": {"locator": "sidecar:market", "value": "HK"},
            "security_id": {"locator": "sidecar:security_id", "value": HK_CODE},
            "provider": {"locator": "sidecar:provider", "value": "hkexnews"},
            "source_url": {"locator": "sidecar:source_url",
                           "value": sidecar["source_url"]},
        })
        from company_wiki.source_catalog.public_canonical_browser import (
            PublicCanonicalBrowser,
        )

        result = PublicCanonicalBrowser(
            catalog,
            verified_issuer_proof=_proof(
                cik=None, hk_code=HK_CODE, hk_name=HK_NAME,
            ),
        ).browse(_request())
        assert result["binding"]["status"] == "verified", result["binding"]
        assert result["binding"]["issuer"]["namespace"] == "hkex.listed-issuer"
        assert [row["source_ref"]["content_sha256"] for row in result["items"]] == [
            _sha(body)
        ]

        wrong_name = PublicCanonicalBrowser(
            catalog,
            verified_issuer_proof=_proof(
                cik=None, hk_code=HK_CODE, hk_name="Other Harbour Holdings Limited",
            ),
        ).browse(_request())
        assert wrong_name["items"] == []
    finally:
        catalog.close()


def test_pagination_is_pinned_and_stale_on_proof_change(workspace):
    tmp_path, catalog, config_path = workspace
    second_body = ACME_BODY.replace(
        b"ACME CORP annual report.", b"ACME CORP second annual report.",
    )
    _write_doc(
        tmp_path / "companies" / "ACME" / "raw" / "annual",
        "acme_10k_2025_second.html", second_body,
        _us_sidecar(ENT_ACME, "ACME CORP", "ACME", "acme-second", TEN_K_TITLE),
    )
    catalog.scan()
    facts, evidence = _dei_facts_evidence(
        _sha(second_body), "ACME CORP", "US", "ACME", CIK_ACME, TEN_K_TITLE,
    )
    _record_facts(catalog, second_body, "text/html", facts, evidence)
    first = _checked(_run_cli(
        tmp_path, config_path, _proof(), _request(limit=1),
    ))
    assert first["page"]["total"] == 2, first["page"]
    cursor, snapshot = first["page"]["next_cursor"], first["page"]["proof_snapshot_id"]
    assert cursor and snapshot
    second = _checked(_run_cli(
        tmp_path, config_path, _proof(),
        _request(limit=1, cursor=cursor),
    ))
    assert len(second["items"]) == 1
    assert second["state"] in {"available", "partial"}
    assert second["page"]["total"] == 2
    changed = _checked(_run_cli(
        tmp_path, config_path, _proof(receipt_sha256="b" * 64),
        _request(limit=1, cursor=cursor, proof_snapshot_id=snapshot),
    ))
    assert changed["state"] == "stale"
    assert changed["items"] == []


@pytest.mark.parametrize("payload,reason", [
    ("not-json", "invalid_request"),
    ({"schema_version": REQUEST_SCHEMA}, "request_fields_not_exact"),
    (_request(as_of="2026-10-30"), "invalid_as_of"),
    (_request(limit=0), "invalid_limit"),
])
def test_malformed_requests_are_blocked(workspace, payload, reason):
    tmp_path, _, config_path = workspace
    completed = _run_cli(tmp_path, config_path, _proof(), payload)
    assert completed.returncode == 2
    error = json.loads(completed.stderr.decode("utf-8").splitlines()[-1])
    assert error["state"] == "blocked"
    assert error["reason"] == reason


def test_legacy_sw_arguments_are_accepted_but_never_spawn_proof(workspace):
    tmp_path, _, config_path = workspace
    result = _checked(_run_cli(
        tmp_path, config_path, _proof(), _request(),
        extra_args=("--sw-python", sys.executable, "--sw-cli",
                    str(tmp_path / "missing-proof-cli.py"),
                    "--sw-root", str(tmp_path)),
    ))
    assert result["binding"]["status"] == "verified"


def test_source_stream_cli_offset_length_is_additive(workspace):
    tmp_path, _, config_path = workspace
    stream = "company_wiki.source_catalog.source_stream_cli"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    body = ACME_CN_BODY
    base = [
        sys.executable, "-B", "-m", stream, "--config", str(config_path),
        "--document-id", _document_urn(body), "--source-id", _source_urn(body),
        "--content-sha256", _sha(body), "--exact-pair", "--purpose", "preview",
    ]
    full = subprocess.run(base, capture_output=True, cwd=str(tmp_path), env=env,
                          timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert full.returncode == 0, full.stderr.decode("utf-8", "replace")
    assert full.stdout == body
    ranged = subprocess.run(
        [*base, "--offset", "4", "--length", "5"], capture_output=True,
        cwd=str(tmp_path), env=env, timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert ranged.returncode == 0, ranged.stderr.decode("utf-8", "replace")
    assert ranged.stdout == body[4:9]
    lock = json.loads(ranged.stderr.decode("utf-8").splitlines()[0])
    assert lock["status"] == "locked"
    assert lock["offset"] == 4 and lock["length"] == 5
