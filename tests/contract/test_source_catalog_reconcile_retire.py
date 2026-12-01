"""Contracts for phase-15.6 retire-audit reconciliation (catalog-space-remediation Phase 1.2)."""

from __future__ import annotations

import json
from pathlib import Path

from company_wiki.source_catalog import CatalogConfig, RootSpec
from company_wiki.source_catalog.reconcile_retire_state import ReconcileRetireStateService


ANNUAL = """\
第一节 释义

释义：本报告使用的术语与定义说明，包括公司与关联方的界定，以及财务指标的计量口径说明。

第三节 公司业务概要

主营业务：公司主要从事半导体设备的研发、生产与销售，产品覆盖刻蚀、薄膜沉积、清洗等关键工艺环节，下游客户包括晶圆制造、封装测试等领域的头部厂商。

第四节 经营情况讨论与分析

经营情况：报告期内公司营业收入稳步增长，主要得益于先进制程设备出货量提升与国产替代进程加速，毛利率保持稳定，研发投入持续加大。
"""


def _catalog_with_audit(tmp_path: Path):
    import company_wiki.source_catalog as module

    project = tmp_path / "project"
    source_root = tmp_path / "sources"
    source_root.mkdir()
    (source_root / "a.txt").write_text("short stub", encoding="utf-8")
    (source_root / "b.txt").write_text(ANNUAL, encoding="utf-8")
    catalog = module.SourceCatalog(
        module.CatalogConfig(
            project_root=project,
            catalog_dir=project / ".source_catalog",
            roots=(module.RootSpec("external", source_root, "directory"),),
        )
    )
    catalog.scan()
    with catalog.store.transaction() as conn:
        for row in catalog.store.fetchall("SELECT document_id FROM documents"):
            conn.execute(
                """INSERT INTO document_retire_audit(audit_id,document_id,reason,created_by,created_at)
                   VALUES(?,?,?,?,datetime('now'))""",
                (
                    f"test-{row['document_id']}",
                    row["document_id"],
                    "test audit",
                    "test",
                ),
            )
    return catalog


def test_reconcile_dry_run_classifies(tmp_path, monkeypatch):
    catalog = _catalog_with_audit(tmp_path)

    def fail_writer(*_args, **_kwargs):
        raise AssertionError('preview opened a catalog writer')

    monkeypatch.setattr(type(catalog.store), '__init__', fail_writer)
    report = ReconcileRetireStateService(catalog.config).reconcile()
    assert report.dry_run is True
    assert report.stub_physically_deleted == 0
    assert report.retire_candidates == 2
    assert report.mismatch_remaining == 2
    assert report.receipt_path is None


def test_reconcile_apply_retires_without_erasing_registered_originals(tmp_path):
    catalog = _catalog_with_audit(tmp_path)
    report = ReconcileRetireStateService(catalog.config).reconcile(apply=True)
    assert report.dry_run is False
    assert report.stub_physically_deleted == 0
    assert report.retire_candidates == 2
    assert report.mismatch_remaining == 0  # audit vs status reconciled
    assert report.receipt_path is not None
    assert Path(report.receipt_path).exists()

    remaining = catalog.store.fetchall(
        "SELECT d.document_id, d.source_status FROM documents d "
        "JOIN document_retire_audit a ON a.document_id=d.document_id"
    )
    distinct = {row["document_id"] for row in remaining}
    assert len(distinct) == 2
    assert all(row["source_status"] == "retired" for row in remaining)

    assert (tmp_path / "sources" / "a.txt").read_bytes() == b"short stub"
    assert (tmp_path / "sources" / "b.txt").read_text(encoding="utf-8") == ANNUAL

    # Receipt file: summary line + one line per affected document.
    lines = Path(report.receipt_path).read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3  # one summary and two documents


def test_reconcile_apply_idempotent(tmp_path):
    catalog = _catalog_with_audit(tmp_path)
    svc = ReconcileRetireStateService(catalog.config)
    first = svc.reconcile(apply=True)
    report2 = svc.reconcile(apply=True)
    assert first.receipt_path != report2.receipt_path
    assert len(Path(first.receipt_path).read_text(encoding='utf-8').splitlines()) == 3
    assert report2.retire_candidates == 0
    assert report2.stub_physically_deleted == 0
    assert report2.mismatch_remaining == 0


def test_reconcile_missing_catalog_dry_run_does_not_initialize_storage(tmp_path):
    config = CatalogConfig(
        project_root=tmp_path, catalog_dir=tmp_path / "catalog",
        roots=(RootSpec("fixture", tmp_path, "directory"),),
    )
    report = ReconcileRetireStateService(config).reconcile()
    assert report.dry_run is True
    assert report.mismatch_remaining == 0
    assert not config.catalog_dir.exists()


def test_reconcile_uses_latest_audit_per_document_and_preserves_a_newer_restore(tmp_path):
    catalog = _catalog_with_audit(tmp_path)
    restored = catalog.store.fetchone(
        "SELECT document_id FROM locations WHERE relative_path='a.txt'"
    )["document_id"]
    pending = catalog.store.fetchone(
        "SELECT document_id FROM locations WHERE relative_path='b.txt'"
    )["document_id"]
    with catalog.store.transaction() as conn:
        conn.execute("UPDATE document_retire_audit SET created_at='2026-01-02 00:00:00'")
        for document_id in (restored, pending):
            conn.execute(
                """INSERT INTO document_retire_audit(audit_id,document_id,reason,created_by,created_at)
                   VALUES(?,?, 'second retire intent','test','2026-01-03T12:00:00Z')""",
                (f"newer-{document_id}", document_id),
            )
        conn.execute(
            """INSERT INTO document_restore_audit(audit_id,document_id,reason,created_by,created_at)
               VALUES('newer-restore',?, 'restore confirmed','test','2026-01-03T08:00:00-05:00')""",
            (restored,),
        )

    service = ReconcileRetireStateService(catalog.config)
    dry_run = service.reconcile()
    assert dry_run.retire_candidates == 1
    assert dry_run.stub_physically_deleted == 0
    assert dry_run.mismatch_remaining == 1

    applied = service.reconcile(apply=True)
    assert applied.retire_candidates == 1
    assert applied.stub_physically_deleted == 0
    assert applied.mismatch_remaining == 0
    statuses = {
        row["document_id"]: row["source_status"]
        for row in catalog.store.fetchall("SELECT document_id, source_status FROM documents")
    }
    assert statuses == {restored: "active", pending: "retired"}
    rows = Path(applied.receipt_path).read_text(encoding='utf-8').splitlines()
    assert [json.loads(line) for line in rows[1:]] == [
        {"document_id": pending, "retire_audit_id": f"newer-{pending}"},
    ]
    assert (tmp_path / "sources" / "a.txt").read_bytes() == b"short stub"
    assert (tmp_path / "sources" / "b.txt").read_text(encoding="utf-8") == ANNUAL


def test_reconcile_receipt_io_failure_keeps_committed_result_and_originals(tmp_path, monkeypatch):
    from company_wiki import runtime_feedback
    from company_wiki.source_catalog import reconcile_retire_state

    catalog = _catalog_with_audit(tmp_path)
    diagnostic_root = tmp_path / "feedback"

    def fail_output(*_args, **_kwargs):
        raise PermissionError("receipt write denied, api_key=fixture-secret")

    monkeypatch.setattr(reconcile_retire_state, "atomic_output", fail_output)
    with runtime_feedback.isolated_state(diagnostic_root):
        report = ReconcileRetireStateService(catalog.config).reconcile(apply=True)
    assert report.dry_run is False
    assert report.retire_candidates == 2
    assert report.stub_physically_deleted == 0
    assert report.mismatch_remaining == 0
    assert report.receipt_path is None
    audits = catalog.store.fetchall(
        "SELECT document_id FROM document_retire_audit WHERE created_by=?",
        (reconcile_retire_state.GOVERNANCE_ACTOR,),
    )
    assert len({row["document_id"] for row in audits}) == 2
    assert all(row["source_status"] == "retired" for row in catalog.store.fetchall(
        "SELECT source_status FROM documents"
    ))
    assert (tmp_path / "sources" / "a.txt").read_bytes() == b"short stub"
    assert (tmp_path / "sources" / "b.txt").read_text(encoding="utf-8") == ANNUAL

    records = "\n".join(
        path.read_text(encoding="utf-8")
        for path in diagnostic_root.rglob("*")
        if path.suffix in {".json", ".jsonl", ".log"}
    )
    assert "reconcile_retire_receipt_write_failed" in records
    assert "PermissionError" in records
    assert "fixture-secret" not in records
