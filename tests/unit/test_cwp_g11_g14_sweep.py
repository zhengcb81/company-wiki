"""Regression tests for CWP-G11 (pure-HTML 10-K cover fallback & 40-F/10-KT) and CWP-G14 (per-company lock)."""
from __future__ import annotations

import threading
import time

import pytest

from company_wiki.source_catalog.dayu_fiscal_metadata import sec_period
from company_wiki.source_catalog.lock import (
    CatalogOperationLock,
    CatalogOperationLockedError,
    operation_lock_status,
)
from company_wiki.source_catalog.source_reader import SourceReadError, SourceVersionReader
from helpers.source_fact_fixture import close, evidence, imported, lake


def _pure_html_10k(*, registrant: str = "Acme", year: int = 2017, form: str = "10-K") -> bytes:
    return f"""<html><head><title>FORM {form}</title></head><body>
    <p>UNITED STATES SECURITIES AND EXCHANGE COMMISSION</p>
    <p>FORM {form}</p>
    <p>For the fiscal year ended December 31, {year}</p>
    <p>{registrant}</p>
    <p>(Exact name of registrant as specified in its charter)</p>
    <p>PART I</p>
    <p>ITEM 1. Business. Pure HTML legacy annual report without iXBRL DEI tags.</p>
    </body></html>""".encode("utf-8")


def test_cwp_g11_sec_period_accepts_40f_and_10kt():
    assert sec_period("2025-12-31", "1231", "40-F") == (2025, "FY")
    assert sec_period("2025-12-31", None, "40-F") == (2025, "FY")
    assert sec_period("2025-12-31", "1231", "10-KT") == (2025, "FY")


def test_cwp_g11_pure_html_10k_without_ixbrl_qualifies_via_verified_archive_cover(tmp_path):
    cat = lake(tmp_path)
    try:
        data = _pure_html_10k(registrant="Acme", year=2017, form="10-K")
        url = "https://www.sec.gov/Archives/edgar/data/12345/000001234518000010/acme-20171231.htm"
        ref, _path = imported(cat, data, published="2018-02-20", declared_year=2017, source_url=url)
        facts = {"form_type": "10-K", "fiscal_period": "FY", "provider": "official", "provider_document_id": "p-2017"}
        cat.record_source_facts(ref=ref, facts=facts, evidence=evidence(ref, facts))
        verified = SourceVersionReader(cat).open_version(ref, purpose="filing_reuse")
        assert verified.data == data
    finally:
        close(cat)


def test_cwp_g11_pure_html_10k_wrong_archive_cik_still_blocked(tmp_path):
    cat = lake(tmp_path)
    try:
        data = _pure_html_10k(registrant="Acme", year=2017, form="10-K")
        url = "https://www.sec.gov/Archives/edgar/data/99999/000009999918000010/other-20171231.htm"
        ref, _path = imported(cat, data, published="2018-02-20", declared_year=2017, source_url=url)
        facts = {"form_type": "10-K", "fiscal_period": "FY", "provider": "official", "provider_document_id": "p-bad"}
        cat.record_source_facts(ref=ref, facts=facts, evidence=evidence(ref, facts))
        with pytest.raises(SourceReadError) as exc:
            SourceVersionReader(cat).verify_version(ref, purpose="filing_reuse")
        assert exc.value.reason == "primary_issuer_conflict"
    finally:
        close(cat)


def test_cwp_g14_company_a_lock_does_not_block_company_b_and_global_lock_still_blocks(tmp_path):
    catalog_dir = tmp_path / ".source_catalog"
    held = threading.Event()
    release = threading.Event()
    errors: list[BaseException] = []

    def hold_company_a():
        try:
            with CatalogOperationLock(catalog_dir, operation="canonical_import", scope_key="company:US:AAPL"):
                held.set()
                release.wait(timeout=5.0)
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=hold_company_a)
    thread.start()
    assert held.wait(timeout=3.0)
    try:
        assert operation_lock_status(catalog_dir, scope_key="company:US:AAPL")["state"] == "live"
        assert operation_lock_status(catalog_dir)["state"] == "absent"
        t0 = time.monotonic()
        with CatalogOperationLock(catalog_dir, operation="canonical_import", scope_key="company:CN:688012"):
            assert operation_lock_status(catalog_dir, scope_key="company:CN:688012")["state"] == "live"
        assert time.monotonic() - t0 < 2.0
        with pytest.raises(CatalogOperationLockedError):
            with CatalogOperationLock(catalog_dir, operation="canonical_import", scope_key="company:US:AAPL"):
                pass
    finally:
        release.set()
        thread.join(timeout=5.0)
    assert not errors

    # Global operation lock still serializes scoped writers while held.
    with CatalogOperationLock(catalog_dir, operation="scan"):
        with pytest.raises(CatalogOperationLockedError):
            with CatalogOperationLock(catalog_dir, operation="canonical_import", scope_key="company:CN:688012"):
                pass
