"""Contracts for root-agnostic source admission and processing priority."""

from __future__ import annotations

import json
from pathlib import Path

from company_wiki.source_catalog import CatalogConfig, RootSpec, SourceCatalog
from company_wiki.source_catalog.admission import (
    evaluate_admission,
    processing_priority,
)
from support.legacy_source_artifact_fixture import legacy_normalize, legacy_summarize, legacy_summarize_with_llm


def _decision(
    relative_path: str,
    metadata: dict[str, object] | None = None,
    *,
    root_id: str = "any_directory_root",
):
    return evaluate_admission(
        root_id=root_id,
        relative_path=relative_path,
        metadata=metadata or {},
    )


def _directory_catalog(
    tmp_path: Path, *, root_id: str = "research_docs"
) -> tuple[SourceCatalog, Path]:
    project = tmp_path / "project"
    root = tmp_path / "docs_root"
    subtree = root / "重点关注"
    subtree.mkdir(parents=True)
    catalog = SourceCatalog(
        CatalogConfig(
            project_root=project,
            catalog_dir=project / ".source_catalog",
            roots=(RootSpec(root_id, root, "directory", priority=30),),
        )
    )
    return catalog, subtree


def test_admission_classifies_standard_source_categories_with_stable_priorities():
    cases = {
        "重点关注/Acme招股说明书.pdf": ("prospectus", 10),
        "重点关注/Acme 2025年度报告.pdf": ("annual_report", 20),
        "重点关注/Acme 2025年半年度报告.pdf": ("semi_annual_report", 21),
        "重点关注/Acme 2025年第三季度报告.pdf": ("quarterly_report", 60),
        "重点关注/Acme投资者关系活动记录.pdf": ("investor_relations", 30),
        "重点关注/Acme业绩电话会议纪要.pdf": ("investor_call_transcript", 40),
        "重点关注/中信证券-Acme-公司深度报告.pdf": ("broker_research", 50),
        "重点关注/Goldman Sachs Acme Equity Research Report.pdf": (
            "broker_research",
            50,
        ),
    }
    for relative_path, expected in cases.items():
        decision = _decision(relative_path)
        assert decision.admitted is True
        assert (decision.document_kind, decision.priority) == expected
        assert decision.reason
        assert decision.evidence


def test_admission_is_root_agnostic_and_defaults_unknown_docs_to_unclassified():
    samples = (
        "重点关注/投资笔记.docx",
        "其他目录/投资笔记.docx",
        "重点关注/IB statements/2024.pdf",
        "重点关注/水晶苍蝇拍点评/汇川技术.txt",
        "任意路径/opaque-name.pdf",
    )
    for relative_path in samples:
        d_dropbox = _decision(relative_path, root_id="dropbox_stock")
        d_other = _decision(relative_path, root_id="company_raw")
        d_custom = _decision(relative_path, root_id="custom_lake")
        assert d_dropbox == d_other == d_custom
        assert d_dropbox.admitted is True
        assert d_dropbox.document_kind == "unclassified_document"
        assert d_dropbox.priority == 1000


def test_admission_admits_announcements_and_non_listed_broker_commentaries():
    announcements = (
        "重点关注/XX公司关于召开股东大会的公告.pdf",
        "重点关注/XX公司监管问询函.pdf",
        "重点关注/XX公司权益变动公告.pdf",
        "重点关注/XX公司减持计划公告.pdf",
        "公告/关于公司子公司增资公告.pdf",
    )
    for name in announcements:
        decision = _decision(name, root_id="dropbox_stock")
        assert decision.admitted is True, name
        assert decision.document_kind == "announcement"

    non_listed_broker_docs = (
        "重点关注/XX公司年报点评.pdf",
        "重点关注/XX公司半年报解读.pdf",
        "重点关注/XX公司季报复盘.pdf",
        "重点关注/XX公司财报摘要.pdf",
        "重点关注/泛称研究报告.pdf",
        "重点关注/草根小机构-XX公司深度报告.pdf",
        "重点关注/Boutique Research Partners Equity Research.pdf",
    )
    for name in non_listed_broker_docs:
        decision = _decision(name, root_id="dropbox_stock")
        assert decision.admitted is True, name
        assert decision.document_kind == "broker_research"


def test_admission_still_rejects_path_traversal():
    decision = _decision("重点关注/../escape.pdf")
    assert decision.admitted is False
    assert decision.reason == "invalid_relative_path"


def test_explicit_sidecar_kind_is_preserved_and_non_blocking():
    explicit = _decision(
        "重点关注/opaque-name.pdf",
        {"document_kind": "broker_research", "source_title": "opaque-name"},
    )
    assert explicit.admitted is True
    assert explicit.document_kind == "broker_research"

    custom = _decision(
        "重点关注/opaque-name.pdf",
        {"document_kind": "personal_note", "source_title": "opaque-name"},
    )
    assert custom.admitted is True
    assert custom.document_kind == "personal_note"

    generic_filing = _decision(
        "重点关注/opaque-name.pdf",
        {"document_kind": "regulatory_filing"},
    )
    assert generic_filing.admitted is True
    assert generic_filing.document_kind == "regulatory_filing"

    with_form = _decision(
        "重点关注/opaque.pdf",
        {"document_kind": "regulatory_filing", "form_type": "10-K"},
    )
    assert with_form.admitted is True
    assert with_form.document_kind == "annual_report"

    identity_only = _decision(
        "重点关注/opaque-name.pdf",
        {"market": "HK", "security_id": "00700", "source_title": "opaque-name"},
    )
    assert identity_only.admitted is True
    assert identity_only.document_kind == "unclassified_document"


def test_processing_priority_is_stable_and_matches_requested_order():
    kinds = (
        "prospectus",
        "annual_report",
        "semi_annual_report",
        "quarterly_report",
        "investor_relations",
        "investor_call_transcript",
        "broker_research",
        "unclassified_document",
        "other",
    )
    assert [processing_priority(kind) for kind in kinds] == [
        10,
        20,
        21,
        60,
        30,
        40,
        50,
        1000,
        1000,
    ]


def test_directory_scanner_pairs_sidecars_and_admits_all_valid_documents_root_agnostically(
    tmp_path: Path,
):
    catalog, focus = _directory_catalog(tmp_path, root_id="dropbox_stock")
    allowed = focus / "Acme 2025年度报告.txt"
    allowed.write_text("Acme audited annual report", encoding="utf-8")
    sidecar = allowed.with_name(allowed.name + ".source.json")
    sidecar.write_text(
        json.dumps(
            {
                "market": "US",
                "security_id": "ACME",
                "source_title": "Acme 2025 Annual Report",
                "document_kind": "annual_report",
            }
        ),
        encoding="utf-8",
    )
    (focus / "Acme招股说明书.txt").write_text("prospectus", encoding="utf-8")
    (focus / "Acme关于召开股东大会的公告.txt").write_text("announcement", encoding="utf-8")
    (focus / "Acme年报点评.txt").write_text("commentary without listed broker", encoding="utf-8")
    (focus / "投资笔记.txt").write_text("private note", encoding="utf-8")
    outside = focus.parent / "其他" / "投资笔记.txt"
    outside.parent.mkdir()
    outside.write_text("outside note", encoding="utf-8")
    outside_sidecar = outside.with_name(outside.name + ".source.json")
    outside_sidecar.write_text(json.dumps({"source_title": "t"}), encoding="utf-8")

    report = catalog.scan()
    rows = catalog.store.fetchall(
        """SELECT l.relative_path,l.role,l.document_id,d.document_kind
        FROM locations l JOIN documents d ON d.document_id=l.document_id
        ORDER BY l.relative_path"""
    )
    by_path = {row["relative_path"]: row for row in rows}

    assert report.policy_excluded == 0
    assert by_path["重点关注/Acme 2025年度报告.txt"]["document_kind"] == "annual_report"
    assert by_path["重点关注/Acme 2025年度报告.txt.source.json"]["role"] == "metadata"
    assert (
        by_path["重点关注/Acme 2025年度报告.txt.source.json"]["document_id"]
        == by_path["重点关注/Acme 2025年度报告.txt"]["document_id"]
    )
    assert by_path["重点关注/Acme关于召开股东大会的公告.txt"]["document_kind"] == "announcement"
    assert by_path["重点关注/Acme年报点评.txt"]["document_kind"] == "broker_research"
    assert by_path["重点关注/投资笔记.txt"]["document_kind"] == "unclassified_document"
    assert by_path["其他/投资笔记.txt"]["document_kind"] == "unclassified_document"
    assert by_path["其他/投资笔记.txt.source.json"]["role"] == "metadata"


def test_normalize_limit_dispatches_prospectus_before_broker_research(tmp_path: Path):
    catalog, focus = _directory_catalog(tmp_path)
    (focus / "中信证券-Acme-公司深度报告.txt").write_text(
        "broker research body", encoding="utf-8"
    )
    (focus / "Acme招股说明书.txt").write_text(
        "prospectus body", encoding="utf-8"
    )
    catalog.scan()

    report = legacy_normalize(catalog, limit=1)

    assert report.completed == 1
    row = catalog.store.fetchone(
        """SELECT d.document_kind FROM artifacts a
        JOIN documents d ON d.document_id=a.document_id
        WHERE a.artifact_role='normalized'"""
    )
    assert row is not None and row["document_kind"] == "prospectus"


def test_fingerprint_batch_uses_the_same_requested_priority_order(tmp_path: Path):
    catalog, focus = _directory_catalog(tmp_path)
    for name in (
        "中信证券-Acme-公司深度报告.txt",
        "Acme业绩电话会议纪要.txt",
        "Acme投资者关系活动记录.txt",
        "Acme 2025年第三季度报告.txt",
        "Acme 2025年半年度报告.txt",
        "Acme 2025年度报告.txt",
        "Acme招股说明书.txt",
    ):
        (focus / name).write_text(name, encoding="utf-8")
    catalog.scan()

    batch = catalog.store.select_fingerprint_batch(
        limit=None, now_iso="2099-01-01T00:00:00Z"
    )
    kinds = [
        catalog.store.fetchone(
            "SELECT document_kind FROM documents WHERE document_id=?",
            (row["document_id"],),
        )["document_kind"]
        for row in batch
    ]
    assert kinds == [
        "prospectus",
        "annual_report",
        "semi_annual_report",
        "investor_relations",
        "investor_call_transcript",
        "broker_research",
        "quarterly_report",
    ]


def test_both_summary_queues_dispatch_prospectus_first(tmp_path: Path):
    catalog, focus = _directory_catalog(tmp_path)
    (focus / "中信证券-Acme-公司深度报告.txt").write_text(
        "broker source with enough factual content for a deterministic summary.",
        encoding="utf-8",
    )
    (focus / "Acme招股说明书.txt").write_text(
        "prospectus source with enough factual content for a deterministic summary.",
        encoding="utf-8",
    )
    catalog.scan()
    legacy_normalize(catalog)

    report = legacy_summarize(catalog, limit=1)
    assert report.completed + report.partial == 1
    extractive = catalog.store.fetchone(
        """SELECT d.document_kind FROM artifacts a
        JOIN documents d ON d.document_id=a.document_id
        WHERE a.artifact_role='summary'
        AND a.generator_name='source_catalog_extractive_summary'"""
    )
    assert extractive is not None and extractive["document_kind"] == "prospectus"

    prompts: list[str] = []

    class _Response:
        success = True
        provider = "test"
        model = "test-model"
        usage: dict[str, int] = {}
        content = json.dumps(
            {
                "overview": "招股资料概述",
                "key_facts": ["这是可核对的招股资料事实。"],
                "topics": ["招股资料"],
                "limitations": [],
            },
            ensure_ascii=False,
        )

    class _Client:
        provider = "test"
        model = "test-model"

        def generate(self, prompt: str, **_kwargs):
            prompts.append(prompt)
            return _Response()

    llm_report = legacy_summarize_with_llm(catalog,
        limit=1,
        llm_client_factory=_Client,
        max_input_chars=10_000,
        max_output_tokens=500,
    )
    assert llm_report.completed == 1
    assert len(prompts) == 1
    assert "文档类型：prospectus" in prompts[0]
