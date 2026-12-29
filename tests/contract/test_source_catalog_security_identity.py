"""Contracts for fail-closed listed-company security identification."""

from __future__ import annotations

import io
import json
from pathlib import Path


def _record(
    *,
    name: str,
    market: str,
    exchange: str,
    ticker: str,
    aliases: tuple[str, ...] = (),
    identifiers: dict[str, str] | None = None,
    source_record_id: str | None = None,
):
    from company_wiki.source_catalog import SecurityRecord

    return SecurityRecord(
        canonical_name=name,
        market=market,
        exchange=exchange,
        ticker=ticker,
        security_id=ticker,
        aliases=aliases,
        active=True,
        source_name={"CN": "cninfo", "HK": "hkex", "US": "sec_nasdaq"}[market],
        source_url=f"https://official.example/{market.lower()}",
        source_record_id=source_record_id or ticker,
        identifiers=identifiers or {},
    )


def _master(tmp_path: Path):
    from company_wiki.source_catalog import SecurityMasterStore

    store = SecurityMasterStore(tmp_path / "security-master")
    store.write_market(
        "CN",
        (
            _record(
                name="中微公司",
                market="CN",
                exchange="SSE",
                ticker="688012",
                aliases=("中微半导体设备（上海）股份有限公司",),
            ),
            _record(
                name="万科A",
                market="CN",
                exchange="SZSE",
                ticker="000002",
                aliases=("万科", "万科企业股份有限公司"),
            ),
        ),
        retrieved_at="2026-07-19T08:00:00Z",
        sources=("https://www.cninfo.com.cn/new/data/szse_stock.json",),
    )
    store.write_market(
        "HK",
        (
            _record(
                name="小米集团-W",
                market="HK",
                exchange="HKEX",
                ticker="01810",
                aliases=("小米", "小米集团"),
            ),
            _record(
                name="万科企业",
                market="HK",
                exchange="HKEX",
                ticker="02202",
                aliases=("万科",),
            ),
        ),
        retrieved_at="2026-07-19T08:00:00Z",
        sources=("https://www1.hkexnews.hk/ncms/script/eds/activestock_sehk_c.json",),
    )
    store.write_market(
        "US",
        (
            _record(
                name="Advanced Micro Devices, Inc.",
                market="US",
                exchange="NASDAQ",
                ticker="AMD",
                aliases=("Advanced Micro Devices", "超威半导体"),
                source_record_id="0000002488",
            ),
        ),
        retrieved_at="2026-07-19T08:00:00Z",
        sources=(
            "https://www.sec.gov/files/company_tickers.json",
            "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt",
        ),
    )
    return store


def test_identity_resolver_handles_three_markets_and_ticker_variants(tmp_path):
    from company_wiki.source_catalog import IdentityStatus, SecurityIdentityResolver

    resolver = SecurityIdentityResolver(_master(tmp_path).load())

    cn = resolver.identify("中微半导体设备上海股份有限公司")
    hk = resolver.identify("1810.HK")
    us = resolver.identify("amd")

    assert cn.status is IdentityStatus.RESOLVED
    assert cn.resolved.canonical_name == "中微公司"
    assert cn.resolved.market == "CN"
    assert cn.resolved.exchange == "SSE"
    assert cn.resolved.security_id == "688012"
    assert cn.resolved.match_basis == "alias_exact"
    assert hk.status is IdentityStatus.RESOLVED
    assert hk.resolved.security_id == "01810"
    assert hk.resolved.match_basis == "ticker_exact"
    assert us.status is IdentityStatus.RESOLVED
    assert us.resolved.security_id == "AMD"
    assert us.resolved.match_basis == "ticker_exact"


def test_exchange_hints_bind_hkex_labels_and_mic_without_widening_market(tmp_path):
    from company_wiki.source_catalog import IdentityStatus, SecurityIdentityResolver

    store = _master(tmp_path)
    store.write_market(
        "CN",
        (_record(name="宁德时代", market="CN", exchange="SZSE", ticker="300750"),),
        retrieved_at="2026-11-21T00:00:00Z",
        sources=("https://www.cninfo.com.cn/new/data/szse_stock.json",),
    )
    resolver = SecurityIdentityResolver(store.load())

    for exchange in ("SEHK", "HKEX", "XHKG"):
        hk = resolver.identify("1810.HK", market="HK", exchange=exchange)
        assert hk.status is IdentityStatus.RESOLVED
        assert hk.resolved is not None and hk.resolved.security_id == "01810"
        assert hk.resolved.exchange == "HKEX" and hk.exchange_hint == exchange
    cn = resolver.identify("300750", market="CN", exchange="SZSE")
    assert cn.status is IdentityStatus.RESOLVED
    assert cn.resolved is not None and cn.resolved.security_id == "300750"
    for ticker, market, exchange in (("01810", "HK", "SZSE"), ("01810", "CN", "SEHK"),
                                     ("300750", "CN", "SSE"), ("300750", "CN", "XHKG")):
        conflict = resolver.identify(ticker, market=market, exchange=exchange)
        assert conflict.status is IdentityStatus.CONFLICT and conflict.resolved is None


def test_identity_resolver_is_fail_closed_for_ambiguity_conflict_and_low_confidence(
    tmp_path,
):
    from company_wiki.source_catalog import IdentityStatus, SecurityIdentityResolver

    resolver = SecurityIdentityResolver(_master(tmp_path).load())

    ambiguous = resolver.identify("万科")
    cn = resolver.identify("万科", market="CN")
    conflict = resolver.identify("AMD", market="CN")
    weak = resolver.identify("微米公司")
    missing = resolver.identify("不存在的上市公司")

    assert ambiguous.status is IdentityStatus.AMBIGUOUS
    assert [(item.market, item.security_id) for item in ambiguous.candidates] == [
        ("CN", "000002"),
        ("HK", "02202"),
    ]
    assert cn.status is IdentityStatus.RESOLVED
    assert cn.resolved.security_id == "000002"
    assert conflict.status is IdentityStatus.CONFLICT
    assert conflict.resolved is None
    assert conflict.candidates[0].market == "US"
    assert weak.status is not IdentityStatus.RESOLVED
    assert missing.status is IdentityStatus.MISSING


def test_identity_resolver_allows_only_unique_strong_fuzzy_matches(tmp_path):
    from company_wiki.source_catalog import IdentityStatus, SecurityIdentityResolver

    resolver = SecurityIdentityResolver(_master(tmp_path).load())
    result = resolver.identify("Advanced Micro Device")

    assert result.status is IdentityStatus.RESOLVED
    assert result.resolved.security_id == "AMD"
    assert result.resolved.match_basis == "strong_fuzzy"
    assert result.resolved.score >= 0.92


def test_standalone_identify_cli_emits_machine_readable_result(tmp_path, capsys):
    from company_wiki.source_catalog.identity_cli import main

    store = _master(tmp_path)
    assert main(["--cache-dir", str(store.cache_dir), "小米"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "resolved"
    assert payload["resolved"]["canonical_name"] == "小米集团-W"
    assert payload["resolved"]["market"] == "HK"
    assert payload["resolved"]["exchange"] == "HKEX"
    assert payload["resolved"]["ticker"] == "01810"


def test_source_market_alias_projection_uses_only_that_market_snapshot(tmp_path):
    from company_wiki.source_catalog import SecurityIdentityResolver, SecurityMasterStore

    store = SecurityMasterStore(tmp_path / "source-market-master")
    store.write_market(
        "HK",
        (_record(name="示例集团", market="HK", exchange="HKEX",
                 ticker="09988", aliases=("EXAMPLE", "Example HK"),
                 identifiers={"lei": "5493001NTNQJDH60PM02"}),),
        retrieved_at="2026-11-09T00:00:00Z", sources=("https://official.example/hk",),
    )
    store.write_market(
        "US",
        (_record(name="Example Holdings", market="US", exchange="NYSE",
                 ticker="EXM", aliases=("EXAMPLE", "Example US"),
                 identifiers={"lei": "5493001NTNQJDH60PM02"}),),
        retrieved_at="2026-11-09T00:00:00Z", sources=("https://official.example/us",),
    )

    hk_tokens = store.issuer_identity_tokens("EXAMPLE", market="HK")

    assert {"example", "09988", "examplehk"}.issubset(hk_tokens)
    assert "exm" not in hk_tokens and "exampleus" not in hk_tokens
    resolver = SecurityIdentityResolver(store.load(markets=("CN", "HK", "US")))
    hk_identity = resolver.identify("EXAMPLE", market="HK").resolved
    us_identity = resolver.identify("EXAMPLE", market="US").resolved
    assert hk_identity is not None and us_identity is not None
    assert hk_identity.issuer_link_id is not None
    assert hk_identity.issuer_link_id == us_identity.issuer_link_id


def test_cross_market_link_is_not_inferred_from_shared_names_or_aliases(tmp_path):
    from company_wiki.source_catalog import SecurityIdentityResolver, SecurityMasterStore

    store = SecurityMasterStore(tmp_path / "name-only-master")
    store.write_market(
        "HK",
        (_record(name="Same Official Name Limited", market="HK", exchange="HKEX",
                 ticker="09988", aliases=("EXAMPLE",)),),
        retrieved_at="2026-11-09T00:00:00Z", sources=("https://official.example/hk",),
    )
    store.write_market(
        "US",
        (_record(name="Same Official Name Limited", market="US", exchange="NYSE",
                 ticker="EXM", aliases=("EXAMPLE",)),),
        retrieved_at="2026-11-09T00:00:00Z", sources=("https://official.example/us",),
    )

    resolver = SecurityIdentityResolver(store.load(markets=("HK", "US")))

    assert resolver.identify("EXAMPLE", market="HK").resolved.issuer_link_id is None
    assert resolver.identify("EXM", market="US").resolved.issuer_link_id is None


def test_cross_market_link_does_not_spread_through_an_alias_chain(tmp_path):
    from company_wiki.source_catalog import SecurityIdentityResolver, SecurityMasterStore

    store = SecurityMasterStore(tmp_path / "alias-chain-master")
    lei = "5493001NTNQJDH60PM02"
    store.write_market(
        "HK",
        (_record(name="Issuer One Limited", market="HK", exchange="HKEX",
                 ticker="00001", aliases=("BRIDGE-ONE",), identifiers={"lei": lei}),),
        retrieved_at="2026-11-09T00:00:00Z", sources=("https://official.example/hk",),
    )
    store.write_market(
        "US",
        (_record(name="Issuer One Limited", market="US", exchange="NYSE",
                 ticker="ONE", aliases=("BRIDGE-ONE", "BRIDGE-TWO"), identifiers={"lei": lei}),),
        retrieved_at="2026-11-09T00:00:00Z", sources=("https://official.example/us",),
    )
    store.write_market(
        "CN",
        (_record(name="Issuer Three Limited", market="CN", exchange="SSE",
                 ticker="600001", aliases=("BRIDGE-TWO",)),),
        retrieved_at="2026-11-09T00:00:00Z", sources=("https://official.example/cn",),
    )

    resolver = SecurityIdentityResolver(store.load(markets=("CN", "HK", "US")))

    linked = resolver.identify("00001", market="HK").resolved
    unrelated = resolver.identify("600001", market="CN").resolved
    assert linked is not None and linked.issuer_link_id is not None
    assert unrelated is not None and unrelated.issuer_link_id is None


def test_cross_market_link_rejects_malformed_lei(tmp_path):
    from company_wiki.source_catalog import SecurityIdentityResolver, SecurityMasterStore

    store = SecurityMasterStore(tmp_path / "malformed-lei-master")
    store.write_market(
        "HK",
        (_record(name="Issuer One Limited", market="HK", exchange="HKEX",
                 ticker="00001", identifiers={"lei": "5493001NTNQJDH60PM03"}),),
        retrieved_at="2026-11-09T00:00:00Z", sources=("https://official.example/hk",),
    )
    store.write_market(
        "US",
        (_record(name="Issuer One Limited", market="US", exchange="NYSE",
                 ticker="ONE", identifiers={"lei": "5493001NTNQJDH60PM03"}),),
        retrieved_at="2026-11-09T00:00:00Z", sources=("https://official.example/us",),
    )

    identity = SecurityIdentityResolver(store.load(markets=("HK", "US"))).identify(
        "ONE", market="US"
    ).resolved

    assert identity is not None and identity.issuer_link_id is None


def test_identity_link_extension_versions_the_response_without_changing_snapshots(tmp_path):
    from company_wiki.source_catalog import SecurityIdentityResolver, SecurityMasterStore

    lei = "5493001NTNQJDH60PM02"
    store = SecurityMasterStore(tmp_path / "versioned-identity-master")
    store.write_market(
        "HK",
        (_record(name="Issuer One Limited", market="HK", exchange="HKEX",
                 ticker="00001", identifiers={"lei": lei}),),
        retrieved_at="2026-11-09T00:00:00Z", sources=("https://official.example/hk",),
    )
    store.write_market(
        "US",
        (_record(name="Issuer One Limited", market="US", exchange="NYSE",
                 ticker="ONE", identifiers={"lei": lei}),),
        retrieved_at="2026-11-09T00:00:00Z", sources=("https://official.example/us",),
    )

    result = SecurityIdentityResolver(store.load(markets=("HK", "US"))).identify(
        "ONE", market="US",
    ).to_dict()
    us_snapshot = json.loads(store.path_for("US").read_text(encoding="utf-8"))

    assert result["schema_version"] == "1.1"
    assert result["resolved"]["issuer_link_id"].startswith("issuer-link-v1:")
    assert us_snapshot["schema_version"] == "1.0"
    assert "issuer_link_id" not in us_snapshot["records"][0]


def test_link_is_bound_to_each_exact_listing_not_only_issuer_name(tmp_path):
    from company_wiki.source_catalog import SecurityIdentityResolver, SecurityMasterStore

    lei = "5493001NTNQJDH60PM02"
    store = SecurityMasterStore(tmp_path / "listing-scoped-lei-master")
    store.write_market(
        "HK",
        (
            _record(name="Same Issuer Limited", market="HK", exchange="HKEX",
                    ticker="00001", identifiers={"lei": lei}),
            _record(name="Same Issuer Limited", market="HK", exchange="HKEX",
                    ticker="00002"),
        ),
        retrieved_at="2026-11-09T00:00:00Z", sources=("https://official.example/hk",),
    )
    store.write_market(
        "US",
        (_record(name="Same Issuer Limited", market="US", exchange="NYSE",
                 ticker="SAME", identifiers={"lei": lei}),),
        retrieved_at="2026-11-09T00:00:00Z", sources=("https://official.example/us",),
    )

    resolver = SecurityIdentityResolver(store.load(markets=("HK", "US")))
    proved_listing = resolver.identify("00001", market="HK").resolved
    unproved_same_name = resolver.identify("00002", market="HK").resolved

    assert proved_listing is not None and proved_listing.issuer_link_id is not None
    assert unproved_same_name is not None and unproved_same_name.issuer_link_id is None


def test_shared_alias_in_source_market_is_not_an_identity_anchor(tmp_path):
    from company_wiki.source_catalog import SecurityIdentityResolver, SecurityMasterStore

    store = SecurityMasterStore(tmp_path / "shared-alias-master")
    store.write_market(
        "HK",
        (
            _record(name="Issuer One Holdings", market="HK", exchange="HKEX",
                    ticker="00001", aliases=("SHARED",)),
            _record(name="Issuer Two Holdings", market="HK", exchange="HKEX",
                    ticker="00002", aliases=("SHARED",)),
        ),
        retrieved_at="2026-11-09T00:00:00Z", sources=("https://official.example/hk",),
    )

    assert store.issuer_identity_tokens("SHARED", market="HK") == ()
    scoped_tokens = store.issuer_identity_tokens("SHARED", market="HK", security_id="00001")
    assert {"issueroneholdings", "00001"}.issubset(scoped_tokens)
    assert "shared" not in scoped_tokens
    assert store.issuer_identity_tokens(
        "SHARED", market="HK", security_id="09999"
    ) == ()
    master = store.load(markets=("HK",))
    resolver = SecurityIdentityResolver(master)
    canonical_identity = resolver.identify("Issuer One Holdings", market="HK").resolved
    assert canonical_identity is not None
    assert canonical_identity.issuer_link_id is None


def test_exact_security_disambiguates_only_names_or_codes_owned_by_that_issuer(tmp_path):
    from company_wiki.source_catalog import SecurityMasterStore

    store = SecurityMasterStore(tmp_path / "scoped-master")
    store.write_market(
        "HK",
        (
            _record(name="Issuer One", market="HK", exchange="HKEX", ticker="00001"),
            _record(name="Issuer Two", market="HK", exchange="HKEX",
                    ticker="00002", aliases=("OTHER_SHARED",)),
            _record(name="Issuer Three", market="HK", exchange="HKEX",
                    ticker="00003", aliases=("OTHER_SHARED",)),
        ),
        retrieved_at="2026-11-09T00:00:00Z", sources=("https://official.example/hk",),
    )
    for entity in ("Unlisted Name", "OTHER_SHARED"):
        tokens = store.issuer_identity_tokens(entity, market="HK", security_id="00001")
        assert "issuerone" not in tokens
        assert "00001" not in tokens
    tokens = store.issuer_identity_tokens("1", market="HK", security_id="00001")
    assert {"issuerone", "00001"}.issubset(tokens)


def test_cross_market_identify_refuses_an_incomplete_master(tmp_path, capsys):
    from company_wiki.source_catalog import SecurityMasterStore
    from company_wiki.source_catalog.identity_cli import main

    store = SecurityMasterStore(tmp_path / "partial-master")
    store.write_market(
        "US",
        (
            _record(
                name="Advanced Micro Devices, Inc.",
                market="US",
                exchange="NASDAQ",
                ticker="AMD",
            ),
        ),
        retrieved_at="2026-07-19T08:00:00Z",
        sources=("https://www.sec.gov/files/company_tickers.json",),
    )

    assert main(["--cache-dir", str(store.cache_dir), "AMD"]) == 1

    error = json.loads(capsys.readouterr().err)
    assert error["error_type"] == "fatal"
    assert "CN" in error["error"] and "HK" in error["error"]


def test_source_resolve_identifies_company_before_opening_catalog(tmp_path, capsys):
    from company_wiki.source_catalog import catalog_command as cli

    project = tmp_path / "project"
    root = project / "companies"
    root.mkdir(parents=True)
    config = project / "config" / "source_catalog.yaml"
    config.parent.mkdir()
    config.write_text(
        """schema_version: '1.0'
catalog_dir: '${PROJECT_ROOT}/.source_catalog'
roots:
  - root_id: company_raw
    path: '${PROJECT_ROOT}/companies'
    kind: company_raw
    priority: 10
""",
        encoding="utf-8",
    )
    store = _master(tmp_path)

    exit_code = cli.main(
        [
            "--config",
            str(config),
            "resolve",
            "--company-query",
            "万科",
            "--identity-cache-dir",
            str(store.cache_dir),
            "--document-kind",
            "annual_report",
            "--as-of-date",
            "2026-07-19",
        ]
    )

    error = json.loads(capsys.readouterr().err)
    assert exit_code == 1
    assert error["error_type"] == "fatal"
    assert "ambiguous" in error["error"]
    assert not (project / ".source_catalog" / "catalog.sqlite3").exists()


def _workbook_bytes() -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["List of Securities"])
    sheet.append(["Stock Code", "Name of Securities", "Category", "Sub-Category"])
    sheet.append([1810, "XIAOMI-W", "Equity", "Equity Securities (Main Board)"])
    sheet.append(
        [2800, "TRACKER FUND", "Exchange Traded Products", "Exchange Traded Funds"]
    )
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_refresh_is_market_isolated_filters_hk_non_equity_and_preserves_stale_cache(
    tmp_path,
):
    from company_wiki.source_catalog import (
        CNINFO_STOCK_URL,
        HKEX_ACTIVE_STOCK_URL,
        HKEX_INACTIVE_STOCK_URL,
        HKEX_SECURITIES_URL,
        NASDAQ_LISTED_URL,
        NASDAQ_OTHER_LISTED_URL,
        SEC_TICKER_URL,
        OfficialSecurityMasterRefresher,
    )

    store = _master(tmp_path)
    payloads = {
        HKEX_ACTIVE_STOCK_URL: json.dumps(
            [{"c": "01810", "n": "小米集團－Ｗ", "s": "1810"}], ensure_ascii=False
        ).encode(),
        HKEX_INACTIVE_STOCK_URL: b"[]",
        HKEX_SECURITIES_URL: _workbook_bytes(),
        SEC_TICKER_URL: json.dumps(
            {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}}
        ).encode(),
        NASDAQ_LISTED_URL: (
            "Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares\n"
            "AAPL|Apple Inc. - Common Stock|Q|N|N|100|N|N\n"
            "File Creation Time: 20260719000000\n"
        ).encode(),
        NASDAQ_OTHER_LISTED_URL: (
            "ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol\n"
            "File Creation Time: 20260719000000\n"
        ).encode(),
    }

    def fetch(url: str) -> bytes:
        if url == CNINFO_STOCK_URL:
            raise OSError("simulated CNINFO DNS failure")
        return payloads[url]

    report = OfficialSecurityMasterRefresher(
        store,
        fetch_bytes=fetch,
        minimum_records={"CN": 1, "HK": 1, "US": 1},
    ).refresh(markets=("CN", "HK", "US"))

    assert report["CN"]["status"] == "stale_cache"
    assert report["HK"]["status"] == "refreshed"
    assert report["HK"]["records"] == 1
    assert report["US"]["status"] == "refreshed"
    assert store.load(markets=("CN",)).records[0].ticker == "688012"
    hk_records = store.load(markets=("HK",)).records
    assert [item.ticker for item in hk_records] == ["01810"]
    assert "小米" in hk_records[0].aliases
    us_records = store.load(markets=("US",)).records
    assert [item.ticker for item in us_records] == ["AAPL"]


def test_refresh_below_market_floor_preserves_existing_snapshot(tmp_path):
    from company_wiki.source_catalog import (
        CNINFO_STOCK_URL,
        OfficialSecurityMasterRefresher,
    )

    store = _master(tmp_path)
    existing_path = store.path_for("CN")
    existing_payload = existing_path.read_bytes()

    def fetch(url: str) -> bytes:
        assert url == CNINFO_STOCK_URL
        return json.dumps(
            {
                "stockList": [
                    {"code": "600000", "zwjc": "PFBANK", "orgId": "gssz0000001"}
                ]
            }
        ).encode()

    report = OfficialSecurityMasterRefresher(
        store,
        fetch_bytes=fetch,
        minimum_records={"CN": 2, "HK": 1, "US": 1},
    ).refresh(markets=("CN",))

    assert report["CN"]["status"] == "stale_cache"
    assert "minimum is 2" in report["CN"]["error"]
    assert existing_path.read_bytes() == existing_payload


def test_cn_refresh_admits_szse_302_rename_successor_codes(tmp_path):
    """SZSE 302-prefix ChiNext codes (first user: 302132 中航成飞, renamed
    from 300114 中航电测 effective 2025-02-17 under the same legal entity)
    must survive the cninfo parse: the old and new rows share one orgId and
    both stay resolvable after a refresh."""
    from company_wiki.source_catalog import (
        CNINFO_STOCK_URL,
        IdentityStatus,
        OfficialSecurityMasterRefresher,
        SecurityIdentityResolver,
        load_identity_master,
    )

    store = _master(tmp_path)
    payload = json.dumps(
        {
            "stockList": [
                {
                    "code": "302132",
                    "zwjc": "中航成飞",
                    "pinyin": "zhcf",
                    "category": "A股",
                    "orgId": "9900013408",
                },
                {
                    "code": "300114",
                    "zwjc": "中航电测",
                    "pinyin": "zhdc",
                    "category": "A股",
                    "orgId": "9900013408",
                },
            ]
        },
        ensure_ascii=False,
    ).encode()

    def fetch(url: str) -> bytes:
        assert url == CNINFO_STOCK_URL
        return payload

    report = OfficialSecurityMasterRefresher(
        store,
        fetch_bytes=fetch,
        minimum_records={"CN": 1, "HK": 1, "US": 1},
    ).refresh(markets=("CN",))

    assert report["CN"]["status"] == "refreshed"
    assert report["CN"]["records"] == 2
    master = load_identity_master(store, market="CN")
    resolved = {
        record.ticker: record
        for record in master.records
        if record.ticker in ("302132", "300114")
    }
    assert set(resolved) == {"302132", "300114"}
    assert resolved["302132"].canonical_name == "中航成飞"
    assert resolved["302132"].exchange == "SZSE"
    assert resolved["300114"].canonical_name == "中航电测"
    assert (
        resolved["302132"].identifiers["org_id"]
        == resolved["300114"].identifiers["org_id"]
        == "9900013408"
    )
    for query, ticker in (("302132", "302132"), ("300114", "300114")):
        result = SecurityIdentityResolver(master).identify(query, market="CN")
        assert result.status is IdentityStatus.RESOLVED
        assert result.resolved.security_id == ticker
        assert result.resolved.match_basis == "ticker_exact"


def test_hk_refresh_uses_standard_transfer_fallback_and_english_aliases(
    tmp_path, monkeypatch
):
    from company_wiki.source_catalog import (
        HKEX_ACTIVE_STOCK_URL,
        HKEX_INACTIVE_STOCK_URL,
        HKEX_SECURITIES_URL,
        HKEX_STANDARD_TRANSFER_URL,
        OfficialSecurityMasterRefresher,
    )
    from company_wiki.source_catalog import security_identity

    store = _master(tmp_path)
    active = [
        {"c": "01810", "n": "Xiaomi Chinese", "s": "1810"},
        {"c": "00700", "n": "Tencent Chinese", "s": "700"},
    ]
    payloads = {
        HKEX_ACTIVE_STOCK_URL: json.dumps(active).encode(),
        HKEX_INACTIVE_STOCK_URL: b"[]",
        HKEX_SECURITIES_URL: _workbook_bytes(),
        HKEX_STANDARD_TRANSFER_URL: b"fake-xls-payload",
    }
    monkeypatch.setattr(
        security_identity,
        "_hk_standard_transfer_codes",
        lambda payload: {"01810": "XIAOMI-W", "00700": "TENCENT"},
        raising=False,
    )

    report = OfficialSecurityMasterRefresher(
        store,
        fetch_bytes=payloads.__getitem__,
        minimum_records={"CN": 1, "HK": 2, "US": 1},
    ).refresh(markets=("HK",))

    assert report["HK"]["status"] == "refreshed"
    assert report["HK"]["records"] == 2
    assert HKEX_STANDARD_TRANSFER_URL in report["HK"]["sources"]
    records = {record.ticker: record for record in store.load(markets=("HK",)).records}
    assert "XIAOMI-W" in records["01810"].aliases
    assert "TENCENT" in records["00700"].aliases


def test_corporate_suffix_equivalence_resolves_the_alibaba_name_family(tmp_path):
    """CWP-1 A1: a query spelled with the long legal form must hit the exact
    path of the short-form official name instead of degrading to fuzzy."""
    from company_wiki.source_catalog import IdentityStatus, SecurityIdentityResolver

    resolver = SecurityIdentityResolver(_master(tmp_path).load())
    us = resolver.identify("Advanced Micro Devices Incorporated")

    assert us.status is IdentityStatus.RESOLVED
    assert us.reason == "one_verified_exact_identity"
    assert us.resolved.security_id == "AMD"
    assert us.resolved.match_basis == "official_name_exact"
    # The stored record is never rewritten by comparison normalization.
    assert us.resolved.canonical_name == "Advanced Micro Devices, Inc."


def test_corporate_suffix_equivalence_applies_to_aliases_too(tmp_path):
    from company_wiki.source_catalog import (
        IdentityStatus,
        SecurityIdentityResolver,
        SecurityMasterStore,
    )

    store = SecurityMasterStore(tmp_path / "suffix-alias-master")
    store.write_market(
        "US",
        (_record(name="Example Holdings Inc", market="US", exchange="NASDAQ",
                 ticker="EXM", aliases=("Example Holdings Limited",)),),
        retrieved_at="2026-11-15T00:00:00Z", sources=("https://official.example/us",),
    )

    result = SecurityIdentityResolver(store.load(markets=("US",))).identify(
        "Example Holdings Ltd"
    )

    assert result.status is IdentityStatus.RESOLVED
    assert result.resolved.match_basis == "alias_exact"
    assert result.resolved.matched_value == "Example Holdings Limited"


def test_distinct_legal_form_suffixes_do_not_auto_resolve_one_another(tmp_path):
    from company_wiki.source_catalog import (
        IdentityStatus,
        SecurityIdentityResolver,
        SecurityMasterStore,
    )

    cases = (
        ("Example Holdings AG", "Example Holdings PLC", "US", "NASDAQ", "EXM"),
        ("Example Holdings SE", "Example Holdings PLC", "US", "NASDAQ", "EXM"),
        ("Example Holdings NV", "Example Holdings PLC", "US", "NASDAQ", "EXM"),
        ("Example Holdings SA", "Example Holdings PLC", "US", "NASDAQ", "EXM"),
        ("Example Holdings LP", "Example Holdings LLP", "US", "NASDAQ", "EXM"),
        ("示例集团控股股份有限公司", "示例集团控股有限公司", "CN", "SSE", "600001"),
        ("示例集团控股股份有限公司", "示例集团控股有限责任公司", "CN", "SSE", "600001"),
    )
    for index, (canonical, query, market, exchange, ticker) in enumerate(cases):
        store = SecurityMasterStore(tmp_path / f"legal-form-master-{index}")
        store.write_market(
            market,
            (_record(
                name=canonical, market=market, exchange=exchange, ticker=ticker,
            ),),
            retrieved_at="2026-11-15T00:00:00Z",
            sources=(f"https://official.example/{market.lower()}",),
        )

        result = SecurityIdentityResolver(store.load(markets=(market,))).identify(query)

        assert result.status is IdentityStatus.AMBIGUOUS, (canonical, query)
        assert result.reason == "fuzzy_candidates_require_user_selection"
        assert result.resolved is None
        assert result.candidates[0].match_basis == "strong_fuzzy"


def test_prc_company_law_alternative_suffixes_compare_as_the_same_form(tmp_path):
    from company_wiki.source_catalog import (
        IdentityStatus,
        SecurityIdentityResolver,
        SecurityMasterStore,
    )

    cases = (
        ("示例集团有限公司", "示例集团有限责任公司"),
        ("示例集团有限公司", "示例集团有限責任公司"),
        ("示例集团股份有限公司", "示例集团股份公司"),
    )
    for index, (canonical, query) in enumerate(cases):
        store = SecurityMasterStore(tmp_path / f"cn-legal-form-master-{index}")
        store.write_market(
            "CN",
            (_record(
                name=canonical,
                market="CN",
                exchange="SSE",
                ticker=f"60000{index}",
            ),),
            retrieved_at="2026-11-15T00:00:00Z",
            sources=("https://official.example/cn",),
        )

        result = SecurityIdentityResolver(store.load(markets=("CN",))).identify(query)

        assert result.status is IdentityStatus.RESOLVED, (canonical, query)
        assert result.resolved.match_basis == "official_name_exact"
        assert result.resolved.canonical_name == canonical


def test_distinct_legal_form_conflict_uses_canonical_name_when_alias_omits_form(
    tmp_path,
):
    from company_wiki.source_catalog import (
        IdentityStatus,
        SecurityIdentityResolver,
        SecurityMasterStore,
    )

    canonical = "Example Global Industrial Holdings with a Very Long Corporate Name AG"
    store = SecurityMasterStore(tmp_path / "legal-form-alias-master")
    store.write_market(
        "US",
        (_record(
            name=canonical,
            market="US",
            exchange="NASDAQ",
            ticker="EXM",
            aliases=("Example Global Industrial Holdings with a Very Long Corporate Name",),
        ),),
        retrieved_at="2026-11-15T00:00:00Z",
        sources=("https://official.example/us",),
    )

    result = SecurityIdentityResolver(store.load(markets=("US",))).identify(
        "Example Global Industrial Holdings with a Very Long Corporate Name PLC"
    )

    assert result.status is IdentityStatus.AMBIGUOUS
    assert result.reason == "fuzzy_candidates_require_user_selection"
    assert result.resolved is None


def test_bare_name_is_not_equated_with_its_suffixed_official_name(tmp_path):
    """The widening must stay conservative: dropping the legal form entirely is
    a different spelling, not a suffix variant, and belongs to fuzzy."""
    from company_wiki.source_catalog import SecurityIdentityResolver, SecurityMasterStore

    store = SecurityMasterStore(tmp_path / "bare-name-master")
    store.write_market(
        "US",
        (_record(name="Example Holdings Ltd", market="US", exchange="NYSE",
                 ticker="EXM"),),
        retrieved_at="2026-11-15T00:00:00Z", sources=("https://official.example/us",),
    )

    result = SecurityIdentityResolver(store.load(markets=("US",))).identify(
        "Example Holdings"
    )

    assert result.resolved is None
    assert all(
        item.match_basis != "official_name_exact" for item in result.candidates
    )


def test_suffix_equivalence_still_fails_closed_on_multiple_exact_candidates(
    tmp_path,
):
    """Two issuers whose names differ only by legal-form spelling must surface
    as an ambiguous exact candidate set, never a silently picked winner."""
    from company_wiki.source_catalog import IdentityStatus, SecurityIdentityResolver, SecurityMasterStore

    store = SecurityMasterStore(tmp_path / "suffix-collision-master")
    store.write_market(
        "US",
        (
            _record(name="Example Holdings Ltd", market="US", exchange="NYSE",
                    ticker="EXM"),
            _record(name="Example Holdings Limited", market="US", exchange="NYSE",
                    ticker="EXM2"),
        ),
        retrieved_at="2026-11-15T00:00:00Z", sources=("https://official.example/us",),
    )

    result = SecurityIdentityResolver(store.load(markets=("US",))).identify(
        "Example Holdings Limited"
    )

    assert result.status is IdentityStatus.AMBIGUOUS
    assert result.reason == "multiple_verified_exact_identities"
    assert sorted(item.security_id for item in result.candidates) == ["EXM", "EXM2"]


def test_ascii_suffixes_require_a_word_boundary_not_a_glued_tail(tmp_path):
    """Differential sweep on the live master (2026-11-15) proved that matching
    glued tails turns ticker-like short aliases into junk keys: alias 'VSE'
    and query 'VSA' both collapsed to 'vplc' via SE/SA stripping and made the
    VSA ticker query ambiguous. ASCII legal forms only canonicalize when they
    are the final whitespace-delimited word of the raw text."""
    from company_wiki.source_catalog import IdentityStatus, SecurityIdentityResolver, SecurityMasterStore

    store = SecurityMasterStore(tmp_path / "word-boundary-master")
    store.write_market(
        "US",
        (
            _record(name="VSE Corp", market="US", exchange="NASDAQ",
                    ticker="VSEC", aliases=("VSE",)),
            _record(name="VisionSys AI Inc", market="US", exchange="NASDAQ",
                    ticker="VSA", aliases=("VisionSys AI",)),
        ),
        retrieved_at="2026-11-15T00:00:00Z", sources=("https://official.example/us",),
    )
    resolver = SecurityIdentityResolver(store.load(markets=("US",)))

    vsa = resolver.identify("VSA")
    glued = resolver.identify("VSE")

    assert vsa.status is IdentityStatus.RESOLVED and vsa.resolved.security_id == "VSA"
    assert glued.status is IdentityStatus.RESOLVED and glued.resolved.match_basis == "alias_exact"


def test_cross_market_dual_listing_exact_candidates_get_the_named_reason(tmp_path):
    """CWP-1 A2: 'BABA' hits the HK alias and the US ticker exactly; both are
    one issuer through a verified link. The response names that dual-listing
    shape so callers can ask for a market, but never picks a side."""
    from company_wiki.source_catalog import IdentityStatus, SecurityIdentityResolver, SecurityMasterStore

    lei = "5493001NTNQJDH60PM02"
    store = SecurityMasterStore(tmp_path / "dual-listing-master")
    store.write_market(
        "HK",
        (_record(name="示例集团－Ｗ", market="HK", exchange="HKEX",
                 ticker="09988", aliases=("BABA",), identifiers={"lei": lei}),),
        retrieved_at="2026-11-15T00:00:00Z", sources=("https://official.example/hk",),
    )
    store.write_market(
        "US",
        (_record(name="Example Group Holding Ltd", market="US", exchange="NYSE",
                 ticker="BABA", identifiers={"lei": lei}),),
        retrieved_at="2026-11-15T00:00:00Z", sources=("https://official.example/us",),
    )

    result = SecurityIdentityResolver(store.load(markets=("HK", "US"))).identify("BABA")

    assert result.status is IdentityStatus.AMBIGUOUS
    assert result.reason == "cross_market_dual_listing_requires_market_selection"
    assert result.resolved is None
    assert [(item.market, item.exchange, item.ticker) for item in result.candidates] == [
        ("HK", "HKEX", "09988"),
        ("US", "NYSE", "BABA"),
    ]
    link_ids = {item.issuer_link_id for item in result.candidates}
    assert len(link_ids) == 1 and None not in link_ids


def test_market_hint_still_resolves_one_side_of_the_dual_listing(tmp_path):
    from company_wiki.source_catalog import IdentityStatus, SecurityIdentityResolver, SecurityMasterStore

    lei = "5493001NTNQJDH60PM02"
    store = SecurityMasterStore(tmp_path / "dual-listing-hint-master")
    store.write_market(
        "HK",
        (_record(name="示例集团－Ｗ", market="HK", exchange="HKEX",
                 ticker="09988", aliases=("BABA",), identifiers={"lei": lei}),),
        retrieved_at="2026-11-15T00:00:00Z", sources=("https://official.example/hk",),
    )
    store.write_market(
        "US",
        (_record(name="Example Group Holding Ltd", market="US", exchange="NYSE",
                 ticker="BABA", identifiers={"lei": lei}),),
        retrieved_at="2026-11-15T00:00:00Z", sources=("https://official.example/us",),
    )
    resolver = SecurityIdentityResolver(store.load(markets=("HK", "US")))

    us = resolver.identify("BABA", market="US")
    hk = resolver.identify("BABA", market="HK")

    assert us.status is IdentityStatus.RESOLVED and us.resolved.security_id == "BABA"
    assert hk.status is IdentityStatus.RESOLVED and hk.resolved.security_id == "09988"


def test_same_market_exact_multiplicity_keeps_the_generic_reason(tmp_path):
    from company_wiki.source_catalog import IdentityStatus, SecurityIdentityResolver, SecurityMasterStore

    store = SecurityMasterStore(tmp_path / "same-market-multi-master")
    store.write_market(
        "HK",
        (
            _record(name="Issuer One Holdings", market="HK", exchange="HKEX",
                    ticker="00001", aliases=("SHARED",)),
            _record(name="Issuer Two Holdings", market="HK", exchange="HKEX",
                    ticker="00002", aliases=("SHARED",)),
        ),
        retrieved_at="2026-11-15T00:00:00Z", sources=("https://official.example/hk",),
    )

    result = SecurityIdentityResolver(store.load(markets=("HK",))).identify("SHARED")

    assert result.status is IdentityStatus.AMBIGUOUS
    assert result.reason == "multiple_verified_exact_identities"


def test_cross_market_exact_multiplicity_without_shared_link_keeps_generic_reason(
    tmp_path,
):
    from company_wiki.source_catalog import IdentityStatus, SecurityIdentityResolver, SecurityMasterStore

    store = SecurityMasterStore(tmp_path / "unlinked-cross-market-master")
    store.write_market(
        "CN",
        (_record(name="万科A", market="CN", exchange="SZSE",
                 ticker="000002", aliases=("万科",)),),
        retrieved_at="2026-11-15T00:00:00Z", sources=("https://official.example/cn",),
    )
    store.write_market(
        "HK",
        (_record(name="万科企业", market="HK", exchange="HKEX",
                 ticker="02202", aliases=("万科",)),),
        retrieved_at="2026-11-15T00:00:00Z", sources=("https://official.example/hk",),
    )

    result = SecurityIdentityResolver(store.load(markets=("CN", "HK"))).identify("万科")

    assert result.status is IdentityStatus.AMBIGUOUS
    assert result.reason == "multiple_verified_exact_identities"


def test_security_master_store_load_caches_by_file_stat_and_invalidates_on_write(
    tmp_path, monkeypatch,
):
    from company_wiki.source_catalog import SecurityMasterStore
    import company_wiki.source_catalog.security_identity as sec_mod

    store = SecurityMasterStore(tmp_path / "cached-master")
    store.write_market(
        "CN",
        (_record(name="示例一", market="CN", exchange="SZSE", ticker="000001"),),
        retrieved_at="2026-11-15T00:00:00Z",
        sources=("https://official.example/cn",),
    )

    parse_calls = 0
    real_loads = sec_mod.json.loads

    def counting_loads(*args, **kwargs):
        nonlocal parse_calls
        parse_calls += 1
        return real_loads(*args, **kwargs)

    monkeypatch.setattr(sec_mod.json, "loads", counting_loads)
    first = store.load(markets=("CN",))
    assert parse_calls >= 1
    first_parse_calls = parse_calls

    # Repeated loads with unchanged mtime_ns/size hit the in-memory cache (zero JSON re-parses).
    second = store.load(markets=("CN",))
    assert second == first
    assert second.records is first.records
    assert parse_calls == first_parse_calls

    # Updating a market file invalidates the cache and reflects the new records.
    store.write_market(
        "CN",
        (
            _record(name="示例一", market="CN", exchange="SZSE", ticker="000001"),
            _record(name="示例二", market="CN", exchange="SSE", ticker="600002"),
        ),
        retrieved_at="2026-11-16T00:00:00Z",
        sources=("https://official.example/cn",),
    )
    third = store.load(markets=("CN",))
    assert third is not first
    assert len(third.records) == 2
    assert parse_calls > first_parse_calls


def test_identity_resolver_allows_single_letter_us_tickers_without_fuzzy_noise(tmp_path):
    import pytest
    from company_wiki.source_catalog import (
        IdentityStatus,
        SecurityIdentityError,
        SecurityIdentityResolver,
        SecurityMasterStore,
    )

    store = SecurityMasterStore(tmp_path / "single-letter-master")
    store.write_market(
        "US",
        (
            _record(
                name="VISA INC.",
                market="US",
                exchange="NYSE",
                ticker="V",
                aliases=("Visa",),
                identifiers={"cik": "0001403161"},
                source_record_id="0001403161",
            ),
            _record(
                name="FORD MOTOR CO",
                market="US",
                exchange="NYSE",
                ticker="F",
                identifiers={"cik": "0000037996"},
                source_record_id="0000037996",
            ),
            _record(
                name="Vanguard Value Corp",
                market="US",
                exchange="NYSE",
                ticker="VVC",
                source_record_id="0009999999",
            ),
        ),
        retrieved_at="2026-12-28T00:00:00Z",
        sources=("https://www.sec.gov/files/company_tickers.json",),
    )
    resolver = SecurityIdentityResolver(store.load(markets=("US",)))

    visa = resolver.identify("V", market="US")
    assert visa.status is IdentityStatus.RESOLVED
    assert visa.resolved is not None
    assert visa.resolved.canonical_name == "VISA INC."
    assert visa.resolved.ticker == "V"
    assert visa.resolved.match_basis == "ticker_exact"

    ford = resolver.identify("F", market="US")
    assert ford.status is IdentityStatus.RESOLVED
    assert ford.resolved is not None
    assert ford.resolved.canonical_name == "FORD MOTOR CO"

    # Unlisted 1-letter uppercase ticker must return MISSING with zero fuzzy noise.
    missing = resolver.identify("Q", market="US")
    assert missing.status is IdentityStatus.MISSING
    assert missing.candidates == ()

    # Cross-market hint on an exact US 1-letter ticker still fails closed as CONFLICT.
    conflict = resolver.identify("V", market="CN")
    assert conflict.status is IdentityStatus.CONFLICT

    # Empty, punctuation, numeric, non-ASCII single-char, and lowercase single-letter queries are rejected.
    for invalid in ("", "   ", "?", "-", "1", "v", "中"):
        with pytest.raises(SecurityIdentityError):
            resolver.identify(invalid, market="US")


def test_fg15_issuer_identity_tokens_accepts_exchange_suffixed_and_prefixed_tickers(tmp_path):
    from company_wiki.source_catalog import SecurityMasterStore
    from company_wiki.source_catalog.security_code import canonical_security_code

    store = SecurityMasterStore(tmp_path / "fg15-master")
    store.write_market(
        "CN",
        (
            _record(
                name="福耀玻璃",
                market="CN",
                exchange="SSE",
                ticker="600660",
                aliases=("福耀玻璃工业集团股份有限公司",),
            ),
            _record(
                name="美的集团",
                market="CN",
                exchange="SZSE",
                ticker="000333",
                aliases=("美的",),
            ),
            _record(
                name="诺思兰德",
                market="CN",
                exchange="BSE",
                ticker="430047",
                aliases=("北京诺思兰德生物技术股份有限公司",),
            ),
        ),
        retrieved_at="2026-12-29T00:00:00Z",
        sources=("https://official.example/cn",),
    )
    store.write_market(
        "HK",
        (
            _record(
                name="福耀玻璃",
                market="HK",
                exchange="HKEX",
                ticker="03606",
                aliases=("FUYAO GLASS",),
            ),
            _record(
                name="腾讯控股",
                market="HK",
                exchange="HKEX",
                ticker="00700",
                aliases=("Tencent",),
            ),
        ),
        retrieved_at="2026-12-29T00:00:00Z",
        sources=("https://official.example/hk",),
    )

    # Market-qualified ticker variants without explicit security_id.
    for query in ("03606.HK", "3606.HK", "3606-hk"):
        tokens = store.issuer_identity_tokens(query, market="HK")
        assert {"03606", "福耀玻璃", "fuyaoglass"}.issubset(tokens)
        assert "600660" not in tokens

    for query, expected_code, expected_name in (
        ("600660.SH", "600660", "福耀玻璃"),
        ("SH600660", "600660", "福耀玻璃"),
        ("000333.SZ", "000333", "美的集团"),
        ("SZ000333", "000333", "美的集团"),
        ("430047.BJ", "430047", "诺思兰德"),
        ("BJ430047", "430047", "诺思兰德"),
    ):
        tokens = store.issuer_identity_tokens(query, market="CN")
        assert {expected_code, expected_name}.issubset(tokens)

    # Market-unscoped explicit exchange-qualified tickers resolve cleanly.
    for query, expected_code in (
        ("03606.HK", "03606"),
        ("3606.HK", "03606"),
        ("600660.SH", "600660"),
        ("000333.SZ", "000333"),
        ("430047.BJ", "430047"),
    ):
        tokens = store.issuer_identity_tokens(query)
        assert expected_code in tokens

    # Bare unpadded HK code without market does not widen without explicit exchange suffix.
    assert store.issuer_identity_tokens("3606") == ("3606",)

    # Explicit code conflict with security_id fails closed.
    assert store.issuer_identity_tokens("03606.HK", market="HK", security_id="00700") == ()
    assert store.issuer_identity_tokens("3606.HK", market="HK", security_id="00700") == ()
    assert store.issuer_identity_tokens("600660.SH", market="CN", security_id="000333") == ()

    # Matching security_id succeeds.
    assert "03606" in store.issuer_identity_tokens("03606.HK", market="HK", security_id="03606")

    # Strict canonical_security_code contract stays untouched.
    assert canonical_security_code("03606.HK", "HK") == "03606.HK"
    assert canonical_security_code("600660.SH", "CN") == "600660.SH"
