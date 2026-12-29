"""Diagnostic-only Unicode script observer tests for narrative summary prose (R7)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from company_wiki.automation import narrative_output_language as observer


EN_SOURCE = (
    "The new reactor completed customer validation and received repeat orders during the quarter. "
    "The engineering team reduced installation time while customers continued to qualify additional production lines."
)
EN_OUTPUT = (
    "Customers validated the new reactor and placed repeat orders this quarter. "
    "Installation time declined while qualification continued on additional production lines."
)
ZH_SOURCE = "本季度公司新一代设备完成客户验证并获得重复订单，安装团队缩短了产线调试时间。公司同时继续开发下一代工艺设备，尚未披露新产品的具体收入金额。"
ZH_OUTPUT = "新一代设备本季度通过客户验证并取得重复订单，安装与调试时间缩短。下一代工艺设备仍在开发中，公司没有披露该新产品的收入规模。"


@pytest.fixture(autouse=True)
def preserve_production_config():
    root = Path(__file__).resolve().parents[2]
    paths = (root / "config.yaml", root / "config/source_catalog.yaml")
    before = {
        p: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_size, p.stat().st_mtime_ns)
        for p in paths
    }
    yield
    assert {
        p: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_size, p.stat().st_mtime_ns)
        for p in paths
    } == before


def observe(rows, claims):
    spans = tuple(SimpleNamespace(span_id=alias, raw_text=text) for alias, text in rows.items())
    adapted = tuple(SimpleNamespace(text=text, evidence_ids=tuple(cites)) for text, cites in claims)
    return observer.observe_summary_language(adapted, evidence_spans=spans)


def test_observer_identity_declares_unicode_script_detector():
    identity = observer.language_observer_identity()
    assert identity["schema_version"] == "narrative-language-observer/2-unicode"
    assert identity["detector"] == "unicode-script/1"


def test_matching_english_and_chinese_scripts_are_compatible():
    en = observe({"english": EN_SOURCE}, [(EN_OUTPUT, ["english"])])
    assert (en.state, en.output_family, en.source_families, en.prose_claims) == (
        "compatible", "en", ("en",), 1,
    )
    zh = observe({"chinese": ZH_SOURCE}, [(ZH_OUTPUT, ["chinese"])])
    assert (zh.state, zh.output_family, zh.source_families, zh.prose_claims) == (
        "compatible", "zh", ("zh",), 1,
    )


def test_cross_script_translation_is_observed_as_different():
    zh_on_en = observe({"english": EN_SOURCE}, [(ZH_OUTPUT, ["english"])])
    assert (zh_on_en.state, zh_on_en.output_family, zh_on_en.source_families, zh_on_en.prose_claims) == (
        "different", "zh", ("en",), 1,
    )
    en_on_zh = observe({"chinese": ZH_SOURCE}, [(EN_OUTPUT, ["chinese"])])
    assert (en_on_zh.state, en_on_zh.output_family, en_on_zh.source_families, en_on_zh.prose_claims) == (
        "different", "en", ("zh",), 1,
    )


def test_short_tokens_unknown_spans_and_empty_prose_are_uncertain():
    short = observe({"english": EN_SOURCE}, [("TOP TOY 276", ["english"])])
    assert (short.state, short.output_family, short.prose_claims) == ("uncertain", None, 1)

    unknown = observe({"english": EN_SOURCE}, [(EN_OUTPUT, ["missing"])])
    assert (unknown.state, unknown.output_family, unknown.source_families, unknown.prose_claims) == (
        "uncertain", None, (), 0,
    )

    empty = observe({"english": EN_SOURCE}, [("   ", ["english"])])
    assert (empty.state, empty.output_family, empty.prose_claims) == ("uncertain", None, 0)


def test_bilingual_cited_sources_support_either_script_family():
    result = observe(
        {"english": EN_SOURCE, "chinese": ZH_SOURCE},
        [(ZH_OUTPUT, ["english", "chinese"])],
    )
    assert (result.state, result.output_family, result.source_families) == (
        "compatible", "zh", ("en", "zh"),
    )
