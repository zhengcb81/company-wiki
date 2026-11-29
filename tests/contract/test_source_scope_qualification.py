"""All filing read/reuse paths consume the one source-owner scope qualification."""

from dataclasses import replace

import pytest
from helpers.source_fact_fixture import lake, html, imported, evidence, close
from test_local_request_relevance import request
from company_wiki.source_catalog.acquisition import AcquisitionCoordinator, AdapterRegistry
from company_wiki.source_catalog.acquisition_journal import AcquisitionJournal
from company_wiki.source_catalog.acquisition_service import SourceAcquisitionService, SourceEnsureStatus
from company_wiki.source_catalog.canonical_writer import CanonicalSourceWriter
from company_wiki.source_catalog.source_reader import SourceVersionReader, SourceReadError
from company_wiki.source_catalog.resolver import SourceResolver
from company_wiki.source_catalog.local_inventory import LocalReadBudget, LocalPrepareLimits


def cached(cat, actual):
    data = html(cik="99999") if actual == "wrong_cik" else html(year=2022, end="2022-06-30") if actual == "wrong_year" else html()
    if actual == "wrong_company_binding":
        data = html(cik="99999").replace(b"Acme actual original.", b"Other issuer B actual original.")
    source_url = "https://www.sec.gov/Archives/edgar/data/99999/000009999926000007/original.htm" if actual == "wrong_company_binding" else None
    ref, path = imported(cat, data, published="2026-07-30", declared_year=2026, source_url=source_url)
    facts = {"form_type": "10-K", "fiscal_period": "FY", "provider": "official", "provider_document_id": "p-1"}
    cat.record_source_facts(ref=ref, facts=facts, evidence=evidence(ref, facts))
    return ref, path, data


def offline_service(cat):
    class NoSupplier:
        name = "offline"
        version = "1"

        def discover(self, *_):
            raise AssertionError("local-only request cannot initiate discovery")

        def fetch(self, *_):
            raise AssertionError("local-only request cannot initiate a download")

    supplier = NoSupplier()
    coordinator = AcquisitionCoordinator(
        catalog=cat,
        adapters=AdapterRegistry(supplier, supplier, supplier),
        staging_root=cat.config.catalog_dir / "staging",
    )
    return SourceAcquisitionService(
        coordinator=coordinator,
        writer=CanonicalSourceWriter(cat),
        journal=AcquisitionJournal(cat.config.catalog_dir),
    )


@pytest.mark.parametrize(
    "actual,entry",
    [
        (actual, entry)
        for actual in ("wrong_cik", "wrong_year", "wrong_company_binding")
        for entry in ("open", "verify", "resolver", "ensure", "stage")
        if (actual, entry) != ("wrong_year", "ensure")
    ],
)
def test_false_cached_scope_is_rejected_at_every_filing_reuse_entry(tmp_path, actual, entry):
    cat = lake(tmp_path)
    try:
        empty = SourceResolver(cat).resolve(request()) if entry == "stage" else None
        ref, path, data = cached(cat, actual)
        reader = SourceVersionReader(cat)
        assert reader.query_local(request()).status == "found"
        before = cat.reader.fetchone("SELECT COUNT(*) FROM source_metadata_assertions")[0]
        with pytest.raises(SourceReadError) as error:
            if entry == "open":
                reader.open_version(ref, purpose="filing_reuse")
            elif entry == "verify":
                reader.verify_version(ref, purpose="filing_reuse")
            elif entry == "resolver":
                SourceResolver(cat).resolve(request())
            else:
                service = offline_service(cat)
                if entry == "ensure":
                    service.ensure(request())
                else:
                    from company_wiki.source_catalog.acquisition import AcquisitionResult, AcquisitionStatus, DownloadCandidate
                    candidate = DownloadCandidate("c-1", "official", "p-1", "US", "Acme", "annual", "https://www.sec.gov/Archives/edgar/data/12345/original.htm", "annual_report", "2026-07-30", 2026, form_type="10-K", fiscal_period="FY", security_id="ACME")
                    selection = AcquisitionResult("1.0", AcquisitionStatus.SELECTED, empty, candidate=candidate)
                    service.coordinator.stage_selected(replace(request(), allow_download=True), selection)
        assert error.value.status == "blocked"
        assert error.value.reason == ("primary_scope_conflict" if actual == "wrong_year" else "primary_issuer_conflict")
        assert path.read_bytes() == data
        assert cat.reader.fetchone("SELECT COUNT(*) FROM source_metadata_assertions")[0] == before
    finally:
        close(cat)


def test_ensure_corrects_same_issuer_period_without_reusing_it_for_wrong_year(tmp_path):
    cat = lake(tmp_path)
    try:
        ref, path, data = cached(cat, "wrong_year")
        reader = SourceVersionReader(cat)
        assert reader.describe_version(ref)["fiscal_year"] == 2026
        service = offline_service(cat)

        wrong_year = service.ensure(request())
        assert wrong_year.status == SourceEnsureStatus.MISSING
        assert not wrong_year.resolution.matches
        assert reader.describe_version(ref)["fiscal_year"] == 2022

        actual_year = service.ensure(replace(request(), fiscal_year=2022))
        assert actual_year.status == SourceEnsureStatus.REUSED
        assert [match.source_id for match in actual_year.resolution.matches] == [ref.source_id]
        assert path.read_bytes() == data
    finally:
        close(cat)


@pytest.mark.parametrize("entry", ["reader", "resolver"])
def test_unproven_correct_scope_uses_single_sha_buffer_under_remaining_budget(tmp_path, monkeypatch, entry):
    from pathlib import Path
    cat = lake(tmp_path)
    try:
        ref, path, data = cached(cat, "correct")
        budget = LocalReadBudget(LocalPrepareLimits(max_bytes=ref.byte_size + 2))
        budget.charge(2)
        raw_open = Path.open
        opened = []
        def observe(self, *args, **kwargs):
            if self == path and args and args[0] == "rb":
                opened.append(self)
            return raw_open(self, *args, **kwargs)
        monkeypatch.setattr(Path, "open", observe)
        from company_wiki.source_catalog import dayu_fiscal_metadata
        original_extract = dayu_fiscal_metadata.extract_sec_scope
        parsed = []
        from company_wiki.source_catalog import filing_scope_qualification
        original_identity = filing_scope_qualification.source_issuer_identity
        identities = []
        def identity(*args, **kwargs):
            identities.append(args)
            return original_identity(*args, **kwargs)
        monkeypatch.setattr(filing_scope_qualification, "source_issuer_identity", identity)
        def extract(data):
            parsed.append(data)
            return original_extract(data)
        monkeypatch.setattr(dayu_fiscal_metadata, "extract_sec_scope", extract)
        if entry == "reader":
            SourceVersionReader(cat).verify_version(ref, purpose="filing_reuse", budget=budget)
        else:
            result = SourceResolver(cat, read_budget=budget).resolve(request())
            assert result.matches
        assert len(opened) == len(parsed) == len(identities) == 1 and budget.bytes_read == ref.byte_size + 2
    finally:
        close(cat)


def test_raw_preview_remains_byte_only_for_false_filing_labels(tmp_path):
    cat = lake(tmp_path)
    try:
        ref, path, data = cached(cat, "wrong_cik")
        assert SourceVersionReader(cat).open_version(ref, purpose="source_export").data == data
    finally:
        close(cat)


@pytest.mark.parametrize("entry", ["reader", "resolver", "prepare"])
def test_complete_original_scope_proof_streams_sha_without_master_or_reparse(tmp_path, monkeypatch, entry):
    from pathlib import Path
    from company_wiki.source_catalog.local_reconcile import prepare_local_source
    from company_wiki.source_catalog import filing_scope_qualification, dayu_fiscal_metadata
    cat = lake(tmp_path)
    try:
        ref, path, data = cached(cat, "correct")
        assert prepare_local_source(cat, request())["status"] == "ready"
        def forbidden(*args, **kwargs):
            raise AssertionError("complete scope proof must not reload master or parse again")
        monkeypatch.setattr(filing_scope_qualification, "source_issuer_identity", forbidden)
        from company_wiki.source_catalog import local_reconcile
        monkeypatch.setattr(local_reconcile, "_identity", forbidden)
        monkeypatch.setattr(dayu_fiscal_metadata, "extract_sec_scope", forbidden)
        raw_open = Path.open
        opened = []
        def observe(self, *args, **kwargs):
            if self == path and args and args[0] == "rb":
                opened.append(self)
            return raw_open(self, *args, **kwargs)
        monkeypatch.setattr(Path, "open", observe)
        budget = LocalReadBudget(LocalPrepareLimits(max_bytes=ref.byte_size))
        if entry == "reader":
            SourceVersionReader(cat).verify_version(ref, purpose="filing_reuse", budget=budget)
        elif entry == "resolver":
            assert SourceResolver(cat, read_budget=budget).resolve(request()).matches
        else:
            assert prepare_local_source(
                cat,
                request(),
                limits=LocalPrepareLimits(max_bytes=ref.byte_size),
            )["status"] == "ready"
        assert len(opened) == 1
        if entry != "prepare":
            assert budget.bytes_read == ref.byte_size
    finally:
        close(cat)


@pytest.mark.parametrize("scope", ["unknown", "conflict"])
def test_registered_provenance_cannot_stand_in_for_actual_dei_scope(tmp_path, scope):
    cat = lake(tmp_path)
    try:
        if scope == "unknown":
            data = b"<html><title>FY2026 10-K</title><body>No DEI original facts</body></html>"
        else:
            data = html(cik="99999")
        ref, path = imported(cat, data, published="2026-07-30", declared_year=2026)
        facts = {"form_type": "10-K", "fiscal_period": "FY"}
        cat.record_source_facts(ref=ref, facts=facts, evidence=evidence(ref, facts))
        with pytest.raises(SourceReadError) as error:
            SourceVersionReader(cat).verify_version(ref, purpose="filing_reuse")
        assert error.value.status == "blocked"
        assert error.value.reason == ("fiscal_period_unresolved" if scope == "unknown" else "primary_issuer_conflict")
    finally:
        close(cat)


def test_conflicting_registered_issuer_observations_are_named(tmp_path):
    from company_wiki.source_catalog.assertion_service import source_scope_qualification
    cat = lake(tmp_path)
    try:
        ref, path, data = cached(cat, "correct")
        metadata = SourceVersionReader(cat).describe_version(ref)
        metadata["company_id"] = "99999"
        with pytest.raises(SourceReadError) as error:
            source_scope_qualification(cat, ref, metadata=metadata)
        assert error.value.reason == "primary_issuer_conflict"
    finally:
        close(cat)


@pytest.mark.parametrize("record_id", [None, "another-record"])
def test_incomplete_issuer_record_binding_observes_registered_company_once(tmp_path, monkeypatch, record_id):
    import json
    from company_wiki.source_catalog import filing_scope_qualification, dayu_fiscal_metadata
    from company_wiki.source_catalog.local_reconcile import prepare_local_source
    cat = lake(tmp_path)
    try:
        ref, path, data = cached(cat, "correct")
        assert prepare_local_source(cat, request())["status"] == "ready"
        prior = filing_scope_qualification.get_verified_assertion(cat.reader, ref.source_id, ref.content_sha256, reader="steady")
        proof = json.loads(prior["evidence_json"])["source_fact_evidence"]["entity"]
        proof["issuer_record_id"] = record_id
        cat.record_source_facts(ref=ref, facts={"entity": "Acme"}, evidence={"entity": proof})
        original_identity = filing_scope_qualification.source_issuer_identity
        original_extract = dayu_fiscal_metadata.extract_sec_scope
        calls = []
        def identity(*args, **kwargs):
            calls.append("identity")
            return original_identity(*args, **kwargs)
        def extract(data):
            calls.append("parse")
            return original_extract(data)
        monkeypatch.setattr(filing_scope_qualification, "source_issuer_identity", identity)
        monkeypatch.setattr(dayu_fiscal_metadata, "extract_sec_scope", extract)
        budget = LocalReadBudget(LocalPrepareLimits(max_bytes=ref.byte_size))
        SourceVersionReader(cat).verify_version(ref, purpose="filing_reuse", budget=budget)
        assert calls == ["identity", "parse"] and budget.bytes_read == ref.byte_size
    finally:
        close(cat)


def test_complete_original_company_proof_still_rejects_conflicting_url_provenance(tmp_path, monkeypatch):
    from company_wiki.source_catalog import filing_scope_qualification, dayu_fiscal_metadata
    from company_wiki.source_catalog.local_reconcile import prepare_local_source
    cat = lake(tmp_path)
    try:
        ref, path, data = cached(cat, "correct")
        assert prepare_local_source(cat, request())["status"] == "ready"
        facts = {"source_url": "https://www.sec.gov/Archives/edgar/data/99999/000009999926000007/original.htm"}
        cat.record_source_facts(ref=ref, facts=facts, evidence=evidence(ref, facts))
        def forbidden(*args, **kwargs):
            raise AssertionError("complete company proof must not reload master or parse")
        monkeypatch.setattr(filing_scope_qualification, "source_issuer_identity", forbidden)
        monkeypatch.setattr(dayu_fiscal_metadata, "extract_sec_scope", forbidden)
        with pytest.raises(SourceReadError) as error:
            SourceVersionReader(cat).verify_version(ref, purpose="filing_reuse")
        assert error.value.reason == "primary_issuer_conflict"
    finally:
        close(cat)


def test_real_filing_reader_does_not_load_the_source_fact_writer(tmp_path):
    import json
    from pathlib import Path
    import subprocess
    import sys

    cat = lake(tmp_path)
    try:
        ref, path, data = cached(cat, "correct")
        # Verify the factory's actual source root before starting a new process.
        assert path.read_bytes() == data
    finally:
        close(cat)
    repo = Path(__file__).resolve().parents[2]
    probe = r"""
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
sys.modules["company_wiki.source_catalog.assertion_service"] = None
from company_wiki.source_contract import SourceRef
from company_wiki.source_catalog.models import CatalogConfig, RootSpec
from company_wiki.source_catalog.service import SourceCatalog
from company_wiki.source_catalog.source_reader import SourceVersionReader

root = Path.cwd()
config = CatalogConfig(root, root / "catalog", (RootSpec("company_raw", root / "companies", "company_raw"),))
ref = SourceRef.from_dict(json.load(sys.stdin))
catalog = SourceCatalog(config)
try:
    result = SourceVersionReader(catalog).open_version(ref, purpose="filing_reuse")
    assert hashlib.sha256(result.data).hexdigest() == ref.content_sha256
finally:
    catalog.close()
"""
    completed = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", probe, str(repo / "src")],
        cwd=tmp_path, input=json.dumps(ref.to_dict()), capture_output=True, text=True,
        encoding="utf-8", timeout=30,
    )
    assert completed.returncode == 0, completed.stderr


def test_filing_read_and_resolve_use_only_the_catalog_read_port(tmp_path):
    from types import SimpleNamespace

    cat = lake(tmp_path)
    try:
        ref, path, original = cached(cat, "correct")
        view = SimpleNamespace(
            config=cat.config,
            reader=cat.reader,
            processing_descriptor=cat.processing_descriptor,
            source_location_candidates=cat.source_location_candidates,
            query_filing_candidates=cat.query_filing_candidates,
            verify_reusable_filing=cat.verify_reusable_filing,
        )
        resolution = SourceResolver(view).resolve(request())
        assert resolution.matches[0].content_sha256 == ref.content_sha256
        matched, proof = SourceResolver(view).resolve_for_acquisition(request())
        assert proof is not None and proof.source_ref == ref
        assert matched.matches[0].content_sha256 == ref.content_sha256
        content = SourceVersionReader(view).open_version(ref, purpose="filing_reuse")
        assert content.data == original == path.read_bytes()
    finally:
        close(cat)


def test_local_resolution_does_not_import_the_complete_version_reader(tmp_path):
    import json
    from pathlib import Path
    import subprocess
    import sys

    cat = lake(tmp_path)
    try:
        ref, path, data = cached(cat, "correct")
        assert path.read_bytes() == data
    finally:
        close(cat)
    repo = Path(__file__).resolve().parents[2]
    probe = r"""
import json
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
sys.modules["company_wiki.source_catalog.source_reader"] = None
from company_wiki.source_catalog.models import CatalogConfig, RootSpec
from company_wiki.source_catalog.resolver import SourceResolver
from company_wiki.source_catalog.service import SourceCatalog
from company_wiki.source_catalog.source_request import SourceRequest

root = Path.cwd()
expected = json.load(sys.stdin)
catalog = SourceCatalog(CatalogConfig(root, root / "catalog", (RootSpec("company_raw", root / "companies", "company_raw"),)))
try:
    request = SourceRequest(**expected["request"])
    result = SourceResolver(catalog).resolve(request)
    assert result.matches[0].content_sha256 == expected["sha"]
finally:
    catalog.close()
"""
    payload = {"request": request().to_dict(), "sha": ref.content_sha256}
    completed = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", probe, str(repo / "src")],
        cwd=tmp_path, input=json.dumps(payload), capture_output=True, text=True,
        encoding="utf-8", timeout=30,
    )
    assert completed.returncode == 0, completed.stderr
