"""FG-01 regressions: source_query_cli direct flags & actionable invalid_request diagnostics."""

from __future__ import annotations

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from company_wiki.source_catalog import CatalogConfig, RootSpec, SourceCatalog

ROOT = Path(__file__).resolve().parents[2]


def _seed_catalog(tmp_path: Path) -> tuple[Path, list[dict[str, str]]]:
    raw_root = tmp_path / "lake"
    raw_root.mkdir()
    seeded: list[dict[str, str]] = []
    docs = [
        ("2025-10k.pdf", b"%PDF-1.4\nSPGI-2025-10K\n", "annual_report", "10-K", 2025, "2025-12-31", "2026-02-11", "doc-2025"),
        ("2024-10k.pdf", b"%PDF-1.4\nSPGI-2024-10K\n", "annual_report", "10-K", 2024, "2024-12-31", "2025-02-11", "doc-2024"),
        ("2026-q3-10q.pdf", b"%PDF-1.4\nSPGI-2026-10Q\n", "quarterly_report", "10-Q", 2026, "2026-09-30", "2026-10-28", "doc-2026q3"),
    ]
    for name, body, kind, form, fy, period_end, filing_date, provider_doc_id in docs:
        sha = hashlib.sha256(body).hexdigest()
        (raw_root / name).write_bytes(body)
        (raw_root / f"{name}.source.json").write_text(
            json.dumps({
                "schema_version": "1.0",
                "canonical_entity_id": "ent-spgi",
                "display_name": "S&P Global Inc.",
                "market": "US",
                "security_id": "SPGI",
                "document_kind": kind,
                "fiscal_year": fy,
                "period_end": period_end,
                "filing_date": filing_date,
                "form_type": form,
                "provider": "sec",
                "provider_document_id": provider_doc_id,
                "source_url": f"https://sec.gov/spgi/{provider_doc_id}",
                "content_sha256": sha,
                "retrieved_at": "2026-12-20T00:00:00Z",
                "collector_name": "sec_edgar",
                "collector_version": "1.0",
            }),
            encoding="utf-8",
        )
        seeded.append({"name": name, "sha": sha, "form": form, "fy": str(fy)})

    catalog_dir = tmp_path / ".source_catalog"
    root = RootSpec(
        "future_lake",
        raw_root,
        "directory",
        priority=10,
        adapter_id="sidecar_filing_v1",
        read_only=True,
        reusable_for_filing=True,
    )
    config = CatalogConfig(
        project_root=tmp_path,
        catalog_dir=catalog_dir,
        roots=(root,),
        reusable_root_kinds=("directory",),
    )
    with closing(SourceCatalog(config)) as catalog:
        catalog.scan()

    config_path = tmp_path / "source_catalog.yaml"
    config_path.write_text(
        json.dumps({
            "schema_version": "1.0",
            "catalog_dir": str(catalog_dir),
            "roots": [{
                "root_id": "future_lake",
                "path": str(raw_root),
                "kind": "directory",
                "priority": 10,
                "adapter_id": "sidecar_filing_v1",
                "read_only": True,
                "reusable_for_filing": True,
            }],
            "reusable_root_kinds": ["directory"],
        }),
        encoding="utf-8",
    )
    return config_path, seeded


def _run_query_cli(
    args: list[str],
    *,
    cwd: Path,
    stdin: bytes | None = None,
) -> subprocess.CompletedProcess[bytes]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    kwargs: dict[str, object] = {}
    if stdin is None:
        kwargs["stdin"] = subprocess.DEVNULL
    else:
        kwargs["input"] = stdin
    return subprocess.run(
        [sys.executable, "-m", "company_wiki.source_catalog.source_query_cli", *args],
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=30,
        creationflags=flags,
        **kwargs,
    )


def test_cli_query_and_market_flags_succeed_without_stdin(tmp_path: Path):
    config_path, seeded = _seed_catalog(tmp_path)
    proc = _run_query_cli(
        ["--config", str(config_path), "--query", "SPGI", "--market", "US"],
        cwd=tmp_path,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
    payload = json.loads(proc.stdout.decode("utf-8"))
    assert payload["schema_version"] == "2.0"
    assert payload["status"] == "ambiguous"
    assert payload["reason"] == "multiple_local_matches"
    assert len(payload["matches"]) == 3
    assert len(payload["candidates"]) == 3
    shas = {item["content_sha256"] for item in payload["matches"]}
    assert shas == {entry["sha"] for entry in seeded}
    forms = {cand["form_type"] for cand in payload["candidates"]}
    assert forms == {"10-K", "10-Q"}
    assert str(tmp_path) not in proc.stdout.decode("utf-8")


def test_cli_narrowed_flags_return_single_found_match(tmp_path: Path):
    config_path, seeded = _seed_catalog(tmp_path)
    proc = _run_query_cli(
        [
            "--config", str(config_path),
            "--query", "SPGI",
            "--market", "US",
            "--document-kind", "annual_report",
            "--fiscal-year", "2025",
            "--as-of-date", "2026-12-28",
        ],
        cwd=tmp_path,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
    payload = json.loads(proc.stdout.decode("utf-8"))
    assert payload["status"] == "found"
    assert payload["reason"] == "one_local_match"
    assert len(payload["matches"]) == 1
    assert payload["matches"][0]["content_sha256"] == seeded[0]["sha"]
    assert payload["candidates"][0]["fiscal_year"] == 2025
    assert payload["candidates"][0]["form_type"] == "10-K"


def test_cli_entity_alias_and_missing_company_not_found(tmp_path: Path):
    config_path, _ = _seed_catalog(tmp_path)
    proc = _run_query_cli(
        ["--config", str(config_path), "--entity", "NO_SUCH_TICKER", "--market", "US"],
        cwd=tmp_path,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
    payload = json.loads(proc.stdout.decode("utf-8"))
    assert payload["status"] == "not_found"
    assert payload["matches"] == []
    assert payload["candidates"] == []


@pytest.mark.parametrize(
    ("cli_args", "stdin_bytes", "expected_missing", "expected_invalid", "detail_needle"),
    [
        (
            [],
            b"{}",
            ["--config"],
            None,
            "--config",
        ),
        (
            ["--config", "{config}", "--unknown-flag", "x"],
            None,
            None,
            ["--unknown-flag"],
            "unrecognized arguments",
        ),
        (
            ["--config", "{config}", "--query", "SPGI", "--fiscal-year", "not-an-int"],
            None,
            None,
            ["--fiscal-year"],
            "--fiscal-year",
        ),
        (
            ["--config", "{config}", "--query", "SPGI", "--entity", "OTHER"],
            None,
            None,
            ["--entity", "--query"],
            "conflicting",
        ),
        (
            ["--config", "{config}", "--market", "US"],
            None,
            ["entity"],
            None,
            "--query/--entity",
        ),
        (
            ["--config", "{config}"],
            b"",
            ["as_of_date", "document_kind", "entity"],
            None,
            "empty request on stdin",
        ),
        (
            ["--config", "{config}"],
            b"{not valid json",
            None,
            None,
            "not valid JSON",
        ),
        (
            ["--config", "{config}"],
            b'["not", "an", "object"]',
            None,
            None,
            "JSON object",
        ),
        (
            ["--config", "{config}"],
            json.dumps({"query": "SPGI", "market": "US"}).encode("utf-8"),
            ["as_of_date", "document_kind", "entity"],
            ["query"],
            "use 'entity' in JSON requests",
        ),
        (
            ["--config", "{config}"],
            json.dumps({
                "entity": "SPGI",
                "document_kind": "annual_report",
                "as_of_date": "2026/12/28",
            }).encode("utf-8"),
            None,
            ["as_of_date"],
            "YYYY-MM-DD",
        ),
        (
            ["--config", "{config}"],
            json.dumps({
                "schema_version": "company-wiki-transcript-import-lookup-request/1",
                "unexpected": True,
            }).encode("utf-8"),
            ["source_request"],
            ["unexpected"],
            "transcript lookup",
        ),
        (
            ["--config", "{config}"],
            json.dumps({
                "schema_version": "company-wiki-transcript-import-lookup-request/1",
                "source_request": {
                    "entity": "SPGI",
                    "document_kind": "annual_report",
                    "as_of_date": "2026-12-28",
                },
            }).encode("utf-8"),
            ["fiscal_period", "fiscal_year", "market", "provider", "security_id"],
            ["document_kind"],
            "investor_call_transcript",
        ),
    ],
)
def test_invalid_request_returns_actionable_detail_and_fields(
    tmp_path: Path,
    cli_args: list[str],
    stdin_bytes: bytes | None,
    expected_missing: list[str] | None,
    expected_invalid: list[str] | None,
    detail_needle: str,
):
    config_path, _ = _seed_catalog(tmp_path)
    resolved_args = [arg.format(config=str(config_path)) for arg in cli_args]
    proc = _run_query_cli(resolved_args, cwd=tmp_path, stdin=stdin_bytes)
    assert proc.returncode == 2
    payload = json.loads(proc.stdout.decode("utf-8"))
    # Backward-compatible envelope keys stay intact.
    assert payload["schema_version"] == "2.0"
    assert payload["status"] == "blocked"
    assert payload["reason"] == "invalid_request"
    assert payload["matches"] == []
    assert payload["candidates"] == []
    assert isinstance(payload.get("detail"), str) and payload["detail"].strip()
    assert detail_needle in payload["detail"], payload
    if expected_missing is not None:
        assert payload.get("missing_fields") == expected_missing, payload
    if expected_invalid is not None:
        assert payload.get("invalid_fields") == expected_invalid, payload
    assert str(tmp_path) not in proc.stdout.decode("utf-8")


def test_invalid_request_redacts_secrets_in_detail(tmp_path: Path):
    config_path, _ = _seed_catalog(tmp_path)
    secret = "-".join(("sk", "proj", "1234567890abcdefghijklmnopqrstuvwxyz"))
    proc = _run_query_cli(
        ["--config", str(config_path), "--query", "SPGI", "--mode", secret],
        cwd=tmp_path,
    )
    assert proc.returncode == 2
    text = proc.stdout.decode("utf-8")
    assert secret not in text
    payload = json.loads(text)
    assert payload["reason"] == "invalid_request"
    assert payload["invalid_fields"] == ["--mode"]
    assert payload["detail"]


def test_fg15_cli_query_resolves_exchange_suffixed_hk_and_cn_tickers(tmp_path: Path):
    from company_wiki.source_catalog.security_identity import (
        SecurityMasterStore,
        SecurityRecord,
    )

    raw_root = tmp_path / "lake"
    raw_root.mkdir()
    seeded: dict[str, str] = {}
    docs = [
        ("fuyao-hk-2025.pdf", b"%PDF-1.4\nFY-HK-2025\n", "福耀玻璃", "HK", "03606", "hkex-2025"),
        ("fuyao-cn-2025.pdf", b"%PDF-1.4\nFY-CN-2025\n", "福耀玻璃", "CN", "600660", "cn-2025"),
        ("midea-cn-2025.pdf", b"%PDF-1.4\nMD-CN-2025\n", "美的集团", "CN", "000333", "md-2025"),
        ("nsld-cn-2025.pdf", b"%PDF-1.4\nNS-CN-2025\n", "诺思兰德", "CN", "430047", "ns-2025"),
    ]
    for name, body, display_name, market, sec_id, provider_doc_id in docs:
        sha = hashlib.sha256(body).hexdigest()
        seeded[sec_id] = sha
        (raw_root / name).write_bytes(body)
        (raw_root / f"{name}.source.json").write_text(
            json.dumps({
                "schema_version": "1.0",
                "canonical_entity_id": f"ent-{sec_id}",
                "display_name": display_name,
                "market": market,
                "security_id": sec_id,
                "document_kind": "annual_report",
                "fiscal_year": 2025,
                "period_end": "2025-12-31",
                "filing_date": "2026-03-20",
                "provider": "official",
                "provider_document_id": provider_doc_id,
                "source_url": f"https://official.example/{market.lower()}/{provider_doc_id}",
                "content_sha256": sha,
                "retrieved_at": "2026-12-20T00:00:00Z",
                "collector_name": "official",
                "collector_version": "1.0",
            }, ensure_ascii=False),
            encoding="utf-8",
        )

    catalog_dir = tmp_path / ".source_catalog"
    root = RootSpec(
        "future_lake",
        raw_root,
        "directory",
        priority=10,
        adapter_id="sidecar_filing_v1",
        read_only=True,
        reusable_for_filing=True,
    )
    config = CatalogConfig(
        project_root=tmp_path,
        catalog_dir=catalog_dir,
        roots=(root,),
        reusable_root_kinds=("directory",),
    )
    with closing(SourceCatalog(config)) as catalog:
        catalog.scan()

    master = SecurityMasterStore(catalog_dir / "security_master")
    master.write_market(
        "HK",
        (
            SecurityRecord(
                "福耀玻璃", "HK", "HKEX", "03606", "03606", ("FUYAO GLASS",),
                True, "hkex", "https://official.example/hk", "03606", {},
            ),
        ),
        retrieved_at="2026-12-20T00:00:00Z",
        sources=("https://official.example/hk",),
    )
    master.write_market(
        "CN",
        (
            SecurityRecord(
                "福耀玻璃", "CN", "SSE", "600660", "600660", (),
                True, "cninfo", "https://official.example/cn", "600660", {},
            ),
            SecurityRecord(
                "美的集团", "CN", "SZSE", "000333", "000333", (),
                True, "cninfo", "https://official.example/cn", "000333", {},
            ),
            SecurityRecord(
                "诺思兰德", "CN", "BSE", "430047", "430047", (),
                True, "cninfo", "https://official.example/cn", "430047", {},
            ),
        ),
        retrieved_at="2026-12-20T00:00:00Z",
        sources=("https://official.example/cn",),
    )

    config_path = tmp_path / "source_catalog.yaml"
    config_path.write_text(
        json.dumps({
            "schema_version": "1.0",
            "catalog_dir": str(catalog_dir),
            "roots": [{
                "root_id": "future_lake",
                "path": str(raw_root),
                "kind": "directory",
                "priority": 10,
                "adapter_id": "sidecar_filing_v1",
                "read_only": True,
                "reusable_for_filing": True,
            }],
            "reusable_root_kinds": ["directory"],
        }),
        encoding="utf-8",
    )

    for query, market, expected_sec in (
        ("03606.HK", "HK", "03606"),
        ("3606.HK", "HK", "03606"),
        ("600660.SH", "CN", "600660"),
        ("000333.SZ", "CN", "000333"),
        ("430047.BJ", "CN", "430047"),
        ("000333.SZ", None, "000333"),
        ("430047.BJ", None, "430047"),
    ):
        cmd = [
            "--config", str(config_path),
            "--query", query,
            "--document-kind", "annual_report",
            "--fiscal-year", "2025",
            "--as-of-date", "2026-12-28",
        ]
        if market is not None:
            cmd.extend(["--market", market])
        proc = _run_query_cli(cmd, cwd=tmp_path)
        assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
        payload = json.loads(proc.stdout.decode("utf-8"))
        assert payload["status"] == "found", (query, market, payload)
        assert payload["matches"][0]["content_sha256"] == seeded[expected_sec]
