"""Actual scope proof controls relevance before ancillary date/cache failures."""
import pytest

from helpers.source_fact_fixture import lake, html, imported, close
from contract.test_local_request_relevance import request
from company_wiki.source_catalog import local_reconcile
from company_wiki.source_catalog.local_reconcile import prepare_local_source


@pytest.mark.parametrize("options", [
    {"year": 2022}, {"period": "Q1", "form": "10-Q"},
])
def test_discovered_unrelated_original_ignores_its_unusable_date(tmp_path, options):
    cat = lake(tmp_path)
    try:
        base = cat.config.roots[0].path / "Acme"
        base.mkdir()
        data = html(**options, end="June 30, 2022", transform="unknown:date-format")
        path = base / "2026-annual.htm"  # A misleading name is only a hint.
        path.write_bytes(data)
        result = prepare_local_source(cat, request())
        assert result["status"] == "not_found" and not result["blocks_download"], result
        assert result["source_ref"] is None and result["download_events"] == 0
        assert path.read_bytes() == data
    finally:
        close(cat)


@pytest.mark.parametrize("body", [
    html(end="June 30, 2026", transform="unknown:date-format"),
    b"<html><body>Unknown filing period and identity.</body></html>",
])
def test_discovered_unresolved_noise_never_matches_and_preserves_diagnostic(tmp_path, body):
    import hashlib

    cat = lake(tmp_path)
    try:
        base = cat.config.roots[0].path / "Acme"
        base.mkdir()
        path = base / "2022-old.htm"  # Wrong label must not manufacture a match.
        path.write_bytes(body)
        for _retry in range(2):
            result = prepare_local_source(cat, request())
            assert result["status"] == "not_found", result
            assert not result["blocks_download"] and result["source_ref"] is None
            assert result["download_events"] == 0
            assert any(
                d.get("reason") == "local_candidate_scope_unresolved"
                and d.get("failure_reason") == "fiscal_period_unresolved"
                and d.get("source_ref", {}).get("content_sha256") == hashlib.sha256(body).hexdigest()
                for d in result["diagnostics"]
            ), result
        assert path.read_bytes() == body
    finally:
        close(cat)


@pytest.mark.parametrize("bad_sidecar", [False, True])
def test_actual_nonrelevance_is_not_reproved_in_same_call(tmp_path, monkeypatch, bad_sidecar):
    cat = lake(tmp_path)
    try:
        options = {} if bad_sidecar else {"end": "June 30, 2022", "transform": "unknown:date-format"}
        ref, path = imported(cat, html(year=2022, **options))
        if bad_sidecar:
            path.with_name("meta.json").write_text("{broken", encoding="utf-8")
        calls = []
        original = local_reconcile._proven_facts
        def observe(catalog, checked, *args, **kwargs):
            if checked.ref.document_id == ref.document_id:
                calls.append(checked.ref.content_sha256)
            return original(catalog, checked, *args, **kwargs)
        monkeypatch.setattr(local_reconcile, "_proven_facts", observe)
        result = prepare_local_source(cat, request())
        assert result["status"] == "not_found" and not result["blocks_download"], result
        assert calls == [ref.content_sha256]
    finally:
        close(cat)


def test_wrong_declared_old_year_does_not_exclude_actual_requested_original(tmp_path):
    cat = lake(tmp_path)
    try:
        ref, path = imported(cat, html(), published="2026-07-30", declared_year=2022)
        result = prepare_local_source(cat, request())
        assert result["status"] == "ready", result
        assert result["source_ref"]["content_sha256"] == ref.content_sha256
        assert result["download_events"] == 0 and path.read_bytes() == html()
    finally:
        close(cat)


def test_real_discovery_completed_write_survives_later_unknown_failure(tmp_path, monkeypatch):
    """A verified match survives a sibling file's unresolved scope noise (R7)."""
    from dataclasses import replace
    from datetime import datetime, timezone
    import hashlib
    cat = lake(tmp_path)
    try:
        folder = cat.config.roots[0].path / "Acme"
        folder.mkdir()
        originals = {"a-good.htm": html(),
                     "z-unknown.htm": b"<html><body>Unresolved actual scope.</body></html>"}
        for name, data in originals.items():
            (folder / name).write_bytes(data)
        observed = []
        owner = local_reconcile.restore_document_facts

        def capture(*args, **kwargs):
            operation = owner(*args, **kwargs)
            observed.append({key: value for key, value in operation.items()
                             if key not in {"source_ref", "verified_locations"}})
            return operation

        monkeypatch.setattr(local_reconcile, "restore_document_facts", capture)
        # Current verified-open eligibility is intentional; no historical
        # availability is invented when this permanent test runs on a new day.
        requested = replace(request(), mode="latest_as_of", fiscal_year=None,
                            fiscal_period=None, form_type=None,
                            as_of_date=datetime.now(timezone.utc).date().isoformat())
        result = prepare_local_source(cat, requested)
        assert result["status"] == "ready" and not result["blocks_download"], result
        assert result["source_ref"]["content_sha256"] == hashlib.sha256(originals["a-good.htm"]).hexdigest()
        completed = [row for row in observed if row["status"] in {"recorded", "restored"}]
        assert completed and cat.reader.fetchone("SELECT COUNT(*) FROM source_metadata_assertions")[0] >= 1
        assert all(row in result["operations"] for row in completed), result
        assert any(
            d.get("reason") == "local_candidate_scope_unresolved"
            and d.get("failure_reason") == "fiscal_period_unresolved"
            and d.get("source_ref", {}).get("content_sha256")
            == hashlib.sha256(originals["z-unknown.htm"]).hexdigest()
            for d in result["diagnostics"]
        ), result
        assert result["download_events"] == 0
        for name, data in originals.items():
            assert (folder / name).read_bytes() == data
    finally:
        close(cat)


def test_latest_discovery_keeps_each_originals_issuer_proof_local(tmp_path, monkeypatch):
    from dataclasses import replace
    from datetime import datetime, timezone
    import hashlib

    from company_wiki.source_catalog.canonical_scope import SourceScope
    from company_wiki.source_catalog.source_reader import SourceReadError

    cat = lake(tmp_path)
    try:
        folder = cat.config.roots[0].path / "Acme"
        folder.mkdir()
        candidates = {
            "a-peer.htm": ("OTHER", "67890", html(cik="67890")),
            "b-requested.htm": ("ACME", "12345", html()),
        }
        source_scopes = {}
        for name, (ticker, cik, data) in candidates.items():
            (folder / name).write_bytes(data)
            source_scopes[hashlib.sha256(data).hexdigest()] = SourceScope(
                {"entity": "Acme", "market": "US", "security_id": ticker,
                 "document_kind": "annual_report"},
                {"entity": {"primary_cik": cik, "issuer_record_id": cik}},
                "source-facts-partial",
            )

        def missing_search_identity(*args):
            raise SourceReadError("blocked", "verified_issuer_unavailable")

        # Model already-held per-source issuer facts. Keep original registration,
        # DEI parsing, assertion writing and the final reader in production code.
        monkeypatch.setattr(local_reconcile, "_identity", missing_search_identity)
        monkeypatch.setattr(local_reconcile, "qualified_source_scope",
                            lambda catalog, ref, document, **options: source_scopes[ref.content_sha256])
        requested = replace(request(), mode="latest_as_of", fiscal_year=None, fiscal_period=None,
                            as_of_date=datetime.now(timezone.utc).date().isoformat())
        result = prepare_local_source(cat, requested)

        assert result["status"] == "ready", result
        assert result["source_ref"]["content_sha256"] == hashlib.sha256(candidates["b-requested.htm"][2]).hexdigest()
        assert result["download_events"] == 0
        for name, (_, _, data) in candidates.items():
            assert (folder / name).read_bytes() == data
    finally:
        close(cat)


@pytest.mark.parametrize("form", ["40-F", "10-KT", "6-K", "8-K"])
def test_sec_original_issuer_proof_is_not_optional_for_other_forms(tmp_path, form):
    from dataclasses import replace

    from helpers.source_fact_fixture import evidence

    cat = lake(tmp_path)
    try:
        periodic = form in {"40-F", "10-KT"}
        original = html(form=form, cik="54321")
        ref, path = imported(cat, original, published="2026-07-30",
                             declared_year=2026 if periodic else None, document_kind="regulatory_filing")
        facts = {"form_type": form}
        if periodic:
            facts["fiscal_period"] = "FY"
        cat.record_source_facts(ref=ref, facts=facts, evidence=evidence(ref, facts))
        requested = replace(
            request(), document_kind="regulatory_filing", form_type=form,
            fiscal_year=2026 if periodic else None, fiscal_period="FY" if periodic else None,
        )
        result = prepare_local_source(cat, requested)
        assert result["status"] == "blocked" and result["blocks_download"], result
        reasons = {result["reason"], *(d["reason"] for d in result["diagnostics"])}
        assert "primary_issuer_conflict" in reasons, result
        assert result["download_events"] == 0 and path.read_bytes() == original
    finally:
        close(cat)


@pytest.mark.parametrize("form", ["6-K", "8-K"])
@pytest.mark.parametrize("raw_cik", [True, False])
def test_nonperiodic_sec_original_can_reuse_verified_form_without_fiscal_fields(tmp_path, form, raw_cik):
    from dataclasses import replace

    from helpers.source_fact_fixture import evidence

    cat = lake(tmp_path)
    try:
        issuer = '<ix:nonNumeric name="dei:EntityCentralIndexKey">12345</ix:nonNumeric>' if raw_cik else ""
        original = (
            f'<html><body><ix:nonNumeric name="dei:DocumentType">{form}</ix:nonNumeric>'
            f'{issuer}<p>Issuer operational update.</p></body></html>'
        ).encode()
        ref, path = imported(cat, original, published="2026-07-30", document_kind="regulatory_filing")
        facts = {"form_type": form}
        cat.record_source_facts(ref=ref, facts=facts, evidence=evidence(ref, facts))
        requested = replace(request(), document_kind="regulatory_filing", form_type=form,
                            fiscal_year=None, fiscal_period=None)
        result = prepare_local_source(cat, requested)
        if raw_cik:
            assert result["status"] == "ready", result
            assert result["source_ref"]["content_sha256"] == ref.content_sha256
        else:
            # A local import declaration can express a source URL, but does
            # not attest that the original was transferred from that URL.
            assert result["status"] == "blocked" and result["blocks_download"], result
        assert result["download_events"] == 0 and path.read_bytes() == original
    finally:
        close(cat)


def test_sec_generic_request_can_find_current_form_from_original_without_fiscal_fields(tmp_path):
    from dataclasses import replace

    cat = lake(tmp_path)
    try:
        original = (
            b'<html><body><ix:nonNumeric name="dei:DocumentType">8-K</ix:nonNumeric>'
            b'<ix:nonNumeric name="dei:EntityCentralIndexKey">12345</ix:nonNumeric>'
            b'<p>Company update.</p></body></html>'
        )
        ref, path = imported(cat, original, published="2026-07-30", document_kind="regulatory_filing")
        requested = replace(request(), document_kind="regulatory_filing",
                            form_type=None, fiscal_year=None, fiscal_period=None)
        result = prepare_local_source(cat, requested)
        assert result["status"] == "ready", result
        assert result["source_ref"]["content_sha256"] == ref.content_sha256
        assert result["download_events"] == 0 and path.read_bytes() == original
    finally:
        close(cat)


@pytest.mark.parametrize("registrant,title,context,source_url,ready", [
    ("Acme", "Form 6-K", "", None, True),
    ("Acme", "Issuer current disclosure", "", None, True),
    ("Other Issuer", "Form 6-K", "", None, False),
    ("Acme", "Form 6-K", "<h2>Exhibit 99.1</h2>", None, False),
    ("Acme", "Form 6-K", "<h2>Exhibit: template</h2>", None, False),
    ("Acme", "Form 6-K", "", "https://www.sec.gov/Archives/edgar/data/12345/anything", False),
])
def test_sec_current_report_can_use_its_native_cover_registrant(
    tmp_path, registrant, title, context, source_url, ready,
):
    from dataclasses import replace

    from helpers.source_fact_fixture import evidence

    cat = lake(tmp_path)
    try:
        original = (
            f'<html><head><title>{title}</title></head><body><h2>FORM 6-K</h2>'
            f'<p>REPORT OF FOREIGN PRIVATE ISSUER</p>{context}'
            f'<p><strong>{registrant}</strong></p>'
            '<p>(Translation of registrant\'s name into English)</p>'
            '</body></html>'
        ).encode()
        ref, path = imported(cat, original, published="2026-07-30",
                             document_kind="regulatory_filing", source_url=source_url)
        facts = {"form_type": "6-K"}
        cat.record_source_facts(ref=ref, facts=facts, evidence=evidence(ref, facts))
        requested = replace(request(), document_kind="regulatory_filing", form_type="6-K",
                            fiscal_year=None, fiscal_period=None)
        result = prepare_local_source(cat, requested)
        if ready:
            assert result["status"] == "ready" and result["source_ref"]["content_sha256"] == ref.content_sha256
        else:
            assert result["status"] == "blocked" and result["blocks_download"]
        assert result["download_events"] == 0 and path.read_bytes() == original
    finally:
        close(cat)


@pytest.mark.parametrize("form", ["40-F", "10-KT"])
def test_annual_sec_forms_with_intrinsic_dei_can_fill_fiscal_scope(tmp_path, form):
    from dataclasses import replace

    cat = lake(tmp_path)
    try:
        original = html(form=form)
        ref, path = imported(cat, original, published="2026-07-30", document_kind="annual_report")
        result = prepare_local_source(cat, replace(request(), form_type=form))
        assert result["status"] == "ready", result
        assert result["source_ref"]["content_sha256"] == ref.content_sha256
        assert result["download_events"] == 0 and path.read_bytes() == original
    finally:
        close(cat)


@pytest.mark.parametrize("ticker_reissued", [False, True])
def test_verified_archived_sec_issuer_can_qualify_historical_local_filing(tmp_path, ticker_reissued):
    from dataclasses import replace

    from company_wiki.source_catalog.filing_scope_qualification import SourceScopeQualification, source_issuer_identity
    from company_wiki.source_catalog.security_identity import SecurityMasterStore
    from company_wiki.source_contract import SourceReadError

    cat = lake(tmp_path)
    try:
        master = SecurityMasterStore(cat.config.catalog_dir / "security_master")
        current, = master.load(markets=("US",)).records
        historical = replace(current, active=False)
        successor = replace(current, canonical_name="Different issuer", aliases=(),
                            security_id="ACME-NEW", source_record_id="54321", identifiers={"cik": "54321"})
        rows = (historical, successor) if ticker_reissued else (historical,)
        master.write_market("US", rows, retrieved_at="2026-10-09T00:00:00Z", sources=("sec",))

        historical_request = replace(request(), fiscal_year=2022)
        identified = source_issuer_identity(cat, historical_request, None)
        assert not identified.active
        assert identified.identifiers["cik"] == "12345"
        assert identified.canonical_name == historical.canonical_name

        original = html(year=2022, end="2022-06-30")
        ref, path = imported(
            cat, original, published="2022-07-30", declared_year=2022,
            source_url="https://www.sec.gov/Archives/edgar/data/12345/000001234522000007/original.htm",
        )
        result = prepare_local_source(cat, historical_request)
        assert result["status"] == "ready", result
        assert {"reason": "inactive_issuer"} in result["diagnostics"]
        assert result["source_ref"]["content_sha256"] == ref.content_sha256
        assert result["download_events"] == 0 and path.read_bytes() == original

        check = SourceScopeQualification(
            ref=ref, identity=identified, expected={"fiscal_year": 2022, "form_type": "10-K"},
            document_kind="annual_report", primary=None,
        )
        assert check.verify(original)["cik"] == "12345"
        with pytest.raises(SourceReadError, match="primary_issuer_conflict"):
            check.verify(html(year=2022, end="2022-06-30", cik="54321"))
    finally:
        cat.close()


def test_shared_sec_ticker_and_alias_without_unique_issuer_still_conflict(tmp_path):
    from dataclasses import replace

    from company_wiki.source_catalog.filing_scope_qualification import source_issuer_identity
    from company_wiki.source_catalog.security_identity import SecurityMasterStore
    from company_wiki.source_contract import SourceReadError

    cat = lake(tmp_path)
    try:
        master = SecurityMasterStore(cat.config.catalog_dir / "security_master")
        current, = master.load(markets=("US",)).records
        other = replace(current, canonical_name="Different issuer", aliases=(current.canonical_name,),
                        security_id="ACME-NEW", source_record_id="54321", identifiers={"cik": "54321"})
        master.write_market("US", (replace(current, active=False), other),
                            retrieved_at="2026-10-09T00:00:00Z", sources=("sec",))
        with pytest.raises(SourceReadError):
            source_issuer_identity(cat, replace(request(), fiscal_year=2022), None)
    finally:
        cat.close()
