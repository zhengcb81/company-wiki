"""Regression tests for FG-44, FG-45a, FG-46a (2026-12-30)."""

from __future__ import annotations

import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from company_wiki.source_catalog import catalog_command
from company_wiki.source_catalog.download_budget import AcquisitionBudgetExceeded
from company_wiki.source_catalog.financial_statements.contracts import (
    AcquisitionLimits,
    STATEMENTS_RESPONSE_SCHEMA_VERSION,
    StatementsRequest,
)
from company_wiki.source_catalog.financial_statements.service import (
    FinancialStatementsService,
    _StatementOutcome,
)
from company_wiki.source_catalog.lock import CatalogOperationLock, operation_lock_status
from company_wiki.source_catalog.narrative_artifact_store import NarrativeArtifactStore
from company_wiki.source_catalog.security_identity import IdentityCandidate, IdentityResult, IdentityStatus


def test_fg44_scoped_narrative_bundle_lock_does_not_block_scoped_ensure(tmp_path: Path) -> None:
    """FG-44: narrative-bundle-activate uses a scoped lock, not the global operation.lock."""
    catalog_dir = tmp_path / ".source_catalog"
    catalog_dir.mkdir(parents=True)
    fake_catalog = SimpleNamespace(database_path=catalog_dir / "catalog.sqlite3")
    store = NarrativeArtifactStore.__new__(NarrativeArtifactStore)
    store._catalog = fake_catalog  # type: ignore[attr-defined]

    with store.operation_lock(
        operation="narrative-bundle-activate",
        scope_key="narrative-bundle-activate",
    ):
        assert operation_lock_status(catalog_dir)["state"] == "absent"
        assert (
            operation_lock_status(catalog_dir, scope_key="narrative-bundle-activate")["state"]
            == "live"
        )
        # Concurrent filing acquisition for a different scope must succeed immediately.
        with CatalogOperationLock(
            catalog_dir,
            operation="ensure",
            scope_key="ensure:300573.SZ",
            wait_timeout_seconds=0.0,
        ):
            assert operation_lock_status(catalog_dir, scope_key="ensure:300573.SZ")["state"] == "live"


def test_fg45a_statements_budget_exceeded_returns_structured_partial_not_fatal() -> None:
    """FG-45a: AcquisitionBudgetExceeded on statement #2 preserves statement #1 as partial."""

    class _FakeRepo:
        def coverage_observation(self, **_kw: Any) -> None:
            return None

        def local_coverage(self, **_kw: Any) -> dict[str, Any]:
            return {"period_ends": [], "period_kinds": {}, "period_starts": {}}

        def query_statement_rows(self, **_kw: Any) -> dict[str, Any]:
            return {"versions": [], "continuation": None, "truncated": False}

    class _FakeProvider:
        def fetch_statement(self, *, statement_type: str, **_kw: Any) -> Any:
            if statement_type == "balance_sheet":
                raise AcquisitionBudgetExceeded("acquisition deadline exceeded")
            return None

    class _FakeCatalog:
        def identify_company(self, query: str, *, market: str) -> IdentityResult:
            return IdentityResult(
                query=query,
                normalized_query=query,
                market_hint=market,
                exchange_hint="SZSE",
                status=IdentityStatus.RESOLVED,
                reason="exact_code_match",
                resolved=IdentityCandidate(
                    canonical_name="兴齐眼药",
                    market="CN",
                    exchange="SZSE",
                    ticker="300573",
                    security_id="CN:SZSE:300573",
                    match_basis="code",
                    matched_value="300573",
                    score=1.0,
                    verified=True,
                    active=True,
                    source_name="test",
                    source_url="https://example.invalid",
                    source_record_id="rec-1",
                    identifiers={},
                ),
                candidates=(),
            )

    svc = FinancialStatementsService.__new__(FinancialStatementsService)
    svc.catalog = _FakeCatalog()  # type: ignore[assignment]
    svc.writer = None
    svc.provider = _FakeProvider()  # type: ignore[assignment]
    svc._providers = {"CN": svc.provider}  # type: ignore[dict-item]
    svc.max_pages = 5
    svc.page_size = 50
    svc._repository = _FakeRepo()  # type: ignore[assignment]
    svc._refs = {}

    orig_handle = FinancialStatementsService._handle_statement

    def _stub_handle(self: Any, **kwargs: Any) -> _StatementOutcome:
        if kwargs["statement_type"] == "income_statement":
            return _StatementOutcome(
                status="complete",
                payload={"statement_type": "income_statement", "status": "complete", "reports": []},
            )
        return orig_handle(self, **kwargs)

    svc._handle_statement = _stub_handle.__get__(svc, FinancialStatementsService)  # type: ignore[method-assign]

    req = StatementsRequest(
        company_query="300573.SZ",
        market="CN",
        statements=("income_statement", "balance_sheet"),
        report_types=("annual",),
        knowledge_mode="current_snapshot",
        as_of_date="2026-12-30",
        intent="fetch_if_missing",
        acquisition_limits=AcquisitionLimits(
            max_bytes=1_000_000,
            timeout_seconds=30.0,
            max_cost_usd="0.00",
        ),
    )
    resp = svc.handle_request(req)
    assert resp["schema_version"] == STATEMENTS_RESPONSE_SCHEMA_VERSION
    assert resp["status"] == "partial"
    by_type = {s["statement_type"]: s for s in resp["statements"]}
    assert by_type["income_statement"]["status"] == "complete"
    assert by_type["balance_sheet"]["status"] == "unavailable"
    assert by_type["balance_sheet"]["error_code"] == "acquisition_budget_exceeded"


def test_fg46a_identify_unsupported_market_returns_structured_not_found(tmp_path: Path) -> None:
    """FG-46a: identify --market NL emits structured IdentityResult instead of argparse exit 2."""
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir(parents=True)
    raw_dir = tmp_path / "companies"
    raw_dir.mkdir()
    cfg = cfg_dir / "source_catalog.yaml"
    cfg.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "catalog_dir": ".source_catalog",
                "reusable_root_kinds": ["company_raw"],
                "roots": [
                    {
                        "root_id": "company_raw",
                        "kind": "company_raw",
                        "path": "companies",
                        "priority": 10,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = catalog_command.execute(
            ["--config", str(cfg), "identify", "--query", "Adyen", "--market", "NL"]
        )
    assert rc == 0
    payload = json.loads(buf.getvalue())
    assert payload["status"] == "missing"
    assert payload["reason"] == "unsupported_market"
    assert payload["market_hint"] == "NL"
    assert payload["resolved"] is None
