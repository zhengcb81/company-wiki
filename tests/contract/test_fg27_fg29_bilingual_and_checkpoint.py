"""FG-27 & FG-29 regression tests:
- FG-27: CN bilingual filings (statutory Chinese + mislabeled 英文版 companion)
  must deterministically select the statutory Chinese filing when language is
  unspecified, select the English companion when language='en', and still
  return AMBIGUOUS when two genuinely distinct Chinese filings exist.
- FG-29: dayu_sdk_cli progress checkpoints must throttle per-chunk writes so
  large 30MB-100MB SEC 20-F downloads never flood stderr past the 1 MiB cap.
"""

from __future__ import annotations

import json
from pathlib import Path

import fitz


def _cn_pdf(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    return doc.tobytes()


def _build_cn_bilingual_catalog(
    tmp_path: Path,
    *,
    title_a: str,
    title_b: str,
    ann_a: str = "1225123062",
    ann_b: str = "1225184923",
):
    from company_wiki.source_catalog import CatalogConfig, RootSpec, SourceCatalog
    from company_wiki.source_catalog.security_identity import SecurityMasterStore, SecurityRecord

    project = tmp_path / "project"
    root = project / "companies"
    dir_a = root / "Hikvision" / "raw" / "cn"
    dir_b = root / "Hikvision" / "raw" / "en"
    dir_a.mkdir(parents=True)
    dir_b.mkdir(parents=True)

    file_a = dir_a / "2026-04-18_002415_2025_AR.pdf"
    file_b = dir_b / "2026-04-25_002415_2025_AR_EN.pdf"
    file_a.write_bytes(_cn_pdf("002415 Hangzhou Hikvision Digital Technology 2025 Annual Report"))
    file_b.write_bytes(_cn_pdf("002415 Hangzhou Hikvision Digital Technology 2025 Annual Report English Version"))

    def _sidecar(title: str, ann: str, pub: str) -> dict:
        return {
            "market": "CN",
            "security_id": "002415",
            "company_name": "海康威视",
            "document_kind": "annual_report",
            "form_type": "annual_report",
            "fiscal_year": 2025,
            "fiscal_period": "FY",
            "language": "zh-CN",  # Historically mislabeled even for 英文版!
            "provider": "cninfo",
            "provider_document_id": ann,
            "source_title": title,
            "published_date": pub,
            "source_url": f"https://www.cninfo.com.cn/new/disclosure/detail?stockCode=002415&announcementId={ann}",
            "retrieved_at": "2026-12-19T12:00:00Z",
            "collector_name": "stockinfo-cninfo",
            "collector_version": "1.3.0",
        }

    (dir_a / f"{file_a.name}.source.json").write_text(
        json.dumps(_sidecar(title_a, ann_a, "2026-04-18"), ensure_ascii=False),
        encoding="utf-8",
    )
    (dir_b / f"{file_b.name}.source.json").write_text(
        json.dumps(_sidecar(title_b, ann_b, "2026-04-25"), ensure_ascii=False),
        encoding="utf-8",
    )

    security_master = project / ".source_catalog" / "security_master"
    security_master.mkdir(parents=True)
    SecurityMasterStore(security_master).write_market(
        "CN",
        (
            SecurityRecord(
                "杭州海康威视数字技术股份有限公司",
                "CN",
                "SZSE",
                "002415",
                "002415.SZ",
                ("海康威视", "Hikvision"),
                True,
                "cninfo",
                "https://www.cninfo.com.cn/",
                "cninfo:002415",
                {},
            ),
        ),
        retrieved_at="2026-07-29T00:00:00Z",
        sources=("cninfo",),
    )

    catalog = SourceCatalog(
        CatalogConfig(
            project_root=project,
            catalog_dir=project / ".source_catalog",
            roots=(RootSpec("company_raw", root, "company_raw"),),
        )
    )
    catalog.scan()
    return catalog


def test_fg27_cn_bilingual_prefers_statutory_chinese_by_default_and_english_when_requested(
    tmp_path: Path,
):
    from company_wiki.source_catalog import (
        ResolutionStatus,
        SourceRequest,
        SourceResolver,
        SourceVersionReader,
    )

    catalog = _build_cn_bilingual_catalog(
        tmp_path,
        title_a="海康威视 2025年年度报告",
        title_b="2025年年度报告（英文版）",
    )
    try:
        req_default = SourceRequest(
            entity="海康威视",
            market="CN",
            security_id="002415",
            document_kind="annual_report",
            fiscal_year=2025,
            as_of_date="2026-12-29",
        )
        reader = SourceVersionReader(catalog)
        q_res = reader.query_local(req_default)
        assert q_res.status == "found", q_res
        assert len(q_res.matches) == 1
        desc = reader.describe_version(q_res.matches[0])
        assert desc["provider_document_id"] == "1225123062"

        r_res = SourceResolver(catalog).resolve(req_default)
        assert r_res.status in {ResolutionStatus.REUSED_EXACT, ResolutionStatus.REUSED_EQUIVALENT}
        assert len(r_res.matches) == 1
        assert r_res.matches[0].provider_document_id == "1225123062"

        # Explicit language='en' selects the English companion instead
        req_en = SourceRequest(
            entity="海康威视",
            market="CN",
            security_id="002415",
            document_kind="annual_report",
            fiscal_year=2025,
            language="en",
            as_of_date="2026-12-29",
        )
        q_en = reader.query_local(req_en)
        assert q_en.status == "found", q_en
        assert reader.describe_version(q_en.matches[0])["provider_document_id"] == "1225184923"

        r_en = SourceResolver(catalog).resolve(req_en)
        assert r_en.status in {ResolutionStatus.REUSED_EXACT, ResolutionStatus.REUSED_EQUIVALENT}
        assert r_en.matches[0].provider_document_id == "1225184923"
    finally:
        catalog.close()


def test_fg27_two_distinct_chinese_filings_remain_ambiguous(tmp_path: Path):
    from company_wiki.source_catalog import (
        ResolutionStatus,
        SourceRequest,
        SourceResolver,
        SourceVersionReader,
    )

    catalog = _build_cn_bilingual_catalog(
        tmp_path,
        title_a="海康威视 2025年年度报告",
        title_b="海康威视 2025年年度报告（修订版）",
    )
    try:
        req = SourceRequest(
            entity="海康威视",
            market="CN",
            security_id="002415",
            document_kind="annual_report",
            fiscal_year=2025,
            as_of_date="2026-12-29",
        )
        q_res = SourceVersionReader(catalog).query_local(req)
        assert q_res.status == "ambiguous"
        assert q_res.reason == "multiple_local_matches"

        r_res = SourceResolver(catalog).resolve(req)
        assert r_res.status == ResolutionStatus.AMBIGUOUS
    finally:
        catalog.close()


def test_fg27_english_companion_title_helpers():
    from company_wiki.source_catalog.resolver import (
        effective_filing_language,
        is_english_companion_title,
    )

    assert is_english_companion_title("2025年年度报告（英文版）") is True
    assert is_english_companion_title("2026年第三季度报告（英文版）") is True
    assert is_english_companion_title("Annual Report 2025 (English Version)") is True
    assert is_english_companion_title("海康威视 2025年年度报告") is False
    assert effective_filing_language("zh-CN", "2025年年度报告（英文版）", "CN") == "en"
    assert effective_filing_language("zh-CN", "海康威视 2025年年度报告", "CN") == "zh-CN"


def test_fg29_dayu_sdk_cli_checkpoint_throttling_caps_stderr_on_large_download(monkeypatch):
    """Verify FG-29: streaming 40 MB in 8 KiB chunks must emit well under 1 MiB of stderr."""
    import io
    from company_wiki.source_catalog import dayu_sdk_cli

    # Simulate the exact checkpoint closure inside dayu_sdk_cli using a fake _sec_operation
    # that invokes checkpoint() 5,000 times (40 MB in 8 KiB chunks).
    stderr_buf = io.StringIO()
    calls = {"n": 0}

    def fake_hk_op(action, payload, budget, scratch, staging, identity, checkpoint):
        budget.record_http_exchange({"status_code": 200, "mime_type": "text/html", "content_encoding": "identity", "wire_content_length": 40_960_000})
        for _ in range(5000):
            budget.consume_http_bytes(wire_bytes=8192, response_bytes=8192)
            checkpoint({"schema_version": "1.0", "response_bytes": budget.response_bytes_used, "cost_usd": "0"})
            calls["n"] += 1
        return {"candidates": []}

    monkeypatch.setattr(dayu_sdk_cli, "_hk_operation", fake_hk_op)
    monkeypatch.setattr(dayu_sdk_cli.sys, "stderr", stderr_buf)
    monkeypatch.setattr(dayu_sdk_cli.sys, "stdout", io.StringIO())
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        scratch = tmp / "scratch"
        scratch.mkdir()
        pstate = tmp / "pstate"
        req = {
            "entity": "HSBC",
            "market": "HK",
            "security_id": "00005",
            "document_kind": "annual_report",
            "fiscal_year": 2025,
            "as_of_date": "2026-12-29",
            "acquisition_budget": {
                "schema_version": "1.0",
                "max_response_bytes": 80_000_000,
                "timeout_seconds": 60,
                "max_cost_usd": "0.00",
            },
        }
        monkeypatch.setattr(dayu_sdk_cli.sys, "stdin", io.StringIO(json.dumps(req)))
        monkeypatch.setenv("CWP_ADAPTER_SCRATCH_ROOT", str(scratch))
        rc = dayu_sdk_cli.main([
            "--market", "HK",
            "--adapter-name", "dayu-hk-sdk",
            "--adapter-version", "1.0.0",
            "--provider-state-root", str(pstate),
            "discover",
        ])
        assert rc == 0, stderr_buf.getvalue()
        assert calls["n"] == 5000
        emitted = stderr_buf.getvalue().encode("utf-8")
        lines = [ln for ln in stderr_buf.getvalue().splitlines() if ln.strip()]
        assert len(emitted) < 128 * 1024, f"stderr too large: {len(emitted)} bytes"
        assert 100 <= len(lines) <= 200, f"unexpected checkpoint line count: {len(lines)}"

