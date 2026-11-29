"""Controlled parser/real catalog tests for a native source-identity proof.

Ported from the dashboard-B33/CANONICAL candidate (`385cee72b`).  The seam
below substitutes only an existing source-facts lookup for parser tests;
actual SourceVersionReader and assertions have separate contract tests.
The full-stack test (real catalog + legacy link + canonical browser) stays
with the T-CANON/T-B33 port of those modules and is not duplicated here.
"""

from __future__ import annotations

from dataclasses import asdict
from types import SimpleNamespace

import pytest

from company_wiki.source_catalog.cn_primary_issuer import (
    PrimaryIssuerUnavailable,
    extract_cn_issuer,
    valid_uscc,
    validate_quote,
)
from company_wiki.source_catalog.security_identity import (
    CNINFO_STOCK_URL,
    SecurityMasterStore,
    SecurityRecord,
)
from company_wiki.source_catalog.source_reader import SourceRef

REF = SourceRef(
    document_id="controlled-document",
    source_id="controlled-source",
    content_sha256="a" * 64,
    byte_size=300,
    mime_type="application/pdf",
    schema_version="2.0",
)
NAME = "受控半导体设备（上海）股份有限公司"
USCC = "913101157626272806"
REGISTRATION = (
    NAME + "(以下简称本公司)的前身为" + NAME.removesuffix("股份有限公司") + "有限公司"
    "(以下简称原公司)由ControlledInc.Asia(以下简称受控亚洲)于2004年5月31日在中华人民共和国上海市成立。"
    "根据原公司全体股东于2018年12月20日签署的《"
    + NAME
    + "创立大会暨2018年第一次临时股东大会决议》，本公司整体改制变更为股份有限公司。"
    "于2018年12月21日取得新营业执照，统一社会信用代码为" + USCC
)
PAGES = [
    "公司基本情况公司的中文名称"
    + NAME
    + "公司的中文简称受控公司公司的外文名称Controlled",
    "公司股票简况股票代码变更前股票简称A股上海证券交易所科创板受控公司688012不适用",
    REGISTRATION,
]

META = {"market": "CN", "document_kind": "annual_report", "security_id": "688012"}


def test_cn_identity_proof_consumes_complete_pages_through_the_parser_owner(monkeypatch):
    import company_wiki.source_catalog.cn_primary_issuer as issuer

    calls = []

    def parse(data, *, max_pages, max_text_characters):
        calls.append((data, max_pages, max_text_characters))
        return ("first", "", "third")

    monkeypatch.setattr(issuer, "read_native_pdf_pages", parse, raising=False)
    assert issuer.pdf_text_pages(b"opaque fixture bytes") == ["first", "", "third"]
    assert calls == [(b"opaque fixture bytes", issuer.MAX_PAGES, issuer.MAX_TEXT_CHARACTERS)]


class Catalog:
    def __init__(self, path):
        self.config = SimpleNamespace(catalog_dir=path)
        self.assertion_rows = [{
            "assertion_id": "controlled-assertion",
            "content_sha256": REF.content_sha256,
            "evidence_basis": "source-facts",
            "supersedes_assertion_id": None,
        }]
        self.reader = SimpleNamespace(
            assertions=SimpleNamespace(visible_verified=self.visible_assertions)
        )

    def visible_assertions(self, identity, *, by_document, reader, current_epoch, active_cohorts):
        assert identity == REF.source_id and not by_document and reader == "steady"
        assert current_epoch is None and not active_cohorts
        return self.assertion_rows


def make_catalog(tmp_path):
    catalog = Catalog(tmp_path)
    record = SecurityRecord(
        canonical_name="受控公司",
        market="CN",
        exchange="SSE",
        ticker="688012",
        security_id="688012",
        aliases=(),
        active=True,
        source_name="cninfo",
        source_url=CNINFO_STOCK_URL,
        source_record_id="controlled-official-record",
        identifiers={"org_id": "controlled"},
    )
    SecurityMasterStore(tmp_path / "security_master").write_market(
        "CN", [record], retrieved_at="2026-01-01T00:00:00Z", sources=(CNINFO_STOCK_URL,)
    )
    return catalog


def extract(catalog, pages=PAGES, metadata=META):
    return extract_cn_issuer(catalog, REF, pages=pages, metadata=metadata)


def test_uscc_checksum_and_quote_ambiguity():
    assert valid_uscc(USCC)
    assert not valid_uscc(USCC[:-1] + "7")
    assert not valid_uscc("Z" * 18)
    assert not valid_uscc("0" * 18)
    assert validate_quote(["2024202420242024"], "202420242024")["state"] == "ambiguous"
    value = validate_quote(
        ["首段这是 实际\n唯一完整引用文字用于定位。"],
        "这是实际唯一完整引用文字用于定位。",
    )
    assert value["state"] == "verified" and value["physical_page"] == 1
    assert value["locator"]["page_kind"] == "physical"
    assert (
        validate_quote(
            ["这是实际唯一完整引用文字用于定位。"] * 2,
            "这是实际唯一完整引用文字用于定位。",
        )["state"]
        == "ambiguous"
    )
    assert (
        validate_quote(["not present"], "这是实际唯一完整引用文字用于定位。")["state"]
        == "not_found"
    )


def test_complete_primary_proof(tmp_path):
    value = extract(make_catalog(tmp_path))
    assert value["state"] == "verified" and value["key"] == {
        "namespace": "cn.uscc",
        "value": USCC,
    }
    assert value["legal_name"] == NAME and value["source_ref"] == asdict(REF)
    assert value["assertion_id"] == "controlled-assertion"
    assert value["evidence"][2]["locator"]["value"] == "3"
    assert "private" not in str(value)


@pytest.mark.parametrize(
    "pages,metadata",
    [
        (PAGES[:2], META),
        (PAGES[:2] + [PAGES[2].replace(USCC, USCC[:-1] + "7")], META),
        (
            PAGES[:2] + [PAGES[2].replace("本公司整体改制", "本公司子公司整体改制")],
            META,
        ),
        (PAGES[:2] + [PAGES[2].replace(NAME, "同业股份有限公司")], META),
        (
            PAGES[:2]
            + [
                PAGES[2].replace(
                    "本公司整体改制",
                    "控股股东同业控股有限公司(以下简称本公司)的登记资料如下。本公司整体改制",
                )
            ],
            META,
        ),
        (PAGES, {**META, "security_id": "688013"}),
        (PAGES, {**META, "market": "US"}),
        ([PAGES[0].replace("受控公司", "不同公司"), *PAGES[1:]], META),
        (
            [PAGES[0] + "公司的中文名称同业股份有限公司公司的中文简称同业", *PAGES[1:]],
            META,
        ),
    ],
)
def test_forged_ambiguous_or_peer_scope_refuses(tmp_path, pages, metadata):
    with pytest.raises(PrimaryIssuerUnavailable):
        extract(make_catalog(tmp_path), pages, metadata)


def test_missing_official_cache_and_source_facts_refuse(tmp_path):
    catalog = Catalog(tmp_path)
    with pytest.raises(PrimaryIssuerUnavailable, match="cache_unavailable"):
        extract(catalog)
    catalog = make_catalog(tmp_path)
    catalog.assertion_rows.clear()
    with pytest.raises(PrimaryIssuerUnavailable, match="source_facts_missing"):
        extract(catalog)


# ---------------------------------------------------------------------------
# Periodic-report registration shape
#
# An annual/semi-annual report states the same registration facts in its own
# "公司基本情况" section without the prospectus' 创立大会 narrative.  The proof
# accepts that shape under the same gates: the document is already identified as
# this issuer by the name/listing table, the passage must be first person and
# inside that section, and the licence number must sit on the same or the next
# page.  Checksum, official master and abbreviation agreement are unchanged.
# ---------------------------------------------------------------------------

PERIODIC_PAGES = [
    PAGES[0],
    PAGES[1],
    "三、公司基本情况1.公司概况√适用□不适用本公司前身为"
    + NAME.removesuffix("股份有限公司")
    + "有限公司，系由ControlledInc.Asia于2004年5月31日在江苏省成立的中外合资经营企业。"
    "经过数次股权变更，本公司变更为外商独资企业。",
    "于2017年3月1日本公司换领了统一社会信用代码为" + USCC + "的营业执照，现法定代表人为受控。",
]


def test_periodic_report_registration_proof(tmp_path):
    value = extract(make_catalog(tmp_path), PERIODIC_PAGES)
    assert value["state"] == "verified"
    assert value["key"] == {"namespace": "cn.uscc", "value": USCC}
    # The licence number sits on the page after the narrative: the locator must
    # name that page, not the page the sentence started on.
    assert value["evidence"][2]["locator"]["value"] == "4"


def test_periodic_report_requires_the_issuer_basic_information_section(tmp_path):
    pages = list(PERIODIC_PAGES)
    pages[2] = pages[2].replace("公司基本情况", "经营情况讨论").replace("公司概况", "概述")
    with pytest.raises(PrimaryIssuerUnavailable, match="registration"):
        extract(make_catalog(tmp_path), pages)


def test_periodic_report_requires_licence_on_same_or_next_page(tmp_path):
    pages = [*PERIODIC_PAGES[:3], "本页为无关的行业概述，不涉及登记信息。", PERIODIC_PAGES[3]]
    with pytest.raises(PrimaryIssuerUnavailable, match="registration"):
        extract(make_catalog(tmp_path), pages)


def test_periodic_report_requires_first_person(tmp_path):
    pages = list(PERIODIC_PAGES)
    pages[2] = pages[2].replace("本公司前身为", "该公司前身为")
    with pytest.raises(PrimaryIssuerUnavailable, match="registration"):
        extract(make_catalog(tmp_path), pages)


def test_periodic_report_rejects_invalid_checksum(tmp_path):
    pages = list(PERIODIC_PAGES)
    pages[3] = pages[3].replace(USCC, USCC[:-1] + "7")
    with pytest.raises(PrimaryIssuerUnavailable, match="checksum"):
        extract(make_catalog(tmp_path), pages)
