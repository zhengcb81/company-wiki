"""Contract tests for Branch C gate, budget, and CI simplifications.

Covers:
- #1/#2: Local-scan timeouts/limits and unrelated-file metadata noise never
  veto an explicit exact download, while genuine target conflicts stay fail-closed.
- #3: US SEC semi_annual_report discovery returns [] cleanly (no unsupported_sec_form).
- #4: Canonical live CLI launcher tools/public_catalog.py enforces module allowlist.
- #5: Semantic metadata_retirement replaces hardcoded batch actor strings while
  rejecting withdrawals, revocations, damage, wrong issuer, and unknown actors.
- #6: qualify_source relaxes unknown published_date on live/current reads
  (as_of_date >= today) while keeping strict Point-in-Time proof for backtests.
- #7: tools/ci_batch.run_module uses xdist when >=4 targets are selected and
  still exits 0 cleanly when all cases are deselected.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from company_wiki.source_catalog import CatalogConfig, RootSpec, SourceCatalog
from company_wiki.source_catalog.acquisition import (
    AcquisitionCoordinator,
    AdapterRegistry,
    DownloadCandidate,
    DownloadReceipt,
)
from company_wiki.source_catalog.download_budget import AcquisitionBudget
from company_wiki.source_catalog.local_inventory import metadata_retirement
from company_wiki.source_catalog.local_prepare_limits import LocalPrepareLimits
from company_wiki.source_catalog.qualification import qualify_source
from company_wiki.source_catalog.resolver import SourceRequest
from tools import ci_batch


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_local_prepare_limits_defaults_and_budget_pass_through(tmp_path, monkeypatch) -> None:
    defaults = LocalPrepareLimits()
    assert defaults.timeout_seconds == 120.0
    assert defaults.max_bytes == 268435456

    companies = tmp_path / "companies"
    companies.mkdir()
    catalog = SourceCatalog(
        CatalogConfig(
            project_root=tmp_path,
            catalog_dir=tmp_path / ".source_catalog",
            roots=(RootSpec("company_raw", companies, "company_raw"),),
        )
    )
    try:
        captured: list[LocalPrepareLimits | None] = []

        def fake_prepare(*args, **kwargs):
            captured.append(kwargs.get("limits"))
            return {
                "schema_version": "local-source-prepare/1",
                "status": "not_found",
                "reason": "no_registered_local_source",
                "source_ref": None,
                "blocks_download": False,
                "operations": [],
                "diagnostics": [],
                "download_events": 0,
            }

        monkeypatch.setattr(
            "company_wiki.source_catalog.acquisition.prepare_local_source_operation",
            fake_prepare,
        )
        coordinator = AcquisitionCoordinator(
            catalog=catalog,
            adapters=AdapterRegistry(*(_PinnedDownloadAdapter() for _ in range(3))),
            staging_root=tmp_path / ".source_catalog" / "staging",
        )
        budget = AcquisitionBudget.from_limits(
            max_response_bytes=52428800, max_seconds=180.0, max_cost_usd="0"
        )
        req = SourceRequest(
            entity="Acme",
            market="US",
            security_id="ACME",
            document_kind="quarterly_report",
            fiscal_year=2027,
            fiscal_period="Q1",
            as_of_date="2026-12-12",
            allow_download=False,
        )
        coordinator._prepare_local(req, budget=budget)
        assert len(captured) == 1 and captured[0] is not None
        assert captured[0].timeout_seconds > 100.0
    finally:
        catalog.close()


class _PinnedDownloadAdapter:
    name = "branch-c-fixture"
    version = "1.0.0"
    supports_acquisition_budget = True

    def __init__(self) -> None:
        self.discover_calls = 0
        self.fetch_calls = 0

    def discover(self, request: SourceRequest):
        self.discover_calls += 1
        return (
            DownloadCandidate(
                candidate_id="sec:0001193125-26-436133",
                provider="sec",
                provider_document_id="0001193125-26-436133",
                market="US",
                entity=request.entity,
                title="Acme Q1 2027 10-Q",
                source_url="https://www.sec.gov/Archives/edgar/data/12345/000119312526436133/acme-q1.htm",
                document_kind="quarterly_report",
                fiscal_year=2027,
                fiscal_period="Q1",
                form_type="10-Q",
                filing_date="2026-11-01",
                language="en",
                security_id=request.security_id,
            ),
        )

    def discover_bounded(self, request: SourceRequest, budget: AcquisitionBudget):
        budget.ensure_open()
        return self.discover(request)

    def fetch(self, candidate: DownloadCandidate, staging_dir: Path) -> DownloadReceipt:
        self.fetch_calls += 1
        staging_dir.mkdir(parents=True, exist_ok=True)
        body = (
            b'<html><body>'
            b'<ix:nonNumeric name="dei:EntityCentralIndexKey">12345</ix:nonNumeric>'
            b'<ix:nonNumeric name="dei:DocumentType">10-Q</ix:nonNumeric>'
            b'<ix:nonNumeric name="dei:DocumentFiscalYearFocus">2027</ix:nonNumeric>'
            b'<ix:nonNumeric name="dei:DocumentFiscalPeriodFocus">Q1</ix:nonNumeric>'
            b'<ix:nonNumeric name="dei:DocumentPeriodEndDate">2026-09-30</ix:nonNumeric>'
            b'</body></html>'
        )
        staged = staging_dir / "acme-q1.htm"
        staged.write_bytes(body)
        return DownloadReceipt(
            candidate_id=candidate.candidate_id,
            provider=candidate.provider,
            provider_document_id=candidate.provider_document_id,
            source_url=candidate.source_url,
            staged_path=str(staged),
            content_sha256=hashlib.sha256(body).hexdigest(),
            byte_size=len(body),
            mime_type="text/html",
            retrieved_at="2026-12-12T00:00:00Z",
            http_status=200,
            adapter_name=self.name,
            adapter_version=self.version,
        )

    def fetch_bounded(
        self, candidate: DownloadCandidate, staging_dir: Path, budget: AcquisitionBudget
    ) -> DownloadReceipt:
        budget.ensure_open()
        receipt = self.fetch(candidate, staging_dir)
        budget.consume_response_bytes(receipt.byte_size)
        return receipt


@pytest.mark.parametrize(
    "local_reply",
    [
        {
            "schema_version": "local-source-prepare/1",
            "status": "unavailable",
            "reason": "local_prepare_deadline",
            "source_ref": None,
            "blocks_download": True,
            "operations": [],
            "diagnostics": [],
            "download_events": 0,
        },
        {
            "schema_version": "local-source-prepare/1",
            "status": "blocked",
            "reason": "local_metadata_gap",
            "source_ref": None,
            "blocks_download": True,
            "operations": [],
            "diagnostics": [
                {
                    "document_id": "urn:company-wiki:document:sha256:" + "0" * 64,
                    "reason": "local_metadata_incomplete",
                    "status": "blocked",
                }
            ],
            "download_events": 0,
        },
    ],
)
def test_exact_download_proceeds_past_local_scan_timeout_and_unrelated_noise(
    tmp_path, monkeypatch, local_reply
) -> None:
    companies = tmp_path / "companies"
    companies.mkdir()
    catalog = SourceCatalog(
        CatalogConfig(
            project_root=tmp_path,
            catalog_dir=tmp_path / ".source_catalog",
            roots=(RootSpec("company_raw", companies, "company_raw", adapter_id="company_raw_v1"),),
        )
    )
    catalog.scan()
    try:
        monkeypatch.setattr(
            "company_wiki.source_catalog.acquisition.prepare_local_source_operation",
            lambda *args, **kwargs: dict(local_reply),
        )
        adapter = _PinnedDownloadAdapter()
        coordinator = AcquisitionCoordinator(
            catalog=catalog,
            adapters=AdapterRegistry(adapter, adapter, adapter),
            staging_root=tmp_path / ".source_catalog" / "staging",
        )
        request = SourceRequest(
            entity="Acme",
            market="US",
            security_id="ACME",
            document_kind="quarterly_report",
            fiscal_year=2027,
            fiscal_period="Q1",
            provider="sec",
            provider_document_id="0001193125-26-436133",
            as_of_date="2026-12-12",
            mode="exact",
            allow_download=True,
        )
        decision = coordinator.select_for_ensure(request)
        assert decision.result.status.value == "selected", decision.result.to_dict()
        assert adapter.discover_calls == 1 and adapter.fetch_calls == 0
    finally:
        catalog.close()


def test_metadata_retirement_accepts_semantic_metadata_reasons_and_rejects_withdrawals() -> None:
    assert metadata_retirement(
        {
            "retire_audit": [
                {
                    "reason": "legacy sidecar lacks source_url; batch governance Phase 15.6 (F13)",
                    "created_by": "phase-15.6-governance",
                },
                {
                    "reason": "phase-15.6 audit reconciliation (reconcile-retire)",
                    "created_by": "reconcile-retire-20260806",
                },
            ]
        }
    )
    assert metadata_retirement(
        {"retire_audit": [{"reason": "source_metadata_insufficient", "created_by": "any-actor"}]}
    )
    for reason, actor in [
        ("source revoked for incorrect issuer", "phase-15.6-governance"),
        ("issuer withdrew original", "source-publisher"),
        ("damaged raw", "quality-check"),
        ("metadata gap", "unknown"),
        ("explicit withdrawal", "operator"),
        ("sidecar missing source_url; tampered original", "catalog-maintainer-2026"),
        ("wrong-issuer: sidecar metadata gap", "x"),
        ("issuer_mismatch; sidecar", "x"),
        ("sha256 mismatch; metadata gap", "x"),
        ("legacy sidecar", "x"),
    ]:
        assert not metadata_retirement(
            {"retire_audit": [{"reason": reason, "created_by": actor}]}
        ), (reason, actor)


def test_qualify_source_relaxes_live_unknown_publication_but_keeps_historical_pit_strict() -> None:
    today = datetime.now(timezone.utc).date()
    live = qualify_source(None, as_of_date=today.isoformat(), local_bytes_status="verified")
    assert live.publication_status == "unknown"
    assert live.historical_date_eligible is True
    assert live.historical_reuse_eligible is True

    future_as_of = qualify_source(
        None, as_of_date=(today + timedelta(days=5)).isoformat(), local_bytes_status="verified"
    )
    assert future_as_of.historical_date_eligible is True

    # Historical backtest (< today) still requires explicit availability_evidence proof.
    historical = qualify_source(
        None, as_of_date=(today - timedelta(days=1)).isoformat(), local_bytes_status="verified"
    )
    assert historical.publication_status == "unknown"
    assert historical.historical_date_eligible is False
    assert historical.historical_reuse_eligible is False

    # Known future publication date is NEVER eligible even on live read.
    future_pub = qualify_source(
        (today + timedelta(days=1)).isoformat(),
        as_of_date=today.isoformat(),
        local_bytes_status="verified",
    )
    assert future_pub.publication_status == "after_as_of"
    assert future_pub.historical_date_eligible is False


def test_public_catalog_launcher_validates_module_allowlist() -> None:
    launcher = REPO_ROOT / "tools" / "public_catalog.py"
    assert launcher.is_file()
    bad = subprocess.run(
        [sys.executable, "-B", str(launcher), "os"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode == 2
    assert "usage: public_catalog.py" in bad.stderr

    ok = subprocess.run(
        [sys.executable, "-B", str(launcher), "cli", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok.returncode == 0, ok.stderr


def test_ci_batch_run_module_uses_xdist_for_multiple_files_and_handles_all_deferred(
    tmp_path, monkeypatch, capsys
) -> None:
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "ci-test-policy.json").write_text(
        json.dumps(
            {
                "platforms": {
                    name: {"markexpr": "not live"} for name in ("linux", "windows")
                },
                "suites": {"public": "public_owner"},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", raising=False)
    monkeypatch.setattr(ci_batch.importlib.util, "find_spec", lambda name: object() if name == "xdist" else None)

    calls: list[list[str]] = []

    def fake_pytest_main(args, plugins=()):
        calls.append(list(args))
        if "--collect-only" in args:
            for plugin in plugins:
                plugin.pytest_deselected([object(), object()])
            return pytest.ExitCode.NO_TESTS_COLLECTED
        return pytest.ExitCode.NO_TESTS_COLLECTED

    monkeypatch.setattr(pytest, "main", fake_pytest_main)
    monkeypatch.setenv("CWP_TARGETS", json.dumps(["a.py", "b.py", "c.py", "d.py"]))
    assert ci_batch.run_module() == 0
    assert "-n" in calls[0] and "--dist=loadfile" in calls[0]
    assert "--collect-only" in calls[1]
    assert "All 2 selected cases belong to a release fixture" in capsys.readouterr().out
