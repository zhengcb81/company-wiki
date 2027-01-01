"""Fail-closed listed-company identity resolution backed by official snapshots."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import UTC, datetime
from difflib import SequenceMatcher
from enum import Enum
from functools import lru_cache
import io
import hashlib
import json
import logging
import os
import threading

from pathlib import Path
import re
from typing import Any, Callable, Iterable
import unicodedata

import requests

from company_wiki.atomic_file import atomic_output
from company_wiki.source_contract import normalize_identity_text as normalize_identity_text

from .security_listing_evidence import (
    IssuerListingEvidence,
    ListingEvidenceError,
    encode_evidence,
)

_logger = logging.getLogger(__name__)


SECURITY_IDENTITY_SCHEMA_VERSION = "1.0"
IDENTITY_RESULT_SCHEMA_VERSION = "1.1"
SECURITY_MARKETS = ("CN", "HK", "US")

CNINFO_STOCK_URL = "https://www.cninfo.com.cn/new/data/szse_stock.json"
HKEX_ACTIVE_STOCK_URL = (
    "https://www1.hkexnews.hk/ncms/script/eds/activestock_sehk_c.json"
)
HKEX_INACTIVE_STOCK_URL = (
    "https://www1.hkexnews.hk/ncms/script/eds/inactivestock_sehk_c.json"
)
HKEX_SECURITIES_URL = (
    "https://www.hkex.com.hk/eng/services/trading/securities/"
    "securitieslists/ListOfSecurities.xlsx"
)
HKEX_STANDARD_TRANSFER_URL = (
    "https://www.hkex.com.hk/-/media/HKEX-Market/Services/Trading/Securities/"
    "Securities-Lists/Securities-Using-Standard-Transfer-Form-%28including-GEM%29-"
    "By-Stock-Code-Order/secstkorder.xls"
)
SEC_TICKER_URL = "https://www.sec.gov/files/company_tickers.json"
NASDAQ_LISTED_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt"
NASDAQ_OTHER_LISTED_URL = (
    "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt"
)

_MARKET_ORDER = {market: index for index, market in enumerate(SECURITY_MARKETS)}
_FUZZY_CANDIDATE_THRESHOLD = 0.68
_FUZZY_RESOLVE_THRESHOLD = 0.92
_FUZZY_MARGIN = 0.08
_DEFAULT_MINIMUM_RECORDS = {"CN": 1_000, "HK": 1_000, "US": 1_000}
_HKEX_EXCHANGE_LABELS = frozenset({"HKEX", "SEHK", "XHKG"})


class SecurityIdentityError(ValueError):
    """Raised when security-master data violates the identity contract."""


class SecurityMasterUnavailableError(SecurityIdentityError):
    """Raised when no validated local security-master snapshot is available."""


class SecurityIdentityResolutionError(SecurityIdentityError):
    """Raised when a caller tries to continue without one resolved identity."""

    def __init__(self, result: "IdentityResult"):
        self.result = result
        super().__init__(json.dumps(result.to_dict(), ensure_ascii=False, sort_keys=True))


class IdentityStatus(str, Enum):
    RESOLVED = "resolved"
    AMBIGUOUS = "ambiguous"
    CONFLICT = "conflict"
    MISSING = "missing"


def _required_text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SecurityIdentityError(f"{name} must be non-empty text")
    return value.strip()


def _market(value: Any) -> str:
    market = _required_text(value, "market").upper()
    if market not in SECURITY_MARKETS:
        raise SecurityIdentityError(f"unsupported market: {market}")
    return market


# Corporate-suffix spelling equivalence classes, applied only to exact
# name/alias comparisons. These classes contain abbreviation/expansion pairs
# for the same legal-form token (Ltd/Limited, Inc/Incorporated,
# Corp/Corporation, Co/Company); they do not equate different legal forms.
# Dotted spellings ("Inc.", "Ltd.") lose the dot inside _normalize_text.
# PLC, AG, SE, NV, SA and LP/LLP remain distinct forms. PRC Company Law
# Article 7 gives two alternative name suffixes for each Chinese company type:
# 有限责任公司/有限公司 and 股份有限公司/股份公司. Those pairs compare as the
# same form; a limited-liability form and a joint-stock form do not.
#
# BOUNDARY RULES (proven necessary by a full-master differential sweep,
# 2026-11-15): ASCII legal forms are separate WORDS in real names
# ("BASF SE", "Apple, Inc."), so form detection only considers the final
# whitespace-delimited word; a glued ticker-like token ("VSE", "LANV",
# "LASE") must never lose its tail. Chinese forms are glued to the name and
# are detected longest first. 控股 (holdings) is name material, not a legal
# form suffix; it remains part of the compared stem.
#
# Scope guarantees: this never rewrites stored records or matched_value, the
# ticker comparison stays strictly exact, and the fuzzy path keeps plain
# _normalize_text. A bare name is NOT equal to its suffixed form. If the
# widened comparison admits several exact candidates the resolver still fails
# closed into the ambiguous candidate set.
_CORPORATE_SUFFIX_CLASSES: tuple[tuple[str, ...], ...] = (
    ("ltd", "limited"),
    ("inc", "incorporated"),
    ("corp", "corporation"),
    ("co", "company"),
)
_ASCII_SUFFIX_TO_CANONICAL: dict[str, str] = {
    suffix: classes[0]
    for classes in _CORPORATE_SUFFIX_CLASSES
    for suffix in classes
}
_DISTINCT_ASCII_LEGAL_FORMS = frozenset({"plc", "ag", "se", "nv", "sa", "lp", "llp"})
_ASCII_LEGAL_FORMS = frozenset(_ASCII_SUFFIX_TO_CANONICAL) | _DISTINCT_ASCII_LEGAL_FORMS
_CJK_LEGAL_FORM_CLASSES: tuple[tuple[str, ...], ...] = (
    ("有限责任公司", "有限責任公司", "有限公司"),
    ("股份有限公司", "股份公司"),
)
_CJK_SUFFIX_TO_CANONICAL = {
    suffix: legal_forms[0]
    for legal_forms in _CJK_LEGAL_FORM_CLASSES
    for suffix in legal_forms
}
_CJK_LEGAL_FORM_SUFFIXES = tuple(sorted(
    _CJK_SUFFIX_TO_CANONICAL, key=len, reverse=True,
))


def _canonical_legal_form(form: str) -> str:
    if form.startswith("cjk:"):
        suffix = form.removeprefix("cjk:")
        return f"cjk:{_CJK_SUFFIX_TO_CANONICAL.get(suffix, suffix)}"
    return _ASCII_SUFFIX_TO_CANONICAL.get(form, form)


def _trailing_legal_form(value: str) -> str | None:
    """Return a recognized trailing legal form without conflating its type."""
    normalized = normalize_identity_text(value)
    for suffix in _CJK_LEGAL_FORM_SUFFIXES:
        if len(normalized) > len(suffix) and normalized.endswith(suffix):
            return f"cjk:{suffix}"
    words = value.strip().split()
    word_key = normalize_identity_text(words[-1]) if words else ""
    if word_key in _ASCII_LEGAL_FORMS and len(normalized) > len(word_key):
        return word_key
    return None


def _has_distinct_legal_form_suffixes(left: str, right: str) -> bool:
    left_form = _trailing_legal_form(left)
    right_form = _trailing_legal_form(right)
    if left_form is None or right_form is None:
        return False
    return _canonical_legal_form(left_form) != _canonical_legal_form(right_form)


def _suffix_equivalent_text(value: str) -> str:
    """Return the comparison token with a trailing corporate suffix canonicalized."""
    normalized = normalize_identity_text(value)
    for suffix in _CJK_LEGAL_FORM_SUFFIXES:
        if len(normalized) > len(suffix) and normalized.endswith(suffix):
            cjk_canonical = _CJK_SUFFIX_TO_CANONICAL[suffix]
            return normalized[: -len(suffix)] + cjk_canonical
    last_word = value.strip().split()[-1] if value.strip() else ""
    word_key = normalize_identity_text(last_word)
    ascii_canonical = _ASCII_SUFFIX_TO_CANONICAL.get(word_key)
    if ascii_canonical is not None and len(normalized) > len(word_key):
        return normalized[: -len(word_key)] + ascii_canonical
    return normalized


def _validated_lei(record: SecurityRecord) -> str | None:
    """Return a syntactically and checksum-valid LEI from an official record."""
    candidates = {
        str(value).strip().upper()
        for key, value in record.identifiers.items()
        if normalize_identity_text(key) in {"lei", "issuerlei", "legalentityidentifier", "gleiflei"}
    }
    if len(candidates) != 1:
        return None
    lei = next(iter(candidates))
    if re.fullmatch(r"[A-Z0-9]{18}\d{2}", lei) is None:
        return None
    expanded = "".join(str(ord(char) - 55) if char.isalpha() else char for char in lei)
    return lei if int(expanded) % 97 == 1 else None


@lru_cache(maxsize=1)
def _hk_t2s_converter() -> Any:
    try:
        import opencc
    except ImportError as exc:
        raise SecurityIdentityError(
            "HK security-master refresh requires the catalog extra (opencc)"
        ) from exc
    return opencc.OpenCC("t2s.json")


@lru_cache(maxsize=8_192)
def _hk_simplified(value: str) -> str:
    return str(_hk_t2s_converter().convert(value)).strip()


_EXPLICIT_HK_TICKER_RE = re.compile(r"^([0-9]{1,5})[.:\-]?HK$")
_EXPLICIT_CN_TICKER_RE = re.compile(
    r"^(?:(?:SH|SZ|BJ)[.:\-]?([0-9]{6})|([0-9]{6})[.:\-]?(?:SH|SZ|BJ))$"
)


def _explicit_market_ticker_key(value: str) -> tuple[str, str] | None:
    """Parse explicit exchange-qualified CN/HK tickers without widening bare codes."""
    text = unicodedata.normalize("NFKC", value).strip().upper()
    hk_match = _EXPLICIT_HK_TICKER_RE.fullmatch(text)
    if hk_match is not None:
        return ("HK", hk_match.group(1).zfill(5))
    cn_match = _EXPLICIT_CN_TICKER_RE.fullmatch(text)
    if cn_match is not None:
        return ("CN", cn_match.group(1) or cn_match.group(2))
    return None


def _ticker_key(value: str, market: str) -> str:
    text = unicodedata.normalize("NFKC", value).strip().upper()
    if market == "CN":
        text = re.sub(r"^(?:SH|SZ|BJ)[.:\-]?", "", text)
        text = re.sub(r"[.:\-]?(?:SH|SZ|BJ)$", "", text)
        return text.zfill(6) if text.isdigit() else text
    if market == "HK":
        text = re.sub(r"[.:\-]?HK$", "", text)
        return text.zfill(5) if text.isdigit() and len(text) <= 5 else text
    return re.sub(r"[^A-Z0-9]", "", text)


def security_listing_key(value: str, market: str) -> str:
    """Return the canonical exchange listing key used by identity matching."""
    if not isinstance(value, str) or not isinstance(market, str):
        raise TypeError("listing value and market must be strings")
    return _ticker_key(value, market)


def _generated_aliases(name: str, market: str) -> tuple[str, ...]:
    values = {name, unicodedata.normalize("NFKC", name).strip()}
    if market in {"CN", "HK"}:
        values.update(
            re.sub(r"-(?:W|SW|B)$", "", value, flags=re.IGNORECASE)
            for value in tuple(values)
        )
        if market == "HK":
            values.update(_hk_simplified(value) for value in tuple(values))
        suffixes = (
            "股份有限公司",
            "有限责任公司",
            "有限責任公司",
            "有限公司",
            "集团",
            "集團",
            "控股",
            "公司",
        )
        for value in tuple(values):
            for suffix in suffixes:
                if value.endswith(suffix):
                    values.add(value[: -len(suffix)])
    else:
        words = re.split(r"\s+", re.sub(r"[^A-Za-z0-9]+", " ", name).strip())
        corporate = {
            "company",
            "co",
            "corporation",
            "corp",
            "incorporated",
            "inc",
            "limited",
            "ltd",
            "plc",
            "holdings",
            "holding",
        }
        while words and words[-1].casefold() in corporate:
            words.pop()
        if words:
            values.add(" ".join(words))
    return tuple(
        sorted(
            value.strip()
            for value in values
            if value.strip() and len(normalize_identity_text(value)) >= 2 and value.strip() != name
        )
    )


@dataclass(frozen=True)
class SecurityRecord:
    canonical_name: str
    market: str
    exchange: str
    ticker: str
    security_id: str
    aliases: tuple[str, ...]
    active: bool
    source_name: str
    source_url: str
    source_record_id: str
    identifiers: dict[str, str]
    schema_version: str = SECURITY_IDENTITY_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != SECURITY_IDENTITY_SCHEMA_VERSION:
            raise SecurityIdentityError(
                f"schema_version must be {SECURITY_IDENTITY_SCHEMA_VERSION}"
            )
        object.__setattr__(
            self, "canonical_name", _required_text(self.canonical_name, "canonical_name")
        )
        object.__setattr__(self, "market", _market(self.market))
        object.__setattr__(self, "exchange", _required_text(self.exchange, "exchange").upper())
        object.__setattr__(self, "ticker", _required_text(self.ticker, "ticker").upper())
        object.__setattr__(
            self, "security_id", _required_text(self.security_id, "security_id").upper()
        )
        if not isinstance(self.active, bool):
            raise SecurityIdentityError("active must be boolean")
        aliases = tuple(
            sorted(
                {
                    _required_text(alias, "alias")
                    for alias in self.aliases
                    if normalize_identity_text(str(alias))
                },
                key=lambda value: (normalize_identity_text(value), value),
            )
        )
        object.__setattr__(self, "aliases", aliases)
        object.__setattr__(self, "source_name", _required_text(self.source_name, "source_name"))
        source_url = _required_text(self.source_url, "source_url")
        if not source_url.startswith("https://"):
            raise SecurityIdentityError("source_url must use https")
        object.__setattr__(self, "source_url", source_url)
        object.__setattr__(
            self,
            "source_record_id",
            _required_text(self.source_record_id, "source_record_id"),
        )
        if not isinstance(self.identifiers, dict) or any(
            not isinstance(key, str) or not isinstance(value, str)
            for key, value in self.identifiers.items()
        ):
            raise SecurityIdentityError("identifiers must be a string mapping")
        object.__setattr__(self, "identifiers", dict(sorted(self.identifiers.items())))

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "canonical_name": self.canonical_name,
            "market": self.market,
            "exchange": self.exchange,
            "ticker": self.ticker,
            "security_id": self.security_id,
            "aliases": list(self.aliases),
            "active": self.active,
            "source_name": self.source_name,
            "source_url": self.source_url,
            "source_record_id": self.source_record_id,
            "identifiers": self.identifiers,
        }

    @classmethod
    def from_dict(cls, value: Any) -> "SecurityRecord":
        if not isinstance(value, dict):
            raise SecurityIdentityError("security record must be an object")
        expected = {
            "schema_version",
            "canonical_name",
            "market",
            "exchange",
            "ticker",
            "security_id",
            "aliases",
            "active",
            "source_name",
            "source_url",
            "source_record_id",
            "identifiers",
        }
        if set(value) != expected:
            raise SecurityIdentityError("security record fields do not match schema")
        aliases = value["aliases"]
        if not isinstance(aliases, list):
            raise SecurityIdentityError("aliases must be a list")
        return cls(
            schema_version=value["schema_version"],
            canonical_name=value["canonical_name"],
            market=value["market"],
            exchange=value["exchange"],
            ticker=value["ticker"],
            security_id=value["security_id"],
            aliases=tuple(aliases),
            active=value["active"],
            source_name=value["source_name"],
            source_url=value["source_url"],
            source_record_id=value["source_record_id"],
            identifiers=value["identifiers"],
        )


@dataclass(frozen=True)
class SecurityMaster:
    records: tuple[SecurityRecord, ...]
    markets: tuple[str, ...]
    snapshots: dict[str, dict[str, Any]]
    issuer_link_evidence: tuple[IssuerListingEvidence, ...] = ()


def _cross_market_issuer_link_ids(
    master: SecurityMaster,
) -> dict[tuple[str, str], str]:
    """Link exact listings only through a verified LEI or SEC filing proof.

    Names and trading aliases are search aids, not proof that different
    securities belong to the same legal issuer. LEIs come from provider-owned
    identifier records; filing-backed links are loaded from the separate,
    hash-bound evidence store and attached only to its exact listed records.
    """
    lei_nodes: dict[str, set[tuple[str, str]]] = {}
    node_leis: dict[tuple[str, str], set[str]] = {}
    for record in master.records:
        lei = _validated_lei(record)
        security_id = _ticker_key(record.security_id, record.market)
        if not security_id or lei is None:
            continue
        node = (record.market, security_id)
        lei_nodes.setdefault(lei, set()).add(node)
        node_leis.setdefault(node, set()).add(lei)

    link_candidates: dict[tuple[str, str], set[str]] = {}
    for lei, nodes in lei_nodes.items():
        if len({market for market, _name in nodes}) < 2:
            continue
        link_id = "issuer-link-v1:" + hashlib.sha256(f"lei:{lei}".encode("ascii")).hexdigest()
        for node in nodes:
            link_candidates.setdefault(node, set()).add(link_id)

    records_by_listing = {
        (record.market, _ticker_key(record.security_id, record.market)): record
        for record in master.records
    }
    for evidence in master.issuer_link_evidence:
        if not isinstance(evidence, IssuerListingEvidence):
            continue
        evidence_nodes: set[tuple[str, str]] = set()
        evidence_leis: set[str] = set()
        valid = True
        for listing in evidence.listings:
            key = (listing.market, _ticker_key(listing.security_id, listing.market))
            listing_record = records_by_listing.get(key)
            if (
                listing_record is None
                or listing_record.exchange != listing.exchange
                or listing_record.source_name != listing.source_name
                or listing_record.source_record_id != listing.source_record_id
            ):
                valid = False
                break
            if listing.market == "US":
                record_cik = str(listing_record.identifiers.get("cik", "")).zfill(10)
                if record_cik != evidence.issuer_cik:
                    valid = False
                    break
            lei = _validated_lei(listing_record)
            if lei:
                evidence_leis.add(lei)
            evidence_nodes.add(key)
        if not valid or len({market for market, _security_id in evidence_nodes}) < 2:
            continue
        # Prefer the globally stable LEI when the exact linked listings already
        # carry one. Otherwise use the SEC CIK proven by the filing table.
        # Conflicting LEIs make the evidence unusable instead of linking them.
        if len(evidence_leis) > 1:
            continue
        link_id = (
            "issuer-link-v1:" + hashlib.sha256(
                f"lei:{next(iter(evidence_leis))}".encode("ascii")
            ).hexdigest()
            if evidence_leis
            else evidence.issuer_link_id
        )
        for node in evidence_nodes:
            link_candidates.setdefault(node, set()).add(link_id)
    # A source snapshot that declares multiple different LEIs for the same
    # normalized issuer name is internally ambiguous; do not publish a link.
    return {
        node: next(iter(candidates))
        for node, candidates in link_candidates.items()
        if len(candidates) == 1 and len(node_leis.get(node, ())) <= 1
    }


def cross_market_issuer_link_ids(
    master: SecurityMaster,
) -> dict[tuple[str, str], str]:
    """Return verified cross-market listing links as detached domain values."""
    if not isinstance(master, SecurityMaster):
        raise TypeError("master must be SecurityMaster")
    return dict(_cross_market_issuer_link_ids(master))


def _record_sort_key(record: SecurityRecord) -> tuple[Any, ...]:
    return (
        _MARKET_ORDER[record.market],
        record.exchange,
        _ticker_key(record.ticker, record.market),
        record.canonical_name,
    )


@lru_cache(maxsize=8)
@lru_cache(maxsize=8)
def _us_cik_by_ticker(
    path: Path, _generation: tuple[int, int, int, int, int],
) -> dict[str, str]:
    """Map unambiguous US tickers to their normalized 10-digit SEC CIK."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    records = payload.get("records") if isinstance(payload, dict) else None
    if not isinstance(records, list):
        return {}
    ciks_by_ticker: dict[str, set[str]] = {}
    for record in records:
        if not isinstance(record, dict):
            continue
        identifiers = record.get("identifiers")
        if not isinstance(identifiers, dict):
            continue
        raw_cik = str(identifiers.get("cik") or "").strip()
        if not raw_cik or not raw_cik.isdigit():
            continue
        cik = raw_cik.zfill(10)
        for value in (record.get("security_id"), record.get("ticker")):
            if isinstance(value, str) and value.strip():
                key = _ticker_key(value, "US")
                if key:
                    ciks_by_ticker.setdefault(key, set()).add(cik)
    return {
        ticker: next(iter(ciks))
        for ticker, ciks in ciks_by_ticker.items()
        if len(ciks) == 1
    }


def _issuer_aliases(
    path: Path, _generation: tuple[int, int, int, int, int], market: str,
) -> tuple[
    dict[str, str], dict[str, frozenset[str]], dict[str, frozenset[str]], dict[str, str],
]:
    """Read the alias projection, including from older partial snapshots."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, RecursionError):
        return {}, {}, {}, {}
    records = payload.get("records") if isinstance(payload, dict) else None
    if not isinstance(records, list):
        return {}, {}, {}, {}
    tokens_by_issuer: dict[str, set[str]] = {}
    issuers_by_token: dict[str, set[str]] = {}
    issuers_by_security_id: dict[str, set[str]] = {}
    for record in records:
        if not isinstance(record, dict):
            continue
        issuer = normalize_identity_text(str(record.get("canonical_name") or ""))
        if not issuer:
            continue
        values = [record.get("ticker"), record.get("security_id")]
        aliases = record.get("aliases")
        if isinstance(aliases, list):
            values.extend(aliases)
        tokens = {issuer, *(normalize_identity_text(str(value)) for value in values if value)} - {""}
        tokens_by_issuer.setdefault(issuer, set()).update(tokens)
        for token in tokens:
            issuers_by_token.setdefault(token, set()).add(issuer)
        for value in (record.get("security_id"), record.get("ticker")):
            if isinstance(value, str) and value.strip():
                key = _ticker_key(value, market)
                issuers_by_security_id.setdefault(key, set()).add(issuer)
    token_owners = {
        token: frozenset(issuers)
        for token, issuers in issuers_by_token.items()
    }
    token_issuers = {
        token: next(iter(issuers)) if len(issuers) == 1 else ""
        for token, issuers in issuers_by_token.items()
    }
    security_issuers = {
        security_id: next(iter(issuers)) if len(issuers) == 1 else ""
        for security_id, issuers in issuers_by_security_id.items()
    }
    return (
        token_issuers,
        {issuer: frozenset(tokens) for issuer, tokens in tokens_by_issuer.items()},
        token_owners,
        security_issuers,
    )


_SECURITY_MASTER_CACHE_LOCK = threading.Lock()
_SECURITY_MASTER_CACHE_MAX = 16
# Keyed by (str(cache_dir), requested_markets, tuple((fname, mtime_ns, size), ...))
# storing (SecurityMaster, optional precomputed issuer_link_ids dict).
_SECURITY_MASTER_CACHE: dict[
    tuple[str, tuple[str, ...], tuple[tuple[str, int, int], ...]],
    tuple[SecurityMaster, dict[tuple[str, str], str] | None],
] = {}


def _invalidate_security_master_cache(cache_dir: Path) -> None:
    root_key = str(cache_dir.resolve(strict=False))
    with _SECURITY_MASTER_CACHE_LOCK:
        stale = [key for key in _SECURITY_MASTER_CACHE if key[0] == root_key]
        for key in stale:
            _SECURITY_MASTER_CACHE.pop(key, None)


def _security_master_snapshot_signature(
    cache_dir: Path, requested: tuple[str, ...],
) -> tuple[tuple[str, int, int], ...] | None:
    entries: list[tuple[str, int, int]] = []
    for market in requested:
        path = cache_dir / f"{market.lower()}.json"
        try:
            st = path.stat()
            if path.is_file():
                entries.append((path.name, st.st_mtime_ns, st.st_size))
        except OSError:
            pass
    link_dir = cache_dir / "issuer_links"
    if link_dir.exists():
        if not link_dir.is_dir():
            return None
        for path in sorted(link_dir.glob("s20f-*.json")):
            try:
                st = path.stat()
                entries.append((f"issuer_links/{path.name}", st.st_mtime_ns, st.st_size))
            except OSError:
                pass
    return tuple(entries)


def _record_identity_tokens(record: SecurityRecord) -> set[str]:
    return {
        token
        for value in (record.canonical_name, record.ticker, record.security_id, *record.aliases)
        if (token := normalize_identity_text(value))
    }


class SecurityMasterStore:
    """Versioned per-market JSON snapshots with atomic replacement."""

    def __init__(self, cache_dir: Path):
        if not isinstance(cache_dir, Path):
            raise TypeError("cache_dir must be pathlib.Path")
        self.cache_dir = cache_dir.resolve(strict=False)

    def path_for(self, market: str) -> Path:
        return self.cache_dir / f"{_market(market).lower()}.json"

    def has_market(self, market: str) -> bool:
        return self.path_for(market).is_file()

    def _load_with_link_ids(
        self,
        *,
        markets: tuple[str, ...] | None = None,
        require_all: bool = False,
    ) -> tuple[SecurityMaster, dict[tuple[str, str], str]]:
        requested = tuple(_market(item) for item in (markets or SECURITY_MARKETS))
        sig = _security_master_snapshot_signature(self.cache_dir, requested)
        cache_key = (str(self.cache_dir), requested, sig) if sig is not None else None
        if cache_key is not None:
            with _SECURITY_MASTER_CACHE_LOCK:
                cached = _SECURITY_MASTER_CACHE.get(cache_key)
            if cached is not None:
                master, link_ids = cached
                missing = tuple(item for item in requested if item not in master.markets)
                if require_all and missing:
                    raise SecurityMasterUnavailableError(
                        f"missing security-master snapshots: {', '.join(missing)}"
                    )
                if link_ids is None:
                    link_ids = _cross_market_issuer_link_ids(master)
                    with _SECURITY_MASTER_CACHE_LOCK:
                        _SECURITY_MASTER_CACHE[cache_key] = (master, link_ids)
                return master, link_ids
        master = self.load(markets=requested, require_all=require_all)
        link_ids = _cross_market_issuer_link_ids(master)
        if cache_key is not None:
            with _SECURITY_MASTER_CACHE_LOCK:
                if cache_key in _SECURITY_MASTER_CACHE:
                    _SECURITY_MASTER_CACHE[cache_key] = (_SECURITY_MASTER_CACHE[cache_key][0], link_ids)
        return master, link_ids

    def same_market_issuer_equivalent(
        self,
        market: str | None,
        left_security_id: str | None,
        right_security_id: str | None,
    ) -> bool:
        """Return True iff two tickers in the same market share one authoritative issuer ID.

        Fail-closed: currently enabled only for US dual-class / multi-ticker
        listings backed by an unambiguous, matching 10-digit SEC CIK in
        ``us.json`` (e.g., GOOGL and GOOG both share CIK 0001652044).
        """
        if not market or not left_security_id or not right_security_id:
            return False
        normalized_market = market.strip().upper()
        if normalized_market != "US":
            return False
        path = self.path_for("US")
        try:
            stat = path.stat()
        except OSError:
            return False
        generation = (
            stat.st_dev,
            stat.st_ino,
            stat.st_size,
            stat.st_mtime_ns,
            stat.st_ctime_ns,
        )
        cik_index = _us_cik_by_ticker(path, generation)
        left_cik = cik_index.get(_ticker_key(left_security_id, "US"))
        right_cik = cik_index.get(_ticker_key(right_security_id, "US"))
        return bool(left_cik and right_cik and left_cik == right_cik)

    def issuer_link_id_for_security(self, market: str, security_id: str) -> str | None:
        """Return the current source-backed link for one exact market listing."""
        _, link_ids = self._load_with_link_ids()
        return link_ids.get((_market(market), _ticker_key(security_id, market)))

    def security_ids_for_issuer_link(self, market: str, issuer_link_id: str) -> tuple[str, ...]:
        """Return all current official listing IDs bound to one verified link."""
        target_market = _market(market)
        master, link_ids = self._load_with_link_ids()
        return tuple(sorted({
            record.security_id
            for record in master.records
            if record.market == target_market
            and link_ids.get((record.market, _ticker_key(record.security_id, record.market)))
            == issuer_link_id
        }))

    @property
    def issuer_link_directory(self) -> Path:
        return self.cache_dir / "issuer_links"

    def _persist_issuer_link(self, evidence: IssuerListingEvidence) -> tuple[Path, bool]:
        """Store one source-derived issuer link, keyed by exact source bytes.

        Returns ``(path, created)`` where ``created`` is True iff this exact
        evidence was not already persisted.
        """
        if not isinstance(evidence, IssuerListingEvidence):
            raise TypeError("evidence must be IssuerListingEvidence")
        encoded = encode_evidence(evidence)
        directory = self.issuer_link_directory
        directory.mkdir(parents=True, exist_ok=True)
        evidence_sha256 = evidence.to_dict()["evidence_sha256"]
        path = directory / f"s20f-{evidence.source_sha256[:24]}-{evidence_sha256[:16]}.json"
        invalid_paths: list[Path] = []
        matching_path_exists = False
        for existing_path in directory.glob(f"s20f-{evidence.source_sha256[:24]}-*.json"):
            try:
                existing_bytes = existing_path.read_bytes()
                existing_value = json.loads(existing_bytes.decode("utf-8"))
                existing = IssuerListingEvidence.from_dict(existing_value)
                expected_name = (
                    f"s20f-{existing.source_sha256[:24]}-"
                    f"{existing.to_dict()['evidence_sha256'][:16]}.json"
                )
                if existing_path.name != expected_name:
                    raise ListingEvidenceError("cache filename does not match evidence digest")
            except (OSError, UnicodeDecodeError, json.JSONDecodeError, ListingEvidenceError) as exc:
                logging.getLogger(__name__).warning(
                    "rebuilding invalid issuer-link cache %s from verified source: %s",
                    existing_path.name, exc,
                )
                invalid_paths.append(existing_path)
                continue
            if existing_bytes != encoded:
                raise SecurityIdentityError(
                    "immutable issuer-link evidence conflicts for the same source SHA"
                )
            matching_path_exists = True
        if not matching_path_exists:
            with atomic_output(path, mode="wb", sync=True) as stream:
                stream.write(encoded)
        for invalid_path in invalid_paths:
            if invalid_path != path:
                invalid_path.unlink(missing_ok=True)
        _invalidate_security_master_cache(self.cache_dir)
        return path, not matching_path_exists

    def _write_issuer_link(self, evidence: IssuerListingEvidence) -> Path:
        path, _ = self._persist_issuer_link(evidence)
        return path

    def _load_issuer_link_evidence(self) -> tuple[IssuerListingEvidence, ...]:
        directory = self.issuer_link_directory
        if not directory.exists():
            return ()
        if not directory.is_dir():
            raise SecurityIdentityError("issuer-link evidence path must be a directory")
        evidence: list[IssuerListingEvidence] = []
        for path in sorted(directory.glob("s20f-*.json")):
            try:
                raw = path.read_bytes()
                value = json.loads(raw.decode("utf-8"))
                item = IssuerListingEvidence.from_dict(value)
            except (OSError, UnicodeDecodeError, json.JSONDecodeError, ListingEvidenceError) as exc:
                logging.getLogger(__name__).warning(
                    "ignoring invalid issuer-link cache %s: %s", path.name, exc,
                )
                continue
            expected_name = (
                f"s20f-{item.source_sha256[:24]}-"
                f"{item.to_dict()['evidence_sha256'][:16]}.json"
            )
            if path.name != expected_name:
                logging.getLogger(__name__).warning(
                    "ignoring issuer-link cache with mismatched content identity: %s",
                    path.name,
                )
                continue
            evidence.append(item)
        # These files are derived cache entries. A corrupt relationship must
        # not make otherwise valid market snapshots unusable.
        return tuple(evidence)

    def register_issuer_link_evidence(
        self, evidence: IssuerListingEvidence,
    ) -> bool:
        """Persist verified listing evidence through the security-master owner.

        Return ``True`` only when this exact evidence was not already present.
        """
        _, created = self._persist_issuer_link(evidence)
        return created

    def _linked_market_tokens(
        self,
        wanted: str,
        *,
        target_market: str,
        security_id: str | None,
        issuer_link_id: str | None,
    ) -> tuple[str, ...] | None:
        """Project target-market tokens through verified cross-market links.

        Returns ``()`` on explicit mismatch/unavailability, a non-empty tuple
        when a unique link resolves target listings, or ``None`` when no
        inferred cross-market link applies so the caller may fall back.
        """
        try:
            master, link_ids = self._load_with_link_ids()
        except (OSError, SecurityIdentityError, SecurityMasterUnavailableError):
            return ()
        source_links = {
            link_ids[key]
            for record in master.records
            if (issuer_link_id is not None or record.market != target_market)
            and (key := (record.market, _ticker_key(record.security_id, record.market))) in link_ids
            and wanted in _record_identity_tokens(record)
        }
        target_link = (
            link_ids.get((target_market, _ticker_key(security_id, target_market)))
            if security_id is not None else None
        )
        if issuer_link_id is not None:
            if issuer_link_id not in source_links:
                return ()
            if security_id is not None and target_link != issuer_link_id:
                return ()
            selected_links = {issuer_link_id}
        else:
            if target_link is not None and source_links and target_link not in source_links:
                return ()
            if target_link is not None and target_link in source_links:
                source_links = {target_link}
            if len(source_links) != 1:
                return None
            selected_links = source_links
        linked = [
            record for record in master.records
            if record.market == target_market
            and link_ids.get((record.market, _ticker_key(record.security_id, record.market)))
            in selected_links
        ]
        if not linked:
            return () if issuer_link_id is not None else None
        return tuple(sorted({
            token for record in linked for token in _record_identity_tokens(record)
        }))

    def issuer_identity_tokens(
        self, entity: str, *, market: str | None = None, security_id: str | None = None,
        issuer_link_id: str | None = None,
    ) -> tuple[str, ...]:
        """Project exact issuer tokens into a requested source market.

        A foreign-market ticker is projected only through source-backed exact
        listing evidence, and only when target rows resolve to one issuer link.
        """
        wanted = normalize_identity_text(entity)
        if not wanted:
            return ()
        if market is not None:
            target_market = _market(market)
            if issuer_link_id is not None:
                return self._linked_market_tokens(
                    wanted, target_market=target_market,
                    security_id=security_id, issuer_link_id=issuer_link_id,
                ) or ()
            path = self.path_for(market)
            try:
                stat = path.stat()
                generation = stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
                token_issuers, issuer_tokens, token_owners, security_issuers = _issuer_aliases(
                    path, generation, target_market,
                )
            except OSError:
                return (wanted,)
            issuer = token_issuers.get(wanted, "")
            matched_unambiguous_alias = bool(issuer)
            security_issuer = (
                security_issuers.get(_ticker_key(security_id, target_market), "")
                if security_id is not None else ""
            )
            if issuer and security_issuer and issuer != security_issuer:
                return ()
            entity_code_issuer = security_issuers.get(_ticker_key(entity, target_market), "")
            if not issuer and security_issuer:
                if entity_code_issuer and entity_code_issuer != security_issuer:
                    return ()
                if (
                    security_issuer in token_owners.get(wanted, ())
                    or entity_code_issuer == security_issuer
                ):
                    issuer = security_issuer
            elif (
                not issuer
                and not security_issuer
                and entity_code_issuer
                and wanted not in token_owners
            ):
                issuer = entity_code_issuer
            if not issuer and wanted not in token_owners:
                projected = self._linked_market_tokens(
                    wanted, target_market=target_market,
                    security_id=security_id, issuer_link_id=None,
                )
                if projected is not None:
                    return projected
            if not issuer:
                return (wanted,) if wanted not in token_owners else ()
            scoped = {
                token for token in issuer_tokens.get(issuer, ())
                if token_issuers.get(token) == issuer
            }
            if matched_unambiguous_alias:
                scoped.add(wanted)
            return tuple(sorted(scoped))
        explicit_market_code = _explicit_market_ticker_key(entity)
        matches: set[str] = set()
        indexes = []
        for market_name in SECURITY_MARKETS:
            path = self.path_for(market_name)
            try:
                stat = path.stat()
                generation = stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
                token_issuers, issuer_tokens, _token_owners, security_issuers = _issuer_aliases(
                    path, generation, market_name,
                )
            except OSError:
                continue
            if wanted in token_issuers:
                matches.add(token_issuers[wanted])
            elif (
                explicit_market_code is not None
                and explicit_market_code[0] == market_name
                and (code_issuer := security_issuers.get(explicit_market_code[1], ""))
            ):
                matches.add(code_issuer)
            indexes.append((token_issuers, issuer_tokens))
        tokens = {wanted}
        if len(matches) == 1 and (issuer := next(iter(matches))):
            for _, index in indexes:
                tokens.update(
                    token for token in index.get(issuer, ())
                    if all(owners.get(token, issuer) == issuer for owners, _ in indexes)
                )
        return tuple(sorted(tokens))

    def write_market(
        self,
        market: str,
        records: Iterable[SecurityRecord],
        *,
        retrieved_at: str,
        sources: tuple[str, ...],
    ) -> Path:
        selected_market = _market(market)
        materialized = tuple(sorted(records, key=_record_sort_key))
        if any(record.market != selected_market for record in materialized):
            raise SecurityIdentityError("snapshot contains a record from another market")
        identities = [(record.market, record.security_id) for record in materialized]
        if len(identities) != len(set(identities)):
            raise SecurityIdentityError("snapshot contains duplicate market/security_id records")
        retrieved_at = _required_text(retrieved_at, "retrieved_at")
        source_values = tuple(sorted({_required_text(item, "source") for item in sources}))
        payload = {
            "schema_version": SECURITY_IDENTITY_SCHEMA_VERSION,
            "market": selected_market,
            "retrieved_at": retrieved_at,
            "sources": list(source_values),
            "record_count": len(materialized),
            "records": [record.to_dict() for record in materialized],
        }
        path = self.path_for(selected_market)
        path.parent.mkdir(parents=True, exist_ok=True)
        with atomic_output(path, mode="w", encoding="utf-8", newline="\n", sync=True) as stream:
            stream.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
        _invalidate_security_master_cache(self.cache_dir)
        return path

    def load(
        self,
        *,
        markets: tuple[str, ...] | None = None,
        require_all: bool = False,
    ) -> SecurityMaster:
        requested = tuple(_market(item) for item in (markets or SECURITY_MARKETS))
        sig = _security_master_snapshot_signature(self.cache_dir, requested)
        cache_key = (str(self.cache_dir), requested, sig) if sig is not None else None
        if cache_key is not None:
            with _SECURITY_MASTER_CACHE_LOCK:
                cached = _SECURITY_MASTER_CACHE.get(cache_key)
            if cached is not None:
                cached_master, _ = cached
                missing = tuple(item for item in requested if item not in cached_master.markets)
                if require_all and missing:
                    raise SecurityMasterUnavailableError(
                        f"missing security-master snapshots: {', '.join(missing)}"
                    )
                return SecurityMaster(
                    cached_master.records,
                    cached_master.markets,
                    {k: dict(v) for k, v in cached_master.snapshots.items()},
                    cached_master.issuer_link_evidence,
                )
        records: list[SecurityRecord] = []
        snapshots: dict[str, dict[str, Any]] = {}
        loaded_markets: list[str] = []
        for market in requested:
            path = self.path_for(market)
            if not path.is_file():
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise SecurityIdentityError(f"invalid {market} security snapshot: {exc}") from exc
            if not isinstance(payload, dict) or set(payload) != {
                "schema_version",
                "market",
                "retrieved_at",
                "sources",
                "record_count",
                "records",
            }:
                raise SecurityIdentityError(f"invalid {market} snapshot schema")
            if payload["schema_version"] != SECURITY_IDENTITY_SCHEMA_VERSION:
                raise SecurityIdentityError(f"unsupported {market} snapshot version")
            if payload["market"] != market or not isinstance(payload["records"], list):
                raise SecurityIdentityError(f"invalid {market} snapshot identity")
            market_records = tuple(SecurityRecord.from_dict(item) for item in payload["records"])
            if len(market_records) != payload["record_count"]:
                raise SecurityIdentityError(f"invalid {market} snapshot record_count")
            if any(record.market != market for record in market_records):
                raise SecurityIdentityError(f"invalid {market} snapshot record market")
            records.extend(market_records)
            loaded_markets.append(market)
            snapshots[market] = {
                "path": str(path),
                "retrieved_at": payload["retrieved_at"],
                "sources": payload["sources"],
                "record_count": payload["record_count"],
            }
        missing = tuple(item for item in requested if item not in loaded_markets)
        if require_all and missing:
            raise SecurityMasterUnavailableError(
                f"missing security-master snapshots: {', '.join(missing)}"
            )
        if not loaded_markets:
            raise SecurityMasterUnavailableError(
                f"no security-master snapshots found in {self.cache_dir}"
            )
        master = SecurityMaster(
            tuple(sorted(records, key=_record_sort_key)),
            tuple(loaded_markets),
            snapshots,
            self._load_issuer_link_evidence(),
        )
        if cache_key is not None:
            with _SECURITY_MASTER_CACHE_LOCK:
                if len(_SECURITY_MASTER_CACHE) >= _SECURITY_MASTER_CACHE_MAX:
                    _SECURITY_MASTER_CACHE.pop(next(iter(_SECURITY_MASTER_CACHE)))
                _SECURITY_MASTER_CACHE[cache_key] = (master, None)
        return SecurityMaster(
            master.records,
            master.markets,
            {k: dict(v) for k, v in master.snapshots.items()},
            master.issuer_link_evidence,
        )


def load_identity_master(
    store: SecurityMasterStore,
    *,
    market: str | None = None,
) -> SecurityMaster:
    """Load enough snapshots to make the requested cross-market decision safely."""

    if market is None:
        return store.load(require_all=True)
    selected_market = _market(market)
    master = store.load()
    if selected_market not in master.markets:
        raise SecurityMasterUnavailableError(
            f"missing security-master snapshot: {selected_market}"
        )
    return master


@dataclass(frozen=True)
class IdentityCandidate:
    canonical_name: str
    market: str
    exchange: str
    ticker: str
    security_id: str
    match_basis: str
    matched_value: str
    score: float
    verified: bool
    active: bool
    source_name: str
    source_url: str
    source_record_id: str
    identifiers: dict[str, str]
    issuer_link_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass(frozen=True)
class IdentityResult:
    query: str
    normalized_query: str
    market_hint: str | None
    exchange_hint: str | None
    status: IdentityStatus
    reason: str
    resolved: IdentityCandidate | None
    candidates: tuple[IdentityCandidate, ...]
    schema_version: str = IDENTITY_RESULT_SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "query": self.query,
            "normalized_query": self.normalized_query,
            "market_hint": self.market_hint,
            "exchange_hint": self.exchange_hint,
            "status": self.status.value,
            "reason": self.reason,
            "resolved": self.resolved.to_dict() if self.resolved else None,
            "candidates": [item.to_dict() for item in self.candidates],
        }


def _candidate_sort_key(candidate: IdentityCandidate) -> tuple[Any, ...]:
    return (
        -candidate.score,
        _MARKET_ORDER[candidate.market],
        candidate.exchange,
        candidate.security_id,
    )


class SecurityIdentityResolver:
    """Resolve a fuzzy company query to one verified market security or stop."""

    def __init__(self, master: SecurityMaster):
        if not isinstance(master, SecurityMaster):
            raise TypeError("master must be SecurityMaster")
        self.master = master
        self._issuer_link_ids = _cross_market_issuer_link_ids(master)

    def _candidate(
        self,
        record: SecurityRecord,
        *,
        basis: str,
        matched_value: str,
        score: float,
    ) -> IdentityCandidate:
        return IdentityCandidate(
            canonical_name=record.canonical_name,
            market=record.market,
            exchange=record.exchange,
            ticker=record.ticker,
            security_id=record.security_id,
            match_basis=basis,
            matched_value=matched_value,
            score=round(float(score), 4),
            verified=True,
            active=record.active,
            source_name=record.source_name,
            source_url=record.source_url,
            source_record_id=record.source_record_id,
            identifiers=record.identifiers,
            issuer_link_id=self._issuer_link_ids.get(
                (record.market, _ticker_key(record.security_id, record.market))
            ),
        )

    def _exact(self, record: SecurityRecord, query: str) -> IdentityCandidate | None:
        if _ticker_key(query, record.market) in {
            _ticker_key(record.ticker, record.market),
            _ticker_key(record.security_id, record.market),
        }:
            return self._candidate(
                record, basis="ticker_exact", matched_value=record.ticker, score=1.0
            )
        return self._exact_name(record, query)

    def _exact_name(self, record: SecurityRecord, query: str) -> IdentityCandidate | None:
        # Names and aliases compare through suffix-equivalent normalization so
        # "Alibaba Group Holding Limited" matches canonical
        # "Alibaba Group Holding Ltd"; tickers above stay strictly exact.
        normalized = _suffix_equivalent_text(query)
        if normalized == _suffix_equivalent_text(record.canonical_name):
            return self._candidate(
                record,
                basis="official_name_exact",
                matched_value=record.canonical_name,
                score=1.0,
            )
        for alias in record.aliases:
            if normalized == _suffix_equivalent_text(alias):
                return self._candidate(
                    record, basis="alias_exact", matched_value=alias, score=1.0
                )
        return None

    def _fuzzy(self, record: SecurityRecord, normalized_query: str) -> IdentityCandidate:
        values = (record.canonical_name, *record.aliases)
        scored = [
            (
                SequenceMatcher(None, normalized_query, normalize_identity_text(value)).ratio(),
                value,
            )
            for value in values
            if normalize_identity_text(value)
        ]
        score, value = max(scored, key=lambda item: (item[0], item[1]))
        return self._candidate(
            record, basis="strong_fuzzy", matched_value=value, score=score
        )

    @staticmethod
    def _eligible(
        listing: IdentityCandidate | SecurityRecord,
        market: str | None,
        exchange: str | None,
    ) -> bool:
        if market is not None and listing.market != market:
            return False
        if exchange is None or listing.exchange == exchange:
            return True
        # Compare the stock exchange label and its ISO MIC without rewriting provenance.
        return (listing.market == "HK" and listing.exchange in _HKEX_EXCHANGE_LABELS
                and exchange in _HKEX_EXCHANGE_LABELS)

    def _has_legal_form_conflict(
        self, query: str, candidate: IdentityCandidate,
    ) -> bool:
        record = next((
            item for item in self.master.records
            if item.market == candidate.market
            and item.exchange == candidate.exchange
            and item.security_id == candidate.security_id
            and item.source_record_id == candidate.source_record_id
        ), None)
        names = (
            (record.canonical_name, *record.aliases)
            if record is not None
            else (candidate.matched_value,)
        )
        return any(
            _has_distinct_legal_form_suffixes(query, name)
            for name in names
        )

    @staticmethod
    def _result(
        query: str,
        normalized_query: str,
        market: str | None,
        exchange: str | None,
        status: IdentityStatus,
        reason: str,
        candidates: tuple[IdentityCandidate, ...],
    ) -> IdentityResult:
        resolved = candidates[0] if status is IdentityStatus.RESOLVED else None
        return IdentityResult(
            query=query,
            normalized_query=normalized_query,
            market_hint=market,
            exchange_hint=exchange,
            status=status,
            reason=reason,
            resolved=resolved,
            candidates=candidates,
        )

    def _linked_exact_candidates(
        self,
        exact: tuple[IdentityCandidate, ...],
        *,
        market: str | None,
        exchange: str | None,
        matched_value: str,
    ) -> tuple[IdentityCandidate, ...]:
        """Map an exact foreign-market symbol through a verified issuer link."""
        if market is None or any(item.market == market for item in exact):
            return ()
        if not exact or any(item.issuer_link_id is None for item in exact):
            return ()
        link_ids = {item.issuer_link_id for item in exact}
        records = [
            record for record in self.master.records
            if self._eligible(record, market, exchange)
            and self._issuer_link_ids.get(
                (record.market, _ticker_key(record.security_id, record.market))
            ) in link_ids
        ]
        return tuple(sorted((
            self._candidate(
                record, basis="issuer_link_exact", matched_value=matched_value, score=1.0,
            )
            for record in records
        ), key=_candidate_sort_key))

    def sec_issuer_for_source(
        self, entity: str, *, security_id: str | None,
    ) -> IdentityCandidate | None:
        """Resolve archived SEC scope by exact issuer labels and a verified CIK."""
        rows = tuple(row for row in self.master.records if row.market == "US")
        names = tuple(candidate for row in rows if (candidate := self._exact_name(row, entity)))
        named = self._cik_candidates(names or (self._exact(row, entity) for row in rows))
        listed = (
            self._cik_candidates(self._exact(row, security_id) for row in rows)
            if security_id else named
        )
        if not named or not listed:
            return None
        common = named.keys() & listed.keys()
        if len(common) != 1:
            raise SecurityIdentityError("SEC issuer labels do not identify one CIK")
        return listed[next(iter(common))]

    @staticmethod
    def _cik_candidates(
        candidates: Iterable[IdentityCandidate | None],
    ) -> dict[str, IdentityCandidate]:
        found: dict[str, IdentityCandidate] = {}
        for candidate in candidates:
            if candidate is None or not candidate.verified:
                continue
            cik = candidate.identifiers.get("cik")
            if isinstance(cik, str) and re.fullmatch(r"[0-9]+", cik) and int(cik):
                found.setdefault(str(int(cik)), candidate)
        return found

    def identify(
        self,
        query: str,
        *,
        market: str | None = None,
        exchange: str | None = None,
    ) -> IdentityResult:
        query = _required_text(query, "query")
        normalized_query = normalize_identity_text(query)
        market_hint = _market(market) if market else None
        exchange_hint = _required_text(exchange, "exchange").upper() if exchange else None
        single_letter_ticker = (
            len(normalized_query) == 1
            and len(query) == 1
            and query.isascii()
            and query.isalpha()
            and query.isupper()
        )
        if len(normalized_query) < 2 and not single_letter_ticker:
            raise SecurityIdentityError("query is too short")
        if single_letter_ticker:
            exact = tuple(
                sorted(
                    filter(
                        None,
                        (
                            self._candidate(
                                record,
                                basis="ticker_exact",
                                matched_value=record.ticker,
                                score=1.0,
                            )
                            if _ticker_key(query, record.market)
                            in {
                                _ticker_key(record.ticker, record.market),
                                _ticker_key(record.security_id, record.market),
                            }
                            else None
                            for record in self.master.records
                        ),
                    ),
                    key=_candidate_sort_key,
                )
            )
        else:
            exact = tuple(
                sorted(
                    filter(None, (self._exact(record, query) for record in self.master.records)),
                    key=_candidate_sort_key,
                )
            )
        eligible_exact = tuple(
            item
            for item in exact
            if self._eligible(item, market_hint, exchange_hint)
        )
        if len(eligible_exact) == 1:
            return self._result(
                query,
                normalized_query,
                market_hint,
                exchange_hint,
                IdentityStatus.RESOLVED,
                "one_verified_exact_identity",
                eligible_exact,
            )
        if len(eligible_exact) > 1:
            # Exact candidates that span markets yet all carry the SAME verified
            # issuer link are one dual-listed issuer; name that case so callers
            # can prompt for a market, but still fail closed — the candidate set
            # is returned uncollapsed and no side is picked silently. Same-market
            # multiplicity, or cross-market candidates without a shared link,
            # keep the generic reason.
            link_ids = {item.issuer_link_id for item in eligible_exact}
            markets = {item.market for item in eligible_exact}
            reason = (
                "cross_market_dual_listing_requires_market_selection"
                if len(markets) > 1
                and None not in link_ids
                and len(link_ids) == 1
                else "multiple_verified_exact_identities"
            )
            return self._result(
                query,
                normalized_query,
                market_hint,
                exchange_hint,
                IdentityStatus.AMBIGUOUS,
                reason,
                eligible_exact,
            )
        linked_exact = self._linked_exact_candidates(
            exact,
            market=market_hint,
            exchange=exchange_hint,
            matched_value=query,
        )
        if len(linked_exact) == 1:
            return self._result(
                query, normalized_query, market_hint, exchange_hint,
                IdentityStatus.RESOLVED, "one_verified_linked_exact_identity", linked_exact,
            )
        if len(linked_exact) > 1:
            return self._result(
                query, normalized_query, market_hint, exchange_hint,
                IdentityStatus.AMBIGUOUS, "multiple_linked_exact_market_listings", linked_exact,
            )
        if exact and (market_hint or exchange_hint):
            return self._result(
                query,
                normalized_query,
                market_hint,
                exchange_hint,
                IdentityStatus.CONFLICT,
                "exact_identity_conflicts_with_market_or_exchange_hint",
                exact,
            )
        if single_letter_ticker:
            return self._result(
                query,
                normalized_query,
                market_hint,
                exchange_hint,
                IdentityStatus.MISSING,
                "no_verified_identity_candidate",
                (),
            )

        fuzzy = tuple(
            sorted(
                (
                    self._fuzzy(record, normalized_query)
                    for record in self.master.records
                    if self._eligible(record, market_hint, exchange_hint)
                ),
                key=_candidate_sort_key,
            )
        )
        candidates = tuple(
            item for item in fuzzy if item.score >= _FUZZY_CANDIDATE_THRESHOLD
        )[:5]
        if not candidates:
            return self._result(
                query,
                normalized_query,
                market_hint,
                exchange_hint,
                IdentityStatus.MISSING,
                "no_verified_identity_candidate",
                (),
            )
        top = candidates[0]
        runner_up = candidates[1].score if len(candidates) > 1 else 0.0
        if (
            top.score >= _FUZZY_RESOLVE_THRESHOLD
            and top.score - runner_up >= _FUZZY_MARGIN
            and not self._has_legal_form_conflict(query, top)
        ):
            return self._result(
                query,
                normalized_query,
                market_hint,
                exchange_hint,
                IdentityStatus.RESOLVED,
                "one_unique_strong_fuzzy_identity",
                (top,),
            )
        return self._result(
            query,
            normalized_query,
            market_hint,
            exchange_hint,
            IdentityStatus.AMBIGUOUS,
            "fuzzy_candidates_require_user_selection",
            candidates,
        )


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _cn_exchange(code: str) -> str | None:
    if code.startswith(("600", "601", "603", "605", "688", "689")):
        return "SSE"
    if code.startswith(("000", "001", "002", "003", "300", "301", "302")):
        return "SZSE"
    if code.startswith(("4", "8", "920")):
        return "BSE"
    return None


def _parse_cninfo(payload: bytes) -> tuple[SecurityRecord, ...]:
    data = json.loads(payload.decode("utf-8-sig"))
    rows = data.get("stockList") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise SecurityIdentityError("CNINFO stockList is missing")
    records: dict[str, SecurityRecord] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_code = str(row.get("code") or "").strip()
        code = raw_code.zfill(6) if raw_code.isdigit() else raw_code
        name = str(row.get("zwjc") or "").strip()
        exchange = _cn_exchange(code)
        if not re.fullmatch(r"\d{6}", code) or not name or exchange is None:
            continue
        aliases = set(_generated_aliases(name, "CN"))
        pinyin = str(row.get("pinyin") or row.get("py") or "").strip()
        if pinyin:
            aliases.add(pinyin)
        org_id = str(row.get("orgId") or row.get("orgid") or code).strip()
        identifiers = {"org_id": org_id}
        category = str(row.get("category") or "").strip()
        if category:
            identifiers["cninfo_category"] = category
        records[code] = SecurityRecord(
            canonical_name=name,
            market="CN",
            exchange=exchange,
            ticker=code,
            security_id=code,
            aliases=tuple(sorted(aliases)),
            active=True,
            source_name="cninfo",
            source_url=CNINFO_STOCK_URL,
            source_record_id=org_id,
            identifiers=identifiers,
        )
    return tuple(sorted(records.values(), key=_record_sort_key))


def _json_rows(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        rows = [item for item in value if isinstance(item, dict)]
        if rows and any(set(item) & {"c", "stockCode", "stock_code"} for item in rows):
            return rows
        for item in value:
            nested = _json_rows(item)
            if nested:
                return nested
    elif isinstance(value, dict):
        for item in value.values():
            nested = _json_rows(item)
            if nested:
                return nested
    return []


def _first_value(row: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = row.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _hk_equity_codes(workbook_payload: bytes) -> dict[str, str]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise SecurityIdentityError(
            "HK security-master refresh requires the catalog extra (openpyxl)"
        ) from exc
    workbook = load_workbook(io.BytesIO(workbook_payload), read_only=True, data_only=True)
    sheet = workbook[workbook.sheetnames[0]]
    headers: dict[str, int] | None = None
    codes: dict[str, str] = {}
    for row in sheet.iter_rows(values_only=True):
        values = ["" if value is None else str(value).strip() for value in row]
        normalized = [normalize_identity_text(value) for value in values]
        if headers is None:
            try:
                headers = {
                    "code": normalized.index("stockcode"),
                    "name": normalized.index("nameofsecurities"),
                    "category": normalized.index("category"),
                    "subcategory": normalized.index("subcategory"),
                }
            except ValueError:
                continue
            continue
        code_index = headers["code"]
        name_index = headers["name"]
        category_index = headers["category"]
        subcategory_index = headers["subcategory"]
        if max(code_index, name_index, category_index, subcategory_index) >= len(values):
            continue
        raw_code = re.sub(r"\.0$", "", values[code_index])
        code = raw_code.zfill(5) if raw_code.isdigit() else raw_code
        category = values[category_index].casefold()
        subcategory = values[subcategory_index].casefold()
        if re.fullmatch(r"\d{5}", code) and category == "equity" and "equity securities" in subcategory:
            codes[code] = values[name_index]
    if headers is None:
        raise SecurityIdentityError("HKEX securities workbook header was not found")
    return codes


def _hk_standard_transfer_codes(workbook_payload: bytes) -> dict[str, str]:
    try:
        import xlrd
    except ImportError as exc:
        raise SecurityIdentityError(
            "HK security-master fallback requires the catalog extra (xlrd)"
        ) from exc
    workbook = xlrd.open_workbook(file_contents=workbook_payload, on_demand=True)
    sheet = workbook.sheet_by_index(0)
    headers: dict[str, int] | None = None
    codes: dict[str, str] = {}
    for row_index in range(sheet.nrows):
        values = [sheet.cell_value(row_index, index) for index in range(sheet.ncols)]
        normalized = [normalize_identity_text(str(value)) for value in values]
        if headers is None:
            try:
                headers = {
                    "code": normalized.index("stockcode"),
                    "name": normalized.index("englishstockshortname"),
                }
            except ValueError:
                continue
            continue
        raw_code_value = values[headers["code"]]
        if isinstance(raw_code_value, float) and raw_code_value.is_integer():
            raw_code = str(int(raw_code_value))
        else:
            raw_code = re.sub(r"\.0$", "", str(raw_code_value).strip())
        code = raw_code.zfill(5) if raw_code.isdigit() and len(raw_code) <= 5 else raw_code
        name = str(values[headers["name"]]).strip()
        if re.fullmatch(r"\d{5}", code) and name:
            codes[code] = name
    if headers is None:
        raise SecurityIdentityError("HKEX standard-transfer workbook header was not found")
    return codes


def _parse_hkex(
    active_payload: bytes,
    inactive_payload: bytes,
    eligible_codes: dict[str, str],
) -> tuple[SecurityRecord, ...]:
    records: dict[str, SecurityRecord] = {}
    sources = (
        (True, HKEX_ACTIVE_STOCK_URL, active_payload),
        (False, HKEX_INACTIVE_STOCK_URL, inactive_payload),
    )
    for active, source_url, payload in sources:
        rows = _json_rows(json.loads(payload.decode("utf-8-sig")))
        for row in rows:
            raw_code = _first_value(
                row, ("stockCode", "STOCK_CODE", "stock_code", "code", "CODE", "c")
            )
            code = raw_code.zfill(5) if raw_code.isdigit() and len(raw_code) <= 5 else raw_code
            if code not in eligible_codes or code in records:
                continue
            name = _first_value(
                row,
                ("companyName", "COMPANY_NAME", "company_name", "name", "NAME", "n"),
            )
            stock_id = _first_value(
                row, ("stockId", "STOCK_ID", "stock_id", "id", "ID", "s")
            )
            if not name:
                continue
            aliases = set(_generated_aliases(name, "HK"))
            english_name = eligible_codes.get(code, "")
            if english_name:
                aliases.add(english_name)
                aliases.update(_generated_aliases(english_name, "HK"))
            records[code] = SecurityRecord(
                canonical_name=name,
                market="HK",
                exchange="HKEX",
                ticker=code,
                security_id=code,
                aliases=tuple(sorted(aliases)),
                active=active,
                source_name="hkex",
                source_url=source_url,
                source_record_id=stock_id or code,
                identifiers={"hkex_stock_id": stock_id} if stock_id else {},
            )
    return tuple(sorted(records.values(), key=_record_sort_key))


def _symbol_directory(payload: bytes, *, nasdaq: bool) -> dict[str, tuple[str, str]]:
    text = payload.decode("utf-8-sig", errors="strict")
    rows = csv.DictReader(io.StringIO(text), delimiter="|")
    result: dict[str, tuple[str, str]] = {}
    exchange_map = {
        "A": "NYSE AMERICAN",
        "N": "NYSE",
        "P": "NYSE ARCA",
        "Z": "BATS",
        "V": "IEX",
    }
    for row in rows:
        symbol_field = "Symbol" if nasdaq else "ACT Symbol"
        symbol = str(row.get(symbol_field) or "").strip().upper()
        if not symbol or symbol.startswith("FILE CREATION TIME"):
            continue
        if str(row.get("Test Issue") or "").strip().upper() == "Y":
            continue
        if str(row.get("ETF") or "").strip().upper() == "Y":
            continue
        exchange = "NASDAQ" if nasdaq else exchange_map.get(
            str(row.get("Exchange") or "").strip().upper()
        )
        if exchange is None:
            continue
        security_name = str(row.get("Security Name") or "").strip()
        result[_ticker_key(symbol, "US")] = (exchange, security_name)
    return result


def _parse_us(sec_payload: bytes, nasdaq_payload: bytes, other_payload: bytes) -> tuple[SecurityRecord, ...]:
    sec_data = json.loads(sec_payload.decode("utf-8-sig"))
    if not isinstance(sec_data, dict):
        raise SecurityIdentityError("SEC company_tickers payload must be an object")
    directory = {
        **_symbol_directory(other_payload, nasdaq=False),
        **_symbol_directory(nasdaq_payload, nasdaq=True),
    }
    records: dict[str, SecurityRecord] = {}
    for row in sec_data.values():
        if not isinstance(row, dict):
            continue
        ticker = str(row.get("ticker") or "").strip().upper()
        title = str(row.get("title") or "").strip()
        key = _ticker_key(ticker, "US")
        if not key or not title or key not in directory:
            continue
        exchange, directory_name = directory[key]
        cik_raw = row.get("cik_str")
        if isinstance(cik_raw, bool) or not isinstance(cik_raw, (int, str)):
            continue
        try:
            cik = f"{int(cik_raw):010d}"
        except (TypeError, ValueError):
            continue
        aliases = set(_generated_aliases(title, "US"))
        if directory_name:
            aliases.add(directory_name)
            aliases.update(_generated_aliases(directory_name, "US"))
        records[ticker] = SecurityRecord(
            canonical_name=title,
            market="US",
            exchange=exchange,
            ticker=ticker,
            security_id=ticker,
            aliases=tuple(sorted(aliases)),
            active=True,
            source_name="sec_nasdaq",
            source_url=SEC_TICKER_URL,
            source_record_id=cik,
            identifiers={"cik": cik},
        )
    return tuple(sorted(records.values(), key=_record_sort_key))


class OfficialSecurityMasterRefresher:
    """Refresh each official market snapshot independently and keep stale successes."""

    def __init__(
        self,
        store: SecurityMasterStore,
        *,
        fetch_bytes: Callable[[str], bytes] | None = None,
        clock: Callable[[], str] = _utc_now,
        minimum_records: dict[str, int] | None = None,
    ):
        if not isinstance(store, SecurityMasterStore):
            raise TypeError("store must be SecurityMasterStore")
        self.store = store
        self.fetch_bytes = fetch_bytes or self._fetch
        self.clock = clock
        self.minimum_records = dict(_DEFAULT_MINIMUM_RECORDS)
        for raw_market, raw_value in (minimum_records or {}).items():
            market = _market(raw_market)
            if isinstance(raw_value, bool) or not isinstance(raw_value, int) or raw_value < 1:
                raise ValueError(f"minimum_records[{market}] must be a positive integer")
            self.minimum_records[market] = raw_value

    @staticmethod
    def _fetch(url: str) -> bytes:
        user_agent = os.environ.get(
            "SEC_USER_AGENT", "company-wiki/0.1 source-catalog security-master"
        )
        response = requests.get(
            url,
            headers={"User-Agent": user_agent, "Accept": "*/*"},
            timeout=30,
        )
        response.raise_for_status()
        return response.content

    def _refresh_market(self, market: str) -> tuple[tuple[SecurityRecord, ...], tuple[str, ...]]:
        if market == "CN":
            return _parse_cninfo(self.fetch_bytes(CNINFO_STOCK_URL)), (CNINFO_STOCK_URL,)
        if market == "HK":
            active_payload = self.fetch_bytes(HKEX_ACTIVE_STOCK_URL)
            inactive_payload = self.fetch_bytes(HKEX_INACTIVE_STOCK_URL)
            primary_codes = _hk_equity_codes(self.fetch_bytes(HKEX_SECURITIES_URL))
            records = _parse_hkex(active_payload, inactive_payload, primary_codes)
            sources = [HKEX_ACTIVE_STOCK_URL, HKEX_INACTIVE_STOCK_URL, HKEX_SECURITIES_URL]
            if len(records) < self.minimum_records["HK"]:
                fallback_codes = _hk_standard_transfer_codes(
                    self.fetch_bytes(HKEX_STANDARD_TRANSFER_URL)
                )
                fallback_records = _parse_hkex(active_payload, inactive_payload, fallback_codes)
                if len(fallback_records) > len(records):
                    records = fallback_records
                sources.append(HKEX_STANDARD_TRANSFER_URL)
            return (
                records,
                tuple(sources),
            )
        if market == "US":
            return (
                _parse_us(
                    self.fetch_bytes(SEC_TICKER_URL),
                    self.fetch_bytes(NASDAQ_LISTED_URL),
                    self.fetch_bytes(NASDAQ_OTHER_LISTED_URL),
                ),
                (SEC_TICKER_URL, NASDAQ_LISTED_URL, NASDAQ_OTHER_LISTED_URL),
            )
        raise SecurityIdentityError(f"unsupported market: {market}")

    def refresh(self, *, markets: tuple[str, ...] = SECURITY_MARKETS) -> dict[str, Any]:
        selected = tuple(dict.fromkeys(_market(item) for item in markets))
        report: dict[str, Any] = {}
        for market in selected:
            retrieved_at = self.clock()
            try:
                records, sources = self._refresh_market(market)
                minimum = self.minimum_records[market]
                if len(records) < minimum:
                    raise SecurityIdentityError(
                        f"{market} refresh returned {len(records)} company securities; minimum is {minimum}"
                    )
                path = self.store.write_market(
                    market,
                    records,
                    retrieved_at=retrieved_at,
                    sources=sources,
                )
                report[market] = {
                    "status": "refreshed",
                    "records": len(records),
                    "retrieved_at": retrieved_at,
                    "path": str(path),
                    "sources": list(sources),
                    "error": None,
                }
            except Exception as exc:
                _logger.debug("security master refresh failed for market %s", market, exc_info=True)
                report[market] = {
                    "status": "stale_cache" if self.store.has_market(market) else "failed",
                    "records": None,
                    "retrieved_at": None,
                    "path": str(self.store.path_for(market)),
                    "sources": None,
                    "error": f"{type(exc).__name__}: {str(exc)[:500]}",
                }
        return report


__all__ = [
    "CNINFO_STOCK_URL",
    "HKEX_ACTIVE_STOCK_URL",
    "HKEX_INACTIVE_STOCK_URL",
    "HKEX_SECURITIES_URL",
    "HKEX_STANDARD_TRANSFER_URL",
    "IdentityCandidate",
    "IdentityResult",
    "IdentityStatus",
    "IDENTITY_RESULT_SCHEMA_VERSION",
    "NASDAQ_LISTED_URL",
    "NASDAQ_OTHER_LISTED_URL",
    "OfficialSecurityMasterRefresher",
    "SECURITY_IDENTITY_SCHEMA_VERSION",
    "SECURITY_MARKETS",
    "SEC_TICKER_URL",
    "SecurityIdentityError",
    "SecurityIdentityResolutionError",
    "SecurityIdentityResolver",
    "SecurityMaster",
    "SecurityMasterStore",
    "SecurityMasterUnavailableError",
    "SecurityRecord",
    "cross_market_issuer_link_ids",
    "load_identity_master",
    "normalize_identity_text",
    "security_listing_key",
]
