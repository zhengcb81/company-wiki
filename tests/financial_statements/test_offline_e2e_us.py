"""Offline US end-to-end: SEC companyfacts fixture through the real CLI.

One frozen companyfacts document (income/balance/cash concepts, two fiscal
years) served through the fixture transport for the SEC URL: acquire commits
one original and publishes annual versions for all three statements; a second
point-in-time reuse read is served with zero HTTP; a single-period slice read
returns the exact values with resolvable ``/facts/...`` pointers.
"""

from __future__ import annotations

from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from company_wiki.source_catalog.models import CatalogConfig, RootSpec
from company_wiki.source_catalog.security_identity import (
    SecurityMasterStore,
    SecurityRecord,
)
from company_wiki.source_catalog.service import SourceCatalog

REPO_ROOT = Path(__file__).resolve().parents[2]

SEC_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK0000789019.json"


def _fact(end, val, *, start=None, accn="0001193125-26-323660", filed="2026-07-29"):
    fact = {"end": end, "val": val, "accn": accn, "fy": 2026, "fp": "FY",
            "form": "10-K", "filed": filed}
    if start is not None:
        fact["start"] = start
    return fact


COMPANYFACTS = {
    "cik": 789019,
    "entityName": "MICROSOFT CORP",
    "facts": {"us-gaap": {
        "RevenueFromContractWithCustomerExcludingAssessedTax": {
            "label": "Revenue from contracts with customers",
            "units": {"USD": [
                _fact("2026-06-30", 331839000000, start="2025-07-01"),
                _fact("2025-06-30", 281724000000, start="2024-07-01"),
            ]},
        },
        "NetIncomeLoss": {
            "label": "Net income",
            "units": {"USD": [
                _fact("2026-06-30", 133749000000, start="2025-07-01"),
                _fact("2025-06-30", 101832000000, start="2024-07-01"),
            ]},
        },
        "EarningsPerShareBasic": {
            "label": "Earnings per share basic",
            "units": {"USD/shares": [
                _fact("2026-06-30", 18, start="2025-07-01"),
                _fact("2025-06-30", 13.64, start="2024-07-01"),
            ]},
        },
        "Assets": {
            "label": "Assets",
            "units": {"USD": [
                _fact("2026-06-30", 758376000000),
                _fact("2025-06-30", 619008000000),
            ]},
        },
        "Liabilities": {
            "label": "Liabilities",
            "units": {"USD": [
                _fact("2026-06-30", 315989000000),
                _fact("2025-06-30", 243686000000),
            ]},
        },
        "StockholdersEquity": {
            "label": "Stockholders equity",
            "units": {"USD": [
                _fact("2026-06-30", 442387000000),
                _fact("2025-06-30", 375322000000),
            ]},
        },
        "NetCashProvidedByUsedInOperatingActivities": {
            "label": "Operating cash flow",
            "units": {"USD": [
                _fact("2026-06-30", 182935000000, start="2025-07-01"),
                _fact("2025-06-30", 136162000000, start="2024-07-01"),
            ]},
        },
    }},
}

REQUEST = {
    "schema_version": "financial-statements-request/1",
    "company_query": "MSFT",
    "market": "US",
    "statements": ["income_statement", "balance_sheet", "cash_flow"],
    "report_types": ["annual"],
    "all_history": True,
    "knowledge_mode": "point_in_time",
    # The capture date: a point-in-time read dated before today would (by
    # design) skip the fetch, since fresh values cannot prove past knowledge.
    "as_of_date": datetime.now(timezone.utc).date().isoformat(),
    "intent": "fetch_if_missing",
    "acquisition_limits": {
        "max_bytes": 8000000, "timeout_seconds": 120, "max_cost_usd": "0.00",
    },
}


@pytest.fixture()
def fixture_root(tmp_path: Path) -> Path:
    root = tmp_path / "fixtures"
    root.mkdir()
    raw = json.dumps(COMPANYFACTS, ensure_ascii=False).encode("utf-8")
    name = "CIK0000789019-companyfacts.json.gz"
    (root / name).write_bytes(gzip.compress(raw, 9))
    (root / "manifest.json").write_text(json.dumps({
        "fixtures": [{"url": SEC_URL, "file": name}]
    }, indent=1), encoding="utf-8")
    return root


@pytest.fixture()
def wiki_root(tmp_path: Path) -> Path:
    project = tmp_path / "wiki"
    companies = project / "companies"
    companies.mkdir(parents=True)
    config = CatalogConfig(
        project_root=project,
        catalog_dir=project / ".source_catalog",
        roots=(RootSpec("company_raw", companies, "company_raw", priority=10),),
    )
    with closing(SourceCatalog(config)) as catalog:
        catalog.scan()
    SecurityMasterStore(config.catalog_dir / "security_master").write_market(
        "US",
        (
            SecurityRecord(
                canonical_name="MICROSOFT CORP", market="US", exchange="NASDAQ",
                ticker="MSFT", security_id="MSFT", aliases=("Microsoft",),
                active=True, source_name="sec_nasdaq",
                source_url="https://www.sec.gov/files/company_tickers.json",
                source_record_id="0000789019", identifiers={"cik": "0000789019"},
            ),
        ),
        retrieved_at="2026-11-10T07:24:01Z",
        sources=("sec_nasdaq",),
    )
    (project / "config").mkdir(exist_ok=True)
    (project / "config" / "source_catalog.yaml").write_text(
        "schema_version: '1.0'\n"
        "catalog_dir: '${PROJECT_ROOT}/.source_catalog'\n"
        "roots:\n"
        "  - root_id: company_raw\n"
        "    kind: company_raw\n"
        "    path: companies\n",
        encoding="utf-8",
    )
    return project


def _run(wiki_root: Path, fixture_root: Path, request: dict) -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    command = [
        sys.executable, "-m",
        "company_wiki.source_catalog.financial_statements.cli",
        "--wiki-root", str(wiki_root), "--fixture-root", str(fixture_root),
    ]
    proc = subprocess.run(
        command, input=json.dumps(request, ensure_ascii=False).encode("utf-8"),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        cwd=str(REPO_ROOT), env=env, timeout=180,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    return json.loads(proc.stdout.decode("utf-8"))


def test_acquire_then_zero_http_reuse_and_slice(wiki_root, fixture_root):
    acquired = _run(wiki_root, fixture_root, REQUEST)
    assert acquired["company_identity"]["security_id"] == "MSFT"
    assert acquired["company_identity"]["market"] == "US"
    assert acquired["status"] == "complete"
    assert len(acquired["statements"]) == 3
    for statement in acquired["statements"]:
        assert statement["status"] == "complete", statement
        assert statement["provider"] == "sec_edgar_xbrl"
        assert statement["point_in_time_quality"] == "pit_verified"
        assert statement["coverage"]["terminal_reason"] == "end_of_data"
        assert statement["coverage"]["observed_periods"] == 2
    income = next(
        s for s in acquired["statements"]
        if s["statement_type"] == "income_statement"
    )
    fy2026 = next(r for r in income["reports"] if r["period_end"] == "2026-06-30")
    assert fy2026["period_kind"] == "annual"
    assert fy2026["currency"] == "USD"
    assert fy2026["period_start"] == "2025-07-01"
    revenue = fy2026["rows"][0]
    assert revenue["provider_field"] == "RevenueFromContractWithCustomerExcludingAssessedTax"
    assert revenue["value_decimal"] == "331839000000"
    assert revenue["json_pointer"].startswith("/facts/us-gaap/RevenueFromContractWithCustomerExcludingAssessedTax/units/USD/")
    assert fy2026["source_ref"]["content_sha256"] == hashlib.sha256(
        json.dumps(COMPANYFACTS, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    assert fy2026["source_locator"] == "/facts/us-gaap"
    sidecars = list((wiki_root / "companies").rglob("*.source.json"))
    assert len(sidecars) == 1
    sidecar = json.loads(sidecars[0].read_text(encoding="utf-8"))
    assert sidecar["provider"] == "sec_edgar_xbrl"
    assert sidecar["publisher"] == "SEC EDGAR"
    assert (
        sidecar["provider_document_id"]
        == "sec_edgar_xbrl:0000789019:companyfacts:page1"
    )
    assert sidecar["source_title"] == "SEC EDGAR companyfacts 0000789019 page 1"
    assert sidecar["candidate"]["title"] == "SEC EDGAR companyfacts 0000789019 page 1"
    eps = next(
        row for row in fy2026["rows"]
        if row["provider_field"] == "EarningsPerShareBasic"
    )
    assert eps["value_decimal"] == "18"
    assert eps["unit"] == "USD/share" and eps["scale"] == 1

    # Zero-HTTP reuse: same read served locally.
    reuse = _run(wiki_root, fixture_root, REQUEST)
    assert reuse["status"] == "complete"
    assert reuse["usage"]["http_requests"] == 0
    before = next(
        r for r in next(
            s for s in reuse["statements"] if s["statement_type"] == "income_statement"
        )["reports"] if r["period_end"] == "2026-06-30"
    )
    assert before["rows"][0]["value_decimal"] == "331839000000"

    # Slice: one period, same values, same SourceRef identity.
    slice_request = dict(REQUEST)
    slice_request.pop("all_history")
    slice_request["period_end_from"] = "2026-06-30"
    slice_request["period_end_to"] = "2026-06-30"
    sliced = _run(wiki_root, fixture_root, slice_request)
    assert sliced["status"] == "complete"
    for statement in sliced["statements"]:
        assert statement["coverage"]["observed_periods"] == 1
        assert len(statement["reports"]) == 1
        assert statement["reports"][0]["period_end"] == "2026-06-30"
        assert statement["reports"][0]["source_ref"]["content_sha256"] == (
            fy2026["source_ref"]["content_sha256"]
        )


def test_genb_shape_document_without_annual_facts_is_not_found(tmp_path):
    """A document with only 10-Q facts names the gap instead of publishing."""
    project = tmp_path / "wiki"
    companies = project / "companies"
    companies.mkdir(parents=True)
    config = CatalogConfig(
        project_root=project,
        catalog_dir=project / ".source_catalog",
        roots=(RootSpec("company_raw", companies, "company_raw", priority=10),),
    )
    with closing(SourceCatalog(config)) as catalog:
        catalog.scan()
    SecurityMasterStore(config.catalog_dir / "security_master").write_market(
        "US",
        (
            SecurityRecord(
                canonical_name="Generate Biomedicines, Inc.", market="US",
                exchange="NASDAQ", ticker="GENB", security_id="GENB",
                aliases=(), active=True, source_name="sec_nasdaq",
                source_url="https://www.sec.gov/files/company_tickers.json",
                source_record_id="0002100782", identifiers={"cik": "0002100782"},
            ),
        ),
        retrieved_at="2026-11-10T07:24:01Z",
        sources=("sec_nasdaq",),
    )
    (project / "config").mkdir(exist_ok=True)
    (project / "config" / "source_catalog.yaml").write_text(
        "schema_version: '1.0'\n"
        "catalog_dir: '${PROJECT_ROOT}/.source_catalog'\n"
        "roots:\n"
        "  - root_id: company_raw\n"
        "    kind: company_raw\n"
        "    path: companies\n",
        encoding="utf-8",
    )
    quarterly_only = {"cik": 2100782, "entityName": "Generate Biomedicines, Inc.",
                      "facts": {"us-gaap": {"Assets": {"label": "Assets", "units": {"USD": [
                          {"end": "2026-09-30", "val": 1, "accn": "q", "fy": 2026,
                           "fp": "Q3", "form": "10-Q", "filed": "2026-11-12"},
                      ]}}}}}
    fixture = tmp_path / "fixtures"
    fixture.mkdir()
    raw = json.dumps(quarterly_only).encode("utf-8")
    (fixture / "genb.json.gz").write_bytes(gzip.compress(raw, 9))
    (fixture / "manifest.json").write_text(json.dumps({
        "fixtures": [{
            "url": "https://data.sec.gov/api/xbrl/companyfacts/CIK0002100782.json",
            "file": "genb.json.gz",
        }]
    }), encoding="utf-8")
    request = dict(REQUEST, company_query="GENB")
    response = _run(project, fixture, request)
    assert response["status"] == "not_found"
    for statement in response["statements"]:
        assert statement["status"] == "not_found"
        assert statement["coverage"]["terminal_reason"] == "no_data"
