"""Read-only scanners for company raw trees, generic directories, and dayu portfolios."""

from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import partial
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import re
import sqlite3
import unicodedata
import uuid
from typing import Any, Callable, Iterator

from company_wiki.source_contract import SourceManifest, SourceReadError, SourceType

from .admission import (
    FOCUS_RELATIVE_PREFIX,
    FOCUS_ROOT_ID,
    evaluate_admission,
)
from .assertion_values import source_fact_projection
from .assertion_records import current_fact_record
from .document_kinds import SIDECAR_KIND_MAP as _SIDECAR_KIND_MAP
from .adapters.dayu import (
    construct_edgar_url as _construct_edgar_url,
    enrich_dayu_metadata as _enrich_dayu_portfolio_metadata,
    is_dayu_document,
    read_dayu_metadata,
    sole_dayu_primary,
)
from .acquisition_sidecar import (
    ACQUISITION_SIDECAR_SUFFIX,
    read_acquisition_sidecar,
)
from .filesystem_discovery import SKIP_DIRS, walk_document_files
from .models import CatalogConfig, DOCUMENT_EXTENSIONS, SCANNER_VERSION, RootSpec, ScanReport
from .store import CatalogStore, canonical_json, metadata_object, metadata_state
from .source_group_scope import SourceRegistrationScope, filing_group_key
from .source_location import relative_source_path
from .scan_contract import ScanCandidate as _Candidate
from .scan_contract import infer_company_name as _infer_company


_DATE_RE = re.compile(r"(?<!\d)(20\d{2})[-_.年](0[1-9]|1[0-2]|[1-9])[-_.月](0[1-9]|[12]\d|3[01]|[1-9])")


@dataclass(frozen=True)
class _FileObservation:
    path: Path
    device: int
    inode: int
    size: int
    mtime_ns: int
    ctime_ns: int

    @classmethod
    def read(cls, path: Path) -> _FileObservation:
        resolved = path.resolve(strict=True)
        return cls._from_stat(resolved, resolved.stat())

    @classmethod
    def _from_stat(cls, resolved: Path, stat: os.stat_result) -> _FileObservation:
        return cls(resolved, stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)

    def matches(self, path: Path) -> bool:
        return self == self._from_stat(self.path, path.stat())


@dataclass(frozen=True)
class _ObservedFile:
    candidate: _Candidate
    source_id: str | None
    content_sha256: str | None
    physical: _FileObservation
    mime_type: str
    manifest_json: str | None
    reused: bool
    error: str | None
    known_error: bool = False


@dataclass(frozen=True)
class _ObservedGroup:
    root: RootSpec
    key: str
    document_id: str
    primary: _ObservedFile | None
    files: tuple[_ObservedFile, ...]
    obsolete_document_ids: tuple[str, ...]
    title: str
    source_type: str
    document_kind: str
    published: str | None
    source_status: str
    document_metadata: dict[str, Any]
    entity: tuple[str, str, str, float, str]


_SCAN_WRITE_BATCH_SIZE = 250


class _ScanPublication:
    """Bound prepared groups in memory and hold SQLite only while publishing."""

    def __init__(self, store: CatalogStore, *, budget=None) -> None:
        self._store = store
        self._budget = budget
        self._writes: list[Callable[[sqlite3.Connection], None]] = []
        self._files: list[_ObservedFile] = []

    def add(
        self,
        write: Callable[[sqlite3.Connection], None],
        files: tuple[_ObservedFile, ...] = (),
    ) -> None:
        self._writes.append(write)
        self._files.extend(files)
        # Preserve the original bounded catalog batch size.
        if len(self._writes) == _SCAN_WRITE_BATCH_SIZE:
            with self.publish():
                pass

    @contextmanager
    def publish(self) -> Iterator[CatalogStore]:
        if self._budget is not None:
            self._budget.check()
        with self._store.coalesced_transactions():
            # A competing SQLite writer can delay BEGIN after preparation.
            # Compare only file identity here; paths, content and metadata were
            # already observed without the write lock.
            for item in self._files:
                if self._budget is not None:
                    self._budget.check()
                if not item.physical.matches(item.candidate.path):
                    raise OSError("source file changed during catalog scan")
            with self._store.transaction() as connection:
                for write in self._writes:
                    write(connection)
            yield self._store
        self._writes.clear()
        self._files.clear()


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _location_id(root_id: str, relative_path: str) -> str:
    return "urn:company-wiki:location:sha256:" + _sha256_text(root_id + "\0" + relative_path)


def _document_id_for_source(source_id: str) -> str:
    return "urn:company-wiki:document:sha256:" + source_id.rsplit(":", 1)[-1]


def _logical_document_id(root_id: str, group_key: str) -> str:
    return "urn:company-wiki:document-logical:sha256:" + _sha256_text(root_id + "\0" + group_key)


def _mime_type(path: Path) -> str:
    extension = path.suffix.lower()
    overrides = {
        ".md": "text/markdown",
        ".mht": "multipart/related",
        ".xsd": "application/xml",
        ".xml": "application/xml",
        ".json": "application/json",
        # Office handlers must be available on servers without an Office
        # MIME registry, and use the same carrier identity on all platforms.
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    }
    if extension in overrides:
        return overrides[extension]
    guessed = mimetypes.guess_type(path.name)[0]
    return (guessed or "application/octet-stream").lower()


def _published_date(text: str) -> str | None:
    match = _DATE_RE.search(text)
    if not match:
        return None
    try:
        return datetime(int(match.group(1)), int(match.group(2)), int(match.group(3))).date().isoformat()
    except ValueError:
        return None


def _classification(path: Path, *, root_kind: str, metadata: dict[str, Any]) -> tuple[str, SourceType]:
    form = str(metadata.get("form_type") or "").casefold()
    text = re.sub(
        r"[_-]+",
        " ",
        path.stem + " " + str(metadata.get("source_title") or "") + " " + form,
    ).casefold()
    # --- trust order: sidecar > form_type > precise keywords > weak keywords ---
    # 1. explicit sidecar document_kind (highest trust)
    sidecar_kind = str(metadata.get("document_kind") or "").strip().lower()
    if sidecar_kind in _SIDECAR_KIND_MAP:
        st, kind = _SIDECAR_KIND_MAP[sidecar_kind]
        return kind, st
    # 2. broker research commentary must precede annual/semi/quarterly checks
    if any(token in text for token in ("点评", "深度报告", "调研报告")):
        return "broker_research", SourceType.BROKER_RESEARCH
    # 3. explicit form_type (regulatory filing)
    if form in {"10-k", "20-f", "40-f"} or "20f" in text or "10k" in text or "40f" in text:
        return "annual_report", SourceType.REGULATORY_FILING
    # 3b. dayu portfolio form_type codes (FY/H1/Q1-Q3) — the portfolio
    # meta.json carries these; titles are Traditional Chinese (年報 etc.).
    if form in {"fy", "10k"}:
        return "annual_report", SourceType.REGULATORY_FILING
    if form in {"h1", "h2"}:
        return "semi_annual_report", SourceType.REGULATORY_FILING
    if form in {"q1", "q2", "q3", "q4"}:
        return "quarterly_report", SourceType.REGULATORY_FILING
    # 4. semi-annual BEFORE annual (半年度 contains 年度)
    if any(token in text for token in ("半年度", "半年报", "中期報告", "中期报告", "interim report")):
        return "semi_annual_report", SourceType.REGULATORY_FILING
    # 5. quarterly
    if any(
        token in text
        for token in ("季度报告", "季度報告", "一季报", "三季报", "quarterly report")
    ):
        return "quarterly_report", SourceType.REGULATORY_FILING
    # 6. annual report (after semi/quarterly exclusion)
    if any(token in text for token in ("年度报告", "年报", "年報", "annual report")):
        return "annual_report", SourceType.REGULATORY_FILING
    if root_kind == "dayu_portfolio":
        return "regulatory_filing", SourceType.REGULATORY_FILING
    if any(
        token in text
        for token in ("电话会议纪要", "业绩电话会", "earnings call transcript")
    ):
        return "investor_call_transcript", SourceType.INVESTOR_RELATIONS
    if any(token in text for token in ("投资者关系", "调研", "路演", "业绩说明会", "investor relation")):
        return "investor_relations", SourceType.INVESTOR_RELATIONS
    financing_kind = _financing_prospectus_kind(text)
    if financing_kind is not None:
        return financing_kind, SourceType.PROSPECTUS
    if any(token in text for token in ("招股", "prospectus")):
        return "prospectus", SourceType.PROSPECTUS
    if root_kind == "directory":
        return "broker_research", SourceType.BROKER_RESEARCH
    if path.suffix.lower() == ".md" and "news" in {part.casefold() for part in path.parts}:
        return "news", SourceType.ORIGINAL_NEWS
    return "other", SourceType.OTHER


def _financing_prospectus_kind(text: str) -> str | None:
    """Recognize financing prospectuses, not notices merely announcing issuance."""
    if "convertible bond prospectus" in text:
        return "convertible_bond_prospectus"
    if "equity offering prospectus" in text:
        return "equity_offering_prospectus"
    if "募集说明书" not in text and "募集說明書" not in text:
        return None
    if any(token in text for token in ("可转换公司债券", "可转换债券", "可轉換公司債券", "可轉換債券")):
        return "convertible_bond_prospectus"
    if "发行股票" in text or "發行股票" in text:
        return "equity_offering_prospectus"
    return None


def _entity(entity_name: str | None, root_id: str) -> tuple[str, str, str, float, str]:
    if entity_name:
        if re.fullmatch(r"[A-Za-z0-9._-]+", entity_name):
            return f"ticker:{entity_name.upper()}", entity_name, "ticker", 1.0, "path_ticker"
        return f"company-name:{entity_name}", entity_name, "company", 1.0, "company_raw_path"
    return f"unresolved:{root_id}", f"Unresolved ({root_id})", "unresolved", 0.0, "unresolved"


def _company_names(config: CatalogConfig) -> tuple[str, ...]:
    names: set[str] = set()
    for root in config.roots:
        if root.kind != "company_raw" or not root.path.is_dir():
            continue
        for child in root.path.iterdir():
            if child.is_dir() and (child / "raw").is_dir():
                names.add(unicodedata.normalize("NFC", child.name))
    return tuple(sorted(names, key=lambda value: (-len(value), value.casefold())))


def _load_dayu_portfolio_urls(config: CatalogConfig) -> dict[str, str]:
    """Build company_name -> source_url from dayu portfolio meta.json files,
    so company_raw documents whose sidecar lacks a URL can be enriched
    (Phase 16.1).  Only entries that carry a source_url are indexed."""
    mapping: dict[str, str] = {}
    for root in config.roots:
        if root.kind != "dayu_portfolio" or not root.path.is_dir():
            continue
        for meta_path in root.path.rglob("meta.json"):
            try:
                payload = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            if not isinstance(payload, dict):
                continue
            url = str(payload.get("source_url") or "").strip()
            if not url:
                continue
            company_name = str(payload.get("company_name") or "").strip()
            if company_name:
                mapping.setdefault(company_name, url)
    return mapping


def _load_security_master_identity(catalog_dir: Path) -> dict[str, tuple[str, str]]:
    """Build provider org id → (market, security_id) from the security-master
    snapshots, so a dayu meta.json's provider_company_id can propagate
    identity into ingested documents (Phase 15.4)."""
    mapping: dict[str, tuple[str, str]] = {}
    master_dir = catalog_dir / "security_master"
    if not master_dir.is_dir():
        return mapping
    for market in ("cn", "hk", "us"):
        master_file = master_dir / f"{market}.json"
        if not master_file.is_file():
            continue
        try:
            payload = json.loads(master_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        records = payload.get("records") if isinstance(payload, dict) else None
        if not isinstance(records, list):
            continue
        for record in records:
            if not isinstance(record, dict):
                continue
            identifiers = record.get("identifiers")
            if not isinstance(identifiers, dict):
                identifiers = {}
            org = str(
                record.get("source_record_id") or identifiers.get("org_id") or ""
            ).strip()
            market_value = str(record.get("market") or "").strip().upper()
            security_id = str(record.get("security_id") or "").strip()
            if org and market_value and security_id:
                mapping.setdefault(org, (market_value, security_id))
    return mapping


def _scan_root_v1(
    root: RootSpec,
    company_names: tuple[str, ...],
    *,
    progress: Callable[..., None] | None = None,
    master_identity: dict[str, tuple[str, str]] | None = None,
    portfolio_urls: dict[str, str] | None = None,
    relative_paths: set[str] | None = None,
    metadata_reader=None, file_walker=None,
) -> tuple[list[_Candidate], int, int]:
    read_metadata = metadata_reader or read_acquisition_sidecar
    candidates: list[_Candidate] = []
    excluded = 0
    policy_excluded = 0
    if root.kind == "company_raw":
        companies = sorted(
            ({root.path / value.split("/", 1)[0] for value in relative_paths}
             if relative_paths is not None else {item for item in root.path.iterdir() if item.is_dir()}),
            key=lambda item: item.name,
        )
        for company_index, company in enumerate(companies, start=1):
            if relative_paths is not None and not any(
                value.startswith(company.name + "/") for value in relative_paths
            ):
                continue
            if progress is not None:
                progress(
                    current_path=str(company.resolve(strict=False)),
                    current=company_index,
                    total=len(companies),
                    detail=f"enumerating root {root.root_id}",
                )
            paths = (SourceRegistrationScope(root.root_id, frozenset(relative_paths)).company_paths(
                root.path, company.name, ACQUISITION_SIDECAR_SUFFIX)
                     if relative_paths is not None else SourceRegistrationScope.all_company_paths(root.path, company.name))
            sidecars = {
                str(path)[: -len(ACQUISITION_SIDECAR_SUFFIX)]: path
                for path in paths
                if path.name.endswith(ACQUISITION_SIDECAR_SUFFIX)
            }
            primary_paths = [
                path for path in paths if not path.name.endswith(ACQUISITION_SIDECAR_SUFFIX)
            ]
            for path in primary_paths:
                relative = relative_source_path(path, root.path)
                sidecar = sidecars.get(str(path))
                metadata: dict[str, Any] = read_metadata(sidecar) if sidecar else {}
                # Phase 16.1: a sidecar without any source URL is enriched
                # from the matching dayu portfolio meta.json (by company name).
                if not metadata.get("source_url") and not metadata.get("https_url"):
                    portfolio_url = (portfolio_urls or {}).get(company.name)
                    if portfolio_url:
                        metadata = dict(metadata)
                        metadata["source_url"] = portfolio_url
                # Phase 18.4: SEC company_raw documents are deterministically
                # US-listed (same rule as the dayu portfolio pilot): backfill
                # market/security identity when the sidecar omits it, so
                # capture-ready handles resolve by market.
                form_type = str(metadata.get("form_type") or "").upper()
                is_sec = bool(
                    metadata.get("accession_number")
                    or str(metadata.get("provider") or "").strip().lower() == "sec"
                    or form_type.startswith(("10-", "20-", "6-"))
                )
                if not metadata.get("market") and is_sec:
                    metadata = dict(metadata)
                    metadata["market"] = "US"
                if not metadata.get("security_id") and metadata.get("ticker"):
                    metadata = dict(metadata)
                    metadata["security_id"] = str(metadata["ticker"])
                candidates.append(
                    _Candidate(
                        root,
                        path,
                        relative,
                        relative,
                        "original_primary",
                        company.name,
                        metadata,
                        "active",
                    )
                )
                if sidecar is not None:
                    candidates.append(
                        _Candidate(
                            root,
                            sidecar,
                            relative_source_path(sidecar, root.path),
                            relative,
                            "metadata",
                            company.name,
                            metadata,
                            "active",
                        )
                    )
            primary_names = {str(path) for path in primary_paths}
            for target, sidecar in sorted(sidecars.items()):
                if target in primary_names:
                    continue
                relative = relative_source_path(sidecar, root.path)
                candidates.append(
                    _Candidate(
                        root,
                        sidecar,
                        relative,
                        relative[: -len(ACQUISITION_SIDECAR_SUFFIX)],
                        "metadata",
                        company.name,
                        read_metadata(sidecar),
                        "incomplete",
                    )
                )
    elif root.kind == "directory":
        entries = (SourceRegistrationScope(root.root_id, frozenset(relative_paths)).directory_entries(
            root.path, ACQUISITION_SIDECAR_SUFFIX) if relative_paths is not None else os.walk(root.path))
        for directory_index, (current, directories, files) in enumerate(
            entries,
            start=1,
        ):
            directories[:] = [name for name in directories if name not in SKIP_DIRS]
            current_path = Path(current)
            if progress is not None:
                progress(
                    current_path=str(current_path.resolve(strict=False)),
                    current=directory_index,
                    total=0,
                    detail=f"enumerating root {root.root_id}",
                )
            supported: list[Path] = []
            for name in files:
                path = current_path / name
                if path.suffix.lower() not in DOCUMENT_EXTENSIONS:
                    excluded += 1
                    continue
                supported.append(path)
            relative_dir = relative_source_path(current_path, root.path)
            # WU-702: route-configured focus scope; legacy FOCUS constants
            # remain only for v1 configs without routes
            if root.routes:
                focus_scope = root.route_matches(relative_dir)
            else:
                focus_scope = root.root_id == FOCUS_ROOT_ID and (
                    relative_dir == FOCUS_RELATIVE_PREFIX
                    or relative_dir.startswith(FOCUS_RELATIVE_PREFIX + "/")
                )
            if not focus_scope:
                # Legacy behavior for every directory outside the exact
                # 重点关注 subtree: each supported file (including .source.json)
                # is a standalone primary document.  A primary with a sibling
                # .source.json sidecar carries the sidecar metadata (FC-501
                # sidecar contract; FC-505: the Dropbox root must never be
                # resolvable-MISSING when the sidecar evidence exists).
                for path in supported:
                    relative = relative_source_path(path, root.path)
                    metadata = {}
                    if not path.name.endswith(ACQUISITION_SIDECAR_SUFFIX):
                        sidecar = path.with_name(
                            path.name + ACQUISITION_SIDECAR_SUFFIX
                        )
                        if sidecar.is_file():
                            metadata = read_metadata(sidecar)
                    candidates.append(
                        _Candidate(
                            root,
                            path,
                            relative,
                            relative,
                            "original_primary",
                            _infer_company(relative, company_names),
                            metadata,
                            "active",
                            None,
                        )
                    )
                continue
            sidecars = {
                str(path)[: -len(ACQUISITION_SIDECAR_SUFFIX)]: path
                for path in supported
                if path.name.endswith(ACQUISITION_SIDECAR_SUFFIX)
            }
            primary_paths = [
                path
                for path in supported
                if not path.name.endswith(ACQUISITION_SIDECAR_SUFFIX)
            ]
            for path in primary_paths:
                relative = relative_source_path(path, root.path)
                sidecar = sidecars.get(str(path))
                metadata = read_metadata(sidecar) if sidecar else {}
                if root.kind == "dayu_portfolio":
                    metadata = _enrich_dayu_portfolio_metadata(path, metadata, metadata_reader=metadata_reader)
                admission = evaluate_admission(
                    root_id=root.root_id,
                    relative_path=relative,
                    metadata=metadata,
                )
                if admission is not None and not admission.admitted:
                    policy_excluded += 1
                    excluded += 1
                    if sidecar is not None:
                        policy_excluded += 1
                        excluded += 1
                    continue
                entity_name = _infer_company(relative, company_names)
                candidates.append(
                    _Candidate(
                        root,
                        path,
                        relative,
                        relative,
                        "original_primary",
                        entity_name,
                        metadata,
                        "active",
                        admission,
                    )
                )
                if sidecar is not None:
                    candidates.append(
                        _Candidate(
                            root,
                            sidecar,
                            relative_source_path(sidecar, root.path),
                            relative,
                            "metadata",
                            entity_name,
                            metadata,
                            "active",
                            admission,
                        )
                    )
            primary_names = {str(path) for path in primary_paths}
            for target, sidecar in sidecars.items():
                if target in primary_names:
                    continue
                excluded += 1
                orphan_decision = evaluate_admission(
                    root_id=root.root_id,
                    relative_path=relative_source_path(sidecar, root.path),
                    metadata=read_metadata(sidecar),
                )
                if orphan_decision is not None:
                    policy_excluded += 1
    else:
        raw_groups: dict[str, list[Path]] = defaultdict(list)
        paths_to_visit = (SourceRegistrationScope(root.root_id, frozenset(relative_paths)).filing_paths(
            root.path, file_walker or walk_document_files) if relative_paths is not None else walk_document_files(root.path))
        for file_index, path in enumerate(paths_to_visit, start=1):
            if progress is not None and file_index % 100 == 1:
                progress(
                    current_path=str(path.resolve(strict=False)),
                    current=file_index,
                    total=0,
                    detail=f"enumerating root {root.root_id}",
                )
            relative = relative_source_path(path, root.path)
            parts = Path(relative).parts
            if len(parts) >= 3 and parts[1] == "filings":
                if len(parts) >= 4 and parts[2] == ".rejections":
                    group_key = Path(*parts[:4]).as_posix()
                else:
                    group_key = Path(*parts[:3]).as_posix()
            else:
                group_key = relative
            raw_groups[group_key].append(path)
        for group_key, paths in sorted(raw_groups.items()):
            parts = Path(group_key).parts
            ticker = parts[0] if parts else None
            group_dir = root.path.joinpath(*parts) if len(paths) > 1 or Path(group_key).suffix == "" else paths[0].parent
            group_cache = read_dayu_metadata(group_dir / "meta.json", metadata_reader)
            metadata = dict(group_cache)
            # Phase 15.4: propagate identity that exists upstream but is not
            # carried in the dayu meta.json (provider_company_id ↔ security
            # master org id), so ingested documents are not identity-less.
            if master_identity and (
                not metadata.get("market") or not metadata.get("security_id")
            ):
                org = str(metadata.get("provider_company_id") or "").strip()
                org = org.rsplit(":", 1)[-1] if org else ""
                resolved = master_identity.get(org) if org else None
                if resolved is not None:
                    market_value, security_id = resolved
                    metadata.setdefault("market", market_value)
                    metadata.setdefault("security_id", security_id)
            # Phase 16.1: SEC documents without a source URL get a
            # deterministically constructed EDGAR URL (accession_number).
            if not metadata.get("source_url") and not metadata.get("https_url"):
                edgar_url = _construct_edgar_url(metadata)
                if edgar_url is not None:
                    metadata.setdefault("source_url", edgar_url)
            # Phase 17 pilot: SEC dayu documents are deterministically
            # US-listed; carry market/security identity when the upstream
            # meta.json omits it, so capture-ready handles can resolve
            # (Alphabet 10-K capture_ready deadlock).
            if not metadata.get("market") and metadata.get("accession_number"):
                metadata["market"] = "US"
            if not metadata.get("security_id") and metadata.get("ticker"):
                metadata["security_id"] = str(metadata["ticker"])
            # ADR-008 Strategy B: HK/CN dayu documents carry the bare ticker
            # only; backfill market from the entity-level meta.json
            # (portfolio/<ticker>/meta.json) and security_id from the ticker.
            # The resolver normalizes leading zeros ("02020" == "2020").
            if not metadata.get("security_id") and metadata.get("ticker"):
                metadata["security_id"] = str(metadata["ticker"])
            if not metadata.get("market") and ticker:
                entity_meta_path = root.path / ticker / "meta.json"
                entity_payload = read_dayu_metadata(entity_meta_path, metadata_reader)
                market_value = str(entity_payload.get("market") or "").strip()
                if market_value:
                    metadata["market"] = market_value
            names = {path.name: path for path in paths}
            selected = str(metadata.get("selected_primary_document") or "")
            primary = str(metadata.get("primary_document") or "")
            preferred: Path | None = None
            for name in (selected, primary):
                if name in names and is_dayu_document(names[name]):
                    preferred = names[name]
                    break
            directed = None
            if relative_paths is not None:
                candidate = sole_dayu_primary(paths)
                if candidate is not None and relative_source_path(candidate, root.path) in relative_paths:
                    directed = preferred = candidate
            if preferred is None:
                preferred = next((path for path in paths if path.suffix.lower() == ".pdf"), None)
            if preferred is None:
                preferred = next(
                    (path for path in paths if path.suffix.lower() in {".htm", ".html"} and path.name != "meta.json"),
                    None,
                )
            if preferred is None:
                preferred = next(
                    (
                        path
                        for path in paths
                        if is_dayu_document(path)
                    ),
                    None,
                )
            if preferred is None:
                # Metadata-only group (no preferred file): do not ingest a
                # document (Phase 15.4).  dayu stages meta.json before bytes
                # exist; byte-less placeholder documents polluted the catalog
                # with identity-less records that blocked reuse and download.
                # The group is re-evaluated on the next scan once a preferred
                # file appears.
                continue
            rejected = ".rejections" in parts
            complete = metadata.get("ingest_complete") is True
            if directed is not None and directed == preferred and type(group_cache.get("ingest_complete")) is not bool:
                # Registration offers the selected raw file to the downstream proof.
                complete = True
            if rejected:
                source_status = "upstream_rejected"
            elif preferred is None:
                source_status = "incomplete"
            else:
                source_status = "active" if complete or len(paths) == 1 else "incomplete"
            for path in sorted(paths):
                if path.name == "meta.json" or path.name.endswith("manifest.json"):
                    role = "metadata"
                elif path.name.endswith("_docling.json"):
                    role = "processed_docling"
                elif preferred is not None and path == preferred:
                    role = "original_primary"
                else:
                    role = "original_attachment"
                candidates.append(
                    _Candidate(
                        root,
                        path,
                        relative_source_path(path, root.path),
                        group_key,
                        role,
                        ticker,
                        metadata,
                        source_status,
                    )
                )
    return candidates, excluded, policy_excluded


def _observe_file(
    candidate: _Candidate,
    *,
    existing: Any,
    scan_time: str,
    document_kind: str,
    source_type: SourceType,
    entity_id: str,
    budget=None,
) -> _ObservedFile:
    physical = _FileObservation.read(candidate.path)
    if (
        budget is None
        and existing is not None
        and existing["source_id"]
        and existing["manifest_json"]
        and existing["observed_size"] == physical.size
        and existing["observed_mtime_ns"] == physical.mtime_ns
    ):
        # F-B10R2-MISSINGFILE family, site 4 (scanner, owner instruction 2026-09-18): the
        # size+mtime shortcut used to parse the stored manifest UNGUARDED, so ONE damaged
        # manifest column aborted the whole scan.  A manifest that cannot be read is simply
        # not a reuse candidate: fall through and re-hash the file, which rewrites a fresh
        # manifest and leaves the scan running.  Both failure shapes are covered - a value
        # that is not a JSON object (`metadata_state` reports why) and an object that is
        # missing a required field (`SourceManifest.from_dict` raises).
        manifest_payload, manifest_state = metadata_state(existing["manifest_json"])
        if manifest_state is None:
            try:
                manifest = SourceManifest.from_dict(manifest_payload)
            except (KeyError, TypeError, ValueError):
                manifest = None
            if manifest is not None and (
                candidate.role != "original_primary"
                or not candidate.group_metadata.get("content_sha256")
                or manifest.content_sha256 == candidate.group_metadata["content_sha256"]
            ):
                return _ObservedFile(
                    candidate,
                    manifest.source_id,
                    manifest.content_sha256,
                    physical,
                    manifest.mime_type,
                    manifest.canonical_json(),
                    True,
                    None,
                    False,
                )
    mime_type = _mime_type(candidate.path)
    try:
        collector_name = f"filesystem-catalog-{candidate.root.root_id}"
        collector_version = SCANNER_VERSION
        retrieved_at = scan_time
        if candidate.role == "original_primary" and candidate.group_metadata:
            collector_name = str(
                candidate.group_metadata.get("adapter_name") or collector_name
            )
            collector_version = str(
                candidate.group_metadata.get("adapter_version") or collector_version
            )
            retrieved_at = str(
                candidate.group_metadata.get("retrieved_at") or retrieved_at
            )
        manifest_values: dict[str, Any] = dict(
            entity_ids=(entity_id,),
            source_type=source_type if candidate.role == "original_primary" else SourceType.OTHER,
            published_date=(
                str(candidate.group_metadata.get("filing_date"))
                if candidate.group_metadata.get("filing_date")
                else _published_date(candidate.path.name)
            ),
            retrieved_at=retrieved_at,
            collector_name=collector_name,
            collector_version=collector_version,
            mime_type=mime_type,
        )
        if budget is None:
            manifest = SourceManifest.from_file(
                root=candidate.root.path, file_path=candidate.path,
                entity_ids=manifest_values["entity_ids"],
                source_type=manifest_values["source_type"],
                published_date=manifest_values["published_date"],
                retrieved_at=manifest_values["retrieved_at"],
                collector_name=manifest_values["collector_name"],
                collector_version=manifest_values["collector_version"],
                mime_type=manifest_values["mime_type"],
            )
        else:
            # Budget-mode registration must hash actual bytes, not trust stat/cache.
            from company_wiki.source_contract.source_manifest import (
                SOURCE_MANIFEST_SCHEMA_VERSION, ImmutableStatus, source_id_for_sha256,
            )
            digest, actual_size = budget.hash_file(candidate.path, root=candidate.root.path,
                                                   original=candidate.role == "original_primary")
            manifest = SourceManifest(schema_version=SOURCE_MANIFEST_SCHEMA_VERSION,
                                      source_id=source_id_for_sha256(digest),
                                      original_path=candidate.relative_path,
                                      content_sha256=digest, byte_size=actual_size,
                                      immutable_status=ImmutableStatus.VERIFIED,
                                      entity_ids=manifest_values["entity_ids"],
                                      source_type=manifest_values["source_type"],
                                      published_date=manifest_values["published_date"],
                                      retrieved_at=manifest_values["retrieved_at"],
                                      collector_name=manifest_values["collector_name"],
                                      collector_version=manifest_values["collector_version"],
                                      mime_type=manifest_values["mime_type"])
        expected_sha256 = candidate.group_metadata.get("content_sha256")
        if (
            candidate.role == "original_primary"
            and expected_sha256
            and manifest.content_sha256 != expected_sha256
        ):
            raise ValueError("acquisition sidecar SHA-256 does not match source bytes")
    except Exception as exc:
        if budget is not None:
            if isinstance(exc, SourceReadError):
                raise
        error = f"{type(exc).__name__}: {exc}"
        known_error = bool(
            existing is not None
            and existing["location_status"] == "quarantined"
            and existing["observed_size"] == physical.size
            and existing["observed_mtime_ns"] == physical.mtime_ns
            and existing["error"] == error
        )
        return _ObservedFile(
            candidate,
            None,
            None,
            physical,
            mime_type,
            None,
            False,
            error,
            known_error,
        )
    return _ObservedFile(
        candidate,
        manifest.source_id,
        manifest.content_sha256,
        physical,
        manifest.mime_type,
        manifest.canonical_json(),
        False,
        None,
        False,
    )


def _select_roots(
    config: CatalogConfig,
    root_ids: set[str] | None,
) -> tuple[RootSpec, ...]:
    selected_roots = tuple(
        root for root in config.roots if root_ids is None or root.root_id in root_ids
    )
    if not selected_roots:
        raise ValueError("no configured roots matched root_ids")
    if root_ids is not None:
        unknown = root_ids - {root.root_id for root in config.roots}
        if unknown:
            raise ValueError(f"unknown root_ids: {sorted(unknown)}")
    return selected_roots


def _begin_scan_run(store: CatalogStore, run_id: str, scan_time: str) -> None:
    with store.transaction() as connection:
        connection.execute(
            "UPDATE scan_runs SET completed_at=?,status='interrupted' WHERE status='running'",
            (scan_time,),
        )
        connection.execute(
            "INSERT INTO scan_runs(run_id,started_at,status) VALUES(?,?,?)",
            (run_id, scan_time, "running"),
        )


def _interrupt_scan_run(store: CatalogStore, run_id: str, scan_time: str) -> None:
    with store.transaction() as connection:
        connection.execute(
            """INSERT INTO scan_runs(run_id,started_at,completed_at,status)
            VALUES(?,?,?,'interrupted') ON CONFLICT(run_id) DO UPDATE SET
            completed_at=excluded.completed_at,status=excluded.status
            WHERE scan_runs.status='running'""",
            (run_id, scan_time, _utc_now()),
        )


def _publish_group(
    connection: sqlite3.Connection, group: _ObservedGroup, *, run_id: str, scan_time: str,
) -> None:
    root = group.root
    group_key = group.key
    document_id = group.document_id
    primary = group.primary
    source_status = group.source_status
    entity_id, entity_label, entity_kind, confidence, method = group.entity
    for item in group.files:
        if item.source_id:
            connection.execute(
                "INSERT OR IGNORE INTO sources(source_id,content_sha256,byte_size,mime_type,first_seen_at) VALUES(?,?,?,?,?)",
                (item.source_id, item.content_sha256, item.physical.size, item.mime_type, scan_time),
            )
    existing_document = connection.execute(
        "SELECT metadata_priority, source_status, metadata_json, title, source_type,"
        " document_kind, published_date, primary_source_id"
        " FROM documents WHERE document_id=?", (document_id,)
    ).fetchone()
    _merge_document_row(
        connection,
        document_id=document_id,
        existing_document=existing_document,
        primary=primary,
        title=group.title,
        source_type=group.source_type,
        document_kind=group.document_kind,
        published=group.published,
        source_status=source_status,
        priority=root.priority,
        document_metadata=group.document_metadata,
        scan_time=scan_time,
        verified_projection=source_fact_projection(
            current_fact_record(connection, document_id=document_id,
                                source_id=primary.source_id if primary else None),
            document_id=document_id,
        ),
    )
    connection.execute(
        "INSERT OR IGNORE INTO entities(entity_id,name,entity_kind) VALUES(?,?,?)",
        (entity_id, entity_label, entity_kind),
    )
    connection.execute(
        """INSERT INTO document_entities(document_id,entity_id,confidence,method) VALUES(?,?,?,?)
        ON CONFLICT(document_id,entity_id) DO UPDATE SET confidence=MAX(confidence,excluded.confidence),method=excluded.method""",
        (document_id, entity_id, confidence, method),
    )
    retired_group = (
        existing_document is not None
        and existing_document["source_status"] == "retired"
    )
    for item in group.files:
        candidate = item.candidate
        location_status = (
            "retired"
            if retired_group
            else ("active" if item.source_id else "quarantined")
        )
        connection.execute(
            """INSERT INTO locations(location_id,root_id,relative_path,absolute_path,source_id,document_id,
            role,location_status,observed_size,observed_mtime_ns,last_seen_run,manifest_json,metadata_json,error)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(root_id,relative_path) DO UPDATE SET
            absolute_path=excluded.absolute_path,source_id=excluded.source_id,document_id=excluded.document_id,
            role=excluded.role,
            location_status=CASE WHEN locations.location_status='retired'
                                 THEN locations.location_status
                                 ELSE excluded.location_status END,
            observed_size=excluded.observed_size,
            observed_mtime_ns=excluded.observed_mtime_ns,last_seen_run=excluded.last_seen_run,
            manifest_json=excluded.manifest_json,metadata_json=excluded.metadata_json,error=excluded.error""",
            (
                _location_id(root.root_id, candidate.relative_path),
                root.root_id,
                candidate.relative_path,
                str(item.physical.path),
                item.source_id,
                document_id,
                candidate.role,
                location_status,
                item.physical.size,
                item.physical.mtime_ns,
                run_id,
                item.manifest_json,
                canonical_json({"group_key": group_key, "source_status": source_status}),
                item.error,
            ),
        )
    for obsolete_document_id in group.obsolete_document_ids:
        if not obsolete_document_id.startswith(
            "urn:company-wiki:document-logical:sha256:"
        ):
            continue
        removable = connection.execute(
            """SELECT 1 FROM documents d
            WHERE d.document_id=?
            AND d.primary_source_id IS NULL
            AND d.source_status IN ('quarantined','incomplete')
            AND NOT EXISTS (
                SELECT 1 FROM locations l WHERE l.document_id=d.document_id
            )
            AND NOT EXISTS (
                SELECT 1 FROM artifacts a WHERE a.document_id=d.document_id
            )
            AND NOT EXISTS (
                SELECT 1 FROM llm_summary_failures f
                WHERE f.document_id=d.document_id
            )
            AND NOT EXISTS (
                SELECT 1 FROM evidence_spans e
                WHERE e.document_id=d.document_id
            )
            AND NOT EXISTS (
                SELECT 1 FROM document_fingerprint_state s
                WHERE s.document_id=d.document_id
            )
            AND NOT EXISTS (
                SELECT 1 FROM source_metadata_assertions a
                WHERE a.document_id=d.document_id
            )
            AND NOT EXISTS (
                SELECT 1 FROM document_retire_audit a
                WHERE a.document_id=d.document_id
            )
            AND NOT EXISTS (
                SELECT 1 FROM document_restore_audit a
                WHERE a.document_id=d.document_id
            )""",
            (obsolete_document_id,),
        ).fetchone()
        if removable is None:
            continue
        connection.execute(
            "DELETE FROM document_entities WHERE document_id=?",
            (obsolete_document_id,),
        )
        connection.execute(
            "DELETE FROM documents WHERE document_id=?",
            (obsolete_document_id,),
        )


def _publish_root(
    connection: sqlite3.Connection,
    *,
    root: RootSpec,
    path: str,
    full_scan: bool,
    run_id: str,
    scan_time: str,
) -> None:
    connection.execute(
        """INSERT INTO roots(root_id,path,kind,priority,last_scan_run,last_scanned_at)
        VALUES(?,?,?,?,?,?) ON CONFLICT(root_id) DO UPDATE SET
        path=excluded.path,kind=excluded.kind,priority=excluded.priority,
        last_scan_run=excluded.last_scan_run,last_scanned_at=excluded.last_scanned_at
        WHERE ?""",
        (root.root_id, path, root.kind, root.priority,
         run_id if full_scan else None, scan_time if full_scan else None, full_scan),
    )


def _mark_missing(
    connection: sqlite3.Connection, *, root_id: str, locations: dict[str, tuple[str, str]],
) -> None:
    """Reconcile only unseen locations whose registered observation is unchanged."""
    connection.executemany(
        """UPDATE locations SET location_status='missing'
        WHERE root_id=? AND relative_path=? AND last_seen_run=? AND location_status=?""",
        ((root_id, path, run, status) for path, (run, status) in locations.items()),
    )


def _scan_catalog_impl(
    config: CatalogConfig,
    store: CatalogStore | None,
    *,
    dry_run: bool = False,
    root_ids: set[str] | None = None,
    relative_paths: set[str] | None = None,
    progress: Callable[..., None] | None = None,
    v2_scan_shadow: bool = False,
    run_id: str | None = None,
    scan_time: str | None = None,
    selected_roots: tuple[RootSpec, ...] | None = None,
    budget=None,
    on_registered: Callable[[CatalogStore], None] | None = None,
) -> ScanReport:
    run_id = run_id or "scan-" + uuid.uuid4().hex
    scan_time = scan_time or _utc_now()
    names = _company_names(config)
    files_seen = files_hashed = files_reused = files_excluded = errors = 0
    policy_excluded = 0
    new_errors = known_quarantined = 0
    error_details: list[dict[str, Any]] = []
    if selected_roots is None:
        selected_roots = _select_roots(config, root_ids)
    publication = _ScanPublication(store, budget=budget) if store is not None and not dry_run else None

    master_identity = _load_security_master_identity(config.catalog_dir)
    portfolio_urls = {} if relative_paths is not None else _load_dayu_portfolio_urls(config)
    strategies: list[tuple[str, str]] = []
    for root in selected_roots:
        if budget is not None:
            budget.check()
        if not root.path.is_dir():
            errors += 1
            new_errors += 1
            if len(error_details) < 5:
                error_details.append(
                    {
                        "root_id": root.root_id,
                        "relative_path": "",
                        "error": "root directory is unavailable",
                        "unchanged": False,
                    }
                )
            continue
        full_root_scan = relative_paths is None
        existing_locations = (
            store.existing_group_locations(root.root_id, None)
            if full_root_scan and publication is not None and store is not None else {}
        )
        # Observe the registered versions before discovery. Another operation
        # can publish a new or re-observed location while files are enumerated.
        missing_locations = {
            path: (row["last_seen_run"], row["location_status"])
            for path, row in existing_locations.items()
            if row["location_status"] != "missing"
        }
        # F-BAR-10 fix (owner instruction 2026-09-18): a root that DECLARES an adapter is
        # scanned THROUGH it, snapshot or not.  The declaration is the instruction - "a future
        # root joins by CONFIG ONLY: kind directory + registered sidecar adapter" - and the
        # legacy directory walk is simply the wrong reader for such a root: measured, it
        # indexed `.source.json` sidecars as documents of their own.  The activation snapshot
        # keeps controlling the roots that declare NO adapter (company_raw / dayu_portfolio /
        # the plain directory roots), so the v1/v2 cutover for those is unchanged.
        use_adapter = (v2_scan_shadow or root.adapter_id is not None
                       or any(route.adapter_id is not None for route in root.routes))
        strategies.append((root.root_id, "adapter" if use_adapter else "legacy"))
        try:
            candidates, excluded, policy_count = scan_root_strategy(
                root,
                names,
                progress=progress,
                master_identity=master_identity,
                portfolio_urls=portfolio_urls,
                v2_scan_shadow=use_adapter,
                **({"metadata_reader": budget.metadata_reader(root.path), "file_walker": budget.walk_files} if budget is not None else {}),
                **({"relative_paths": relative_paths} if relative_paths is not None else {}),
            )
        except ScannerFacadeError as exc:
            # B.VR-ba1 F-BA1-04 (P2): now that an adapter-declared root ALWAYS dispatches
            # (F-BAR-10), a root whose adapter is registered but unimplemented would abort the
            # WHOLE scan and starve every healthy root behind it.  Fail-closed stays per ROOT:
            # this root contributes nothing, the reason is recorded, and the batch continues.
            # No silent v1 fallback - the root declared an adapter and does not get a different
            # reader behind its back (FC-303 EX-08).
            errors += 1
            new_errors += 1
            if len(error_details) < 5:
                error_details.append(
                    {
                        "root_id": root.root_id,
                        "relative_path": "",
                        "error": f"scan_root_strategy: {exc}",
                        "unchanged": False,
                    }
                )
            continue
        if relative_paths is not None:
            candidates = SourceRegistrationScope(root.root_id, frozenset(relative_paths)).select_groups(candidates)
        files_seen += len(candidates)
        files_excluded += excluded
        policy_excluded += policy_count
        if publication is None:
            continue
        assert store is not None
        publication.add(partial(
            _publish_root,
            root=root,
            path=str(root.path.resolve()),
            full_scan=full_root_scan,
            run_id=run_id,
            scan_time=scan_time,
        ))
        groups: dict[str, list[_Candidate]] = defaultdict(list)
        for candidate in candidates:
            groups[candidate.group_key].append(candidate)
            # Presence comes from enumeration. A failed open is reported
            # separately and cannot establish that an original disappeared.
            missing_locations.pop(candidate.relative_path, None)
        if not full_root_scan:
            existing_locations = store.existing_group_locations(
                root.root_id, {item.relative_path for item in candidates},
            )
        group_items = sorted(
            groups.items(),
            key=lambda item: (
                min(
                    (
                        candidate.admission.priority
                        for candidate in item[1]
                        if candidate.admission is not None
                    ),
                    default=1000,
                ),
                item[0],
            ),
        )
        for group_index, (group_key, group) in enumerate(group_items, start=1):
            if budget is not None:
                budget.check()
            primary_candidate = next((item for item in group if item.role == "original_primary"), None)
            classification_path = primary_candidate.path if primary_candidate else group[0].path
            if progress is not None:
                progress(
                    current_path=str(classification_path.resolve(strict=False)),
                    current=group_index,
                    total=len(group_items),
                    detail=f"scanning root {root.root_id}",
                )
            metadata_source = primary_candidate or group[0]
            metadata = metadata_source.group_metadata_payload()
            admission = (
                primary_candidate.admission
                if primary_candidate is not None
                else group[0].admission
            )
            if admission is not None and admission.admitted:
                if admission.document_kind is None or admission.source_type is None:
                    raise RuntimeError("admitted source is missing classification")
                document_kind, source_type = (
                    admission.document_kind,
                    admission.source_type,
                )
            else:
                document_kind, source_type = _classification(
                    classification_path, root_kind=root.kind, metadata=metadata
                )
            entity_name = (primary_candidate or group[0]).entity_name
            entity_id, entity_label, entity_kind, confidence, method = _entity(entity_name, root.root_id)
            observed: list[_ObservedFile] = []
            for candidate in group:
                try:
                    item = _observe_file(
                        candidate,
                        existing=existing_locations.get(candidate.relative_path),
                        scan_time=scan_time,
                        document_kind=document_kind,
                        source_type=source_type,
                        entity_id=entity_id,
                        budget=budget,
                    )
                except OSError as exc:
                    errors += 1
                    new_errors += 1
                    if len(error_details) < 5:
                        error_details.append(
                            {
                                "root_id": root.root_id,
                                "relative_path": candidate.relative_path,
                                "error": f"{type(exc).__name__}: {exc}",
                                "unchanged": False,
                            }
                        )
                    continue
                observed.append(item)
                if item.reused:
                    files_reused += 1
                elif item.source_id:
                    files_hashed += 1
                if item.error:
                    errors += 1
                    if item.known_error:
                        known_quarantined += 1
                    else:
                        new_errors += 1
                    if len(error_details) < 5:
                        error_details.append(
                            {
                                "root_id": root.root_id,
                                "relative_path": candidate.relative_path,
                                "error": item.error,
                                "unchanged": item.known_error,
                            }
                        )
            primary = next((item for item in observed if item.candidate.role == "original_primary" and item.source_id), None)
            document_id = (
                _document_id_for_source(primary.source_id)
                if primary and primary.source_id
                else _logical_document_id(root.root_id, group_key)
            )
            obsolete_document_ids = {
                str(existing["document_id"])
                for candidate in group
                if (existing := existing_locations.get(candidate.relative_path))
                and existing["document_id"]
                and existing["document_id"] != document_id
            }
            title = str(metadata.get("source_title") or "").strip() or classification_path.stem
            published = (
                str(metadata.get("filing_date") or metadata.get("published_date") or "")
                .strip()
                or _published_date(classification_path.name)
                or None
            )
            source_status = (primary_candidate or group[0]).source_status
            if primary is None:
                source_status = (
                    "quarantined" if any(item.error for item in observed) else "incomplete"
                )
            document_metadata = {
                "root_id": root.root_id,
                "group_key": group_key,
                "scanner_version": SCANNER_VERSION,
                "dayu_meta": metadata if root.kind == "dayu_portfolio" else None,
                "acquisition": (
                    metadata
                    if root.kind in ("company_raw", "directory") and metadata
                    else None
                ),
                "admission": (
                    {
                        "reason": admission.reason,
                        "evidence": list(admission.evidence),
                        "processing_priority": admission.priority,
                    }
                    if admission is not None
                    else None
                ),
            }
            observed_group = _ObservedGroup(
                root, group_key, document_id, primary, tuple(observed),
                tuple(sorted(obsolete_document_ids)), title, source_type.value,
                document_kind, published, source_status, document_metadata,
                (entity_id, entity_label, entity_kind, confidence, method),
            )
            publication.add(
                partial(_publish_group, group=observed_group, run_id=run_id, scan_time=scan_time),
                observed_group.files,
            )
        if missing_locations:
            publication.add(partial(_mark_missing, root_id=root.root_id, locations=missing_locations))

    if dry_run:
        return ScanReport(
            run_id=run_id,
            files_seen=files_seen,
            files_excluded=files_excluded,
            policy_excluded=policy_excluded,
            dry_run=True,
            errors=errors,
            new_errors=new_errors,
            known_quarantined=known_quarantined,
            error_details=tuple(error_details),
            strategy=tuple(strategies),
        )
    assert publication is not None
    with publication.publish() as publisher:
        active_row = publisher.fetchone("SELECT COUNT(*) AS count FROM locations WHERE location_status='active'")
        missing_row = publisher.fetchone("SELECT COUNT(*) AS count FROM locations WHERE location_status='missing'")
        active = int(active_row["count"]) if active_row is not None else 0
        missing = int(missing_row["count"]) if missing_row is not None else 0
        report = ScanReport(
            run_id=run_id,
            files_seen=files_seen,
            files_hashed=files_hashed,
            files_reused=files_reused,
            files_excluded=files_excluded,
            policy_excluded=policy_excluded,
            locations_active=int(active),
            locations_missing=int(missing),
            errors=errors,
            new_errors=new_errors,
            known_quarantined=known_quarantined,
            error_details=tuple(error_details),
            strategy=tuple(strategies),
        )
        with publisher.transaction() as connection:
            connection.execute(
                """INSERT INTO scan_runs(run_id,started_at,completed_at,status,report_json)
                VALUES(?,?,?,?,?) ON CONFLICT(run_id) DO UPDATE SET
                completed_at=excluded.completed_at,status=excluded.status,report_json=excluded.report_json""",
                (run_id, scan_time, _utc_now(), "completed_with_errors" if errors else "completed",
                 canonical_json(report.to_dict())),
            )
        if on_registered is not None:
            on_registered(publisher)
    return report


# Historical replay imports remain source-compatible; current scanning does
# not invoke rollout decoding or the old dry-shadow acceptance ceremony.
from .compat_scan_rollout import (  # noqa: E402
    CutoverGateError as CutoverGateError,
    cutover_decision as cutover_decision,
    gate_production_dry_shadow as gate_production_dry_shadow,
    v2_scan_shadow_from_snapshot as v2_scan_shadow_from_snapshot,
)


def root_fingerprint(candidates: list[Any]) -> dict[str, Any]:
    """FC-305: stable root identity across the cutover — the set of
    (relative_path, size, content hash) for the candidate files.  v1 and
    v2 must produce the same fingerprint on the same root."""
    files: list[tuple[str, int, str]] = []
    for candidate in candidates:
        path = getattr(candidate, "path", None)
        if not isinstance(path, Path) or not path.is_file():
            continue
        data = path.read_bytes()
        files.append((
            getattr(candidate, "relative_path", ""),
            len(data),
            hashlib.sha256(data).hexdigest(),
        ))
    return {"files": sorted(files)}


def declared_group_publication_date(root: RootSpec, relative_path: str) -> tuple[str, str] | None:
    """The publication date a group's on-disk sidecar DECLARES, or None.

    FF-1 catalog repair precheck (read-only): this is the scanner's own
    layout knowledge — which declaring container a group carries per root
    kind — exposed without a write path.  A dayu portfolio group declares
    through its directory ``meta.json``; company_raw and directory groups
    declare through the sibling ``.source.json`` acquisition sidecar.  Only
    a canonical ISO date counts as a declaration (``_DECLARING_KEYS``
    semantics: ``filing_date`` first, then ``published_date``); anything
    else is treated as absent rather than guessed.

    Returns ``(sidecar_kind, filing_date)`` where ``sidecar_kind`` names the
    declaring container (``group_meta_json`` / ``acquisition_sidecar``).
    """
    if root.kind == "dayu_portfolio":
        group = filing_group_key(relative_path)
        meta_path = root.path.joinpath(*Path(group).parts) / "meta.json"
        try:
            payload = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            return None
        sidecar_kind = "group_meta_json"
    elif root.kind in {"company_raw", "directory"}:
        sidecar = root.path.joinpath(*Path(relative_path).parts).with_name(
            Path(relative_path).name + ACQUISITION_SIDECAR_SUFFIX
        )
        if not sidecar.is_file():
            return None
        payload = read_acquisition_sidecar(sidecar)
        sidecar_kind = "acquisition_sidecar"
    else:
        return None
    if not isinstance(payload, dict):
        return None
    for key in ("filing_date", "published_date"):
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        candidate_date = value.strip()
        try:
            parsed = date.fromisoformat(candidate_date)
        except ValueError:
            continue
        if parsed.isoformat() != candidate_date:
            continue
        return sidecar_kind, candidate_date
    return None


R4_PROVENANCE_KEY = "r4_provenance"
R4_PROVENANCE_SCHEMA_VERSION = "1.0"


def _short_value_hash(value: Any) -> str:
    """12-hex digest of a value's canonical JSON — provenance records the fact
    that a value was written, never the value's text (B-DR5-05)."""
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


# Which metadata key DECLARES a column (design §B05: "take the value that
# declares the column and whose source is traceable").  A value the scanner had
# to derive from a file name is not a declaration, so a derived value never wins
# against a declared one — and a disagreement between two declared values is the
# "real conflict" the design wants preserved instead of resolved by priority.
_DECLARING_KEYS: dict[str, tuple[str, ...]] = {
    "title": ("source_title",),
    "document_kind": ("document_kind",),
    "source_type": ("source_type",),
    "published_date": ("filing_date", "published_date"),
}


def _declared_columns(
    container: Any, values: dict[str, Any] | None = None
) -> dict[str, bool]:
    """Which of the merged columns this capture DECLARES (rather than derives).

    A key alone is not a declaration (B-VR05-04): the capture declares a column
    only when the value the scanner actually USED for that column is the value
    that key carries.  A sidecar saying ``document_kind: "10-K"`` - which the
    classifier ignores - therefore counts as derived, not as a declaration.

    The comparison is per column (B-VR01-03): the classifier itself casefolds
    the sidecar's ``document_kind`` before mapping it to its canonical name
    (``:125``), so ``"Annual_Report"`` IS that declaration and must not be
    downgraded to derived - doing so would drop "declared beats derived" and
    manufacture a conflict.  Free-text and date columns are compared exactly:
    the scanner stores those declaring values verbatim, and a case-insensitive
    match there would let a file-name-derived value pass as declared.
    """
    payload = container if isinstance(container, dict) else {}
    used_values = values or {}
    declared: dict[str, bool] = {}
    for column, keys in _DECLARING_KEYS.items():
        used = used_values.get(column)
        hit = False
        for key in keys:
            raw = payload.get(key)
            if raw in (None, "") or used in (None, ""):
                continue
            if _declaration_matches(column, raw, used):
                hit = True
                break
        declared[column] = hit
    return declared


# Columns whose producer normalises the declaring key before using it.  Only
# `document_kind` is listed: `_classification` lower-cases exactly that key.
_DECLARATION_CASEFOLDED = frozenset({"document_kind"})


def _declaration_matches(column: str, raw: Any, used: Any) -> bool:
    left, right = str(raw).strip(), str(used).strip()
    if column in _DECLARATION_CASEFOLDED:
        return left.casefold() == right.casefold()
    return left == right


def _merge_metadata_json(
    stored: dict[str, Any],
    incoming: dict[str, Any],
    *,
    prefer_new: bool,
    provenance_fields: dict[str, Any],
    aligned_columns: dict[str, Any] | None = None,
) -> str:
    """Read-modify-write the ``documents.metadata_json`` column (B05).

    Never replaces the column wholesale: keys written by other modules (for
    example the ``prompt_injection_review`` receipt that ``resolver`` exposes as
    ``prompt_injection_status``) survive every merge, and the reserved
    ``r4_provenance`` block records, per field, the hash of the stored value,
    the sources that agreed on it and — where they disagreed — every candidate.

    The business values follow the pre-B05 ``prefer_new`` rule; ``priority`` is
    no longer consulted here (it only ranks candidates, see ``_merge_columns``).
    """
    merged = dict(stored)
    if prefer_new:
        merged.update(incoming)
    # Keep each container's DECLARING keys consistent with the merged columns
    # (B-VR05-01): otherwise a later scan reads a container value the merge
    # already refused to adopt, the next capture is judged against the wrong
    # "stored declaration", and the outcome depends on scan order.  Only keys
    # the container already has are aligned - B05 never invents a declaration.
    if aligned_columns:
        for container in ("acquisition", "dayu_meta"):
            payload = merged.get(container)
            if not isinstance(payload, dict):
                continue
            payload = merged[container] = dict(payload)
            for column, keys in _DECLARING_KEYS.items():
                value = aligned_columns.get(column)
                if value in (None, ""):
                    continue
                for key in keys:
                    if key in payload:
                        # A derived catalog type is not a sidecar declaration.
                        # Preserve ignored original labels (e.g. ir_policy or
                        # 10-K); writing a broad type into them manufactures a
                        # capture disagreement on the next identical scan.
                        if column == "document_kind" and str(payload[key]).strip().casefold() not in _SIDECAR_KIND_MAP:
                            continue
                        payload[key] = value
    previous = stored.get(R4_PROVENANCE_KEY)
    fields: dict[str, Any] = {}
    if isinstance(previous, dict) and isinstance(previous.get("fields"), dict):
        fields.update(previous["fields"])
    # Field-wise merge (B-VR05-01): progress already recorded must survive a
    # later capture.  A capture that AGREES adds its source to the agreeing
    # list; a capture that disagrees adds a candidate — neither erases a
    # recorded conflict, so the outcome no longer depends on scan order.
    for name, record in provenance_fields.items():
        current = fields.get(name)
        old: dict[str, Any] = current if isinstance(current, dict) else {}
        sources = [dict(item) for item in (old.get("sources") or [])]
        for source in record.get("sources") or []:
            if source not in sources:
                sources.append(dict(source))
        conflicts = [dict(item) for item in (old.get("conflicts") or [])]
        for candidate in record.get("conflicts") or []:
            if candidate not in conflicts:
                conflicts.append(dict(candidate))
        fields[name] = {
            "value": record.get("value"),
            "sources": sources,
            "conflicts": conflicts,
        }
    merged[R4_PROVENANCE_KEY] = {
        "schema_version": R4_PROVENANCE_SCHEMA_VERSION,
        "fields": fields,
    }
    return canonical_json(merged)


def _provenance_record(
    *,
    value_hash: str,
    sources: list[dict[str, Any]],
    conflicts: list[dict[str, Any]],
) -> dict[str, Any]:
    """One field's provenance entry (design §B05): the hash of the value that is
    actually stored, the candidate sources that agreed on it, and — when they
    did not agree — every candidate with its own hash.  Values themselves are
    never stored here."""
    return {"value": value_hash, "sources": sources, "conflicts": conflicts}


def _previous_provenance_fields(stored: dict[str, Any]) -> dict[str, Any]:
    """The reserved block's ``fields`` from a stored column (empty when the row
    predates B05, which is the only case that falls back to reading the
    container).

    B10-3: the parse is the single chain's (store.metadata_object); a malformed
    column has no previous provenance to report (B-VR05M-04/-02 history)."""
    reserved = stored.get(R4_PROVENANCE_KEY)
    if isinstance(reserved, dict) and isinstance(reserved.get("fields"), dict):
        return reserved["fields"]
    return {}


def _source_record(
    *,
    source_id: str | None,
    observed_at: str | None,
    role: str,
    declared: bool,
) -> dict[str, Any]:
    """One candidate source of a field's value.  ``declared`` records that the
    capture explicitly declared the column (rather than the scanner deriving it
    from a file name) so a later scan can judge the STORED value from what was
    recorded about it instead of from whatever container happens to be stored
    now (B-VR05-02)."""
    return {
        "source_id": source_id,
        "observed_at": observed_at,
        "role": role,
        "declared": bool(declared),
    }


def _recorded_source(
    previous_fields: dict[str, Any] | None, column: str
) -> dict[str, Any]:
    """The source recorded for the stored value, if any (else unknown = null)."""
    record = (previous_fields or {}).get(column)
    if isinstance(record, dict):
        for source in record.get("sources") or []:
            if isinstance(source, dict) and source.get("source_id"):
                return _source_record(
                    source_id=source.get("source_id"),
                    observed_at=source.get("observed_at"),
                    role="stored",
                    declared=bool(source.get("declared")),
                )
    return _source_record(
        source_id=None, observed_at=None, role="stored", declared=False
    )


def _merge_columns(
    stored: dict[str, Any],
    *,
    incoming: dict[str, Any],
    source_id: str | None,
    observed_at: str,
    fields: dict[str, Any],
    incoming_declared: dict[str, bool] | None = None,
    stored_declared: dict[str, bool] | None = None,
    previous_fields: dict[str, Any] | None = None,
    always_incoming: tuple[str, ...] = ("source_status", "primary_source_id"),
    fill_requires_declared: tuple[str, ...] = ("published_date",),
) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """Per-column merge rules (design §B05), replacing the old "winner takes the
    whole row" UPDATE.

    Rules, per the reviewed table:

    * a column that is empty in the stored row and declared by this capture is
      FILLED (this is the capture_ready recovery path that must survive);
    * a column the stored row already has is KEPT, even when this capture
      disagrees — ``priority`` no longer decides truth, it only ranks;
    * a real disagreement (both sides non-empty and different) is recorded as a
      field-level CONFLICT holding every candidate, never silently resolved;
    * ``source_status`` follows the latest real observation (this capture);
    * ``primary_source_id`` only fills a gap (the scan already elected the
      group's first copy by the B02 ordering).

    Returns ``(merged_columns, provenance_fields, conflicted_fields)``.
    """
    merged: dict[str, Any] = {}
    conflicted: list[str] = []
    # "other" inferred by the old scanner is an absence of classification,
    # not a conflicting filing declaration. Refine the pair for the same raw
    # identity; declared kinds, dates and disagreements still use normal rules.
    refine_financing = (
        source_id is not None and stored.get("primary_source_id") == source_id
        and stored.get("document_kind") == "other" and stored.get("source_type") == "other"
        and not (stored_declared or {}).get("document_kind")
        and not (stored_declared or {}).get("source_type")
        and incoming.get("document_kind") in {"equity_offering_prospectus", "convertible_bond_prospectus"}
        and incoming.get("source_type") == SourceType.PROSPECTUS.value
    )
    for column, new_value in incoming.items():
        stored_value = stored.get(column)
        has_stored = stored_value not in (None, "") and not (
            refine_financing and column in {"document_kind", "source_type"}
        )
        has_new = new_value not in (None, "")
        new_declares = bool((incoming_declared or {}).get(column))
        stored_declares = bool((stored_declared or {}).get(column))
        stored_source = _recorded_source(previous_fields, column)
        provided_sources = [stored_source]
        if column in always_incoming:
            # `source_status` follows the latest real observation and
            # `primary_source_id` is re-elected by every scan (the group's first
            # copy by the B02 ordering) — the design allows ordering here only.
            winner = new_value if has_new else stored_value
            fields[column] = _provenance_record(
                value_hash=_short_value_hash(winner),
                sources=[_source_record(
                    source_id=source_id if has_new else stored_source["source_id"],
                    observed_at=observed_at if has_new else stored_source["observed_at"],
                    role="incoming" if has_new else "stored",
                    declared=new_declares if has_new else stored_source["declared"],
                )],
                conflicts=[],
            )
            merged[column] = winner
            continue
        if not has_stored and has_new and column in fill_requires_declared and not new_declares:
            # The design lets only a DECLARING source write these columns, even
            # when filling a gap: a file-name-derived guess never becomes the
            # stored value (B-VR05-07).
            fields[column] = _provenance_record(
                value_hash=_short_value_hash(stored_value),
                sources=[stored_source],
                conflicts=[],
            )
            merged[column] = stored_value
            continue
        if has_stored and has_new and stored_value != new_value:
            if new_declares and not stored_declares:
                # A declared value replaces one the scanner had only derived
                # (for example a file-name-derived document_kind).  Not a
                # conflict: the derived value never was a declaration.
                fields[column] = _provenance_record(
                    value_hash=_short_value_hash(new_value),
                    sources=[_source_record(
                        source_id=source_id, observed_at=observed_at,
                        role="incoming", declared=True,
                    )],
                    conflicts=[],
                )
                merged[column] = new_value
                continue
            if stored_declares and not new_declares:
                # The mirror rule: a declared value is never overwritten by a
                # derived one.
                fields[column] = _provenance_record(
                    value_hash=_short_value_hash(stored_value),
                    sources=[stored_source],
                    conflicts=[],
                )
                merged[column] = stored_value
                continue
            conflicted.append(column)
            fields[column] = _provenance_record(
                value_hash=_short_value_hash(stored_value),
                sources=[stored_source],
                conflicts=[
                    {"source_id": stored_source["source_id"],
                     "observed_at": stored_source["observed_at"],
                     "value_hash": _short_value_hash(stored_value)},
                    {"source_id": source_id, "observed_at": observed_at,
                     "value_hash": _short_value_hash(new_value)},
                ],
            )
            merged[column] = stored_value
            continue
        winner = stored_value if has_stored else new_value
        if has_stored:
            agreeing = list(provided_sources)
            if has_new and new_value == stored_value:
                # An agreeing capture is evidence the value is not disputed:
                # record it alongside the source that wrote the value
                # (B-VR05-05).
                agreeing.append(_source_record(
                    source_id=source_id, observed_at=observed_at,
                    role="incoming", declared=new_declares,
                ))
            fields[column] = _provenance_record(
                value_hash=_short_value_hash(winner),
                sources=agreeing,
                conflicts=[],
            )
        else:
            fields[column] = _provenance_record(
                value_hash=_short_value_hash(winner),
                sources=[_source_record(
                    source_id=source_id, observed_at=observed_at,
                    role="incoming", declared=new_declares,
                )],
                conflicts=[],
            )
        merged[column] = winner
    return merged, fields, conflicted


def _stored_column_declarations(
    *,
    existing_inner: dict[str, Any],
    stored_columns: dict[str, Any],
    previous_fields: dict[str, Any],
) -> dict[str, bool]:
    """Recover declaration status from provenance before container fallback."""
    container_declared = _declared_columns(existing_inner, stored_columns)
    stored_declared: dict[str, bool] = {}
    for column in _DECLARING_KEYS:
        record = previous_fields.get(column)
        sources = (
            [source for source in (record.get("sources") or [])
             if isinstance(source, dict)]
            if isinstance(record, dict)
            else []
        )
        stored_declared[column] = (
            any(bool(source.get("declared")) for source in sources)
            if sources
            else container_declared.get(column, False)
        )
    return stored_declared


def _merge_document_row(
    connection: Any,
    *,
    document_id: str,
    existing_document: Any,
    primary: Any,
    title: str,
    source_type: str,
    document_kind: str,
    published: str | None,
    source_status: str,
    priority: int,
    document_metadata: dict[str, Any],
    scan_time: str,
    verified_projection: dict[str, Any] | None = None,
) -> None:
    """Write ONE document row: insert, retirement, winner merge or touch.

    Extracted from ``scan_catalog`` (step B05) so the metadata merge can grow
    and be tested on its own.  The decision table is unchanged from the inline
    version except for the merge itself: ``metadata_json`` is now produced by
    ``_merge_metadata_json`` (read-modify-write with the reserved provenance
    block) instead of being replaced wholesale on ``prefer_new``.
    """
    if existing_document is None:
        # A brand-new row records its provenance too (B-VR05-02): without it the
        # FIRST capture's declarations are never written down, so a later
        # capture that replaces the metadata container without declaring the
        # column would silently turn a declared value into an apparently
        # derived one — and the capture after that could overwrite it unseen.
        new_inner = document_metadata.get("dayu_meta") or document_metadata.get("acquisition") or {}
        source_id = primary.source_id if primary else None
        insert_columns = {
            "title": title,
            "source_type": source_type,
            "document_kind": document_kind,
            "published_date": published,
            "source_status": source_status,
            "primary_source_id": source_id,
        }
        provenance_fields: dict[str, Any] = {}
        declared_columns = _declared_columns(new_inner, insert_columns)
        for column, value in insert_columns.items():
            provenance_fields[column] = _provenance_record(
                value_hash=_short_value_hash(value),
                sources=[_source_record(
                    source_id=source_id,
                    observed_at=scan_time,
                    role="incoming",
                    declared=bool(declared_columns.get(column)),
                )],
                conflicts=[],
            )
        container_name = "dayu_meta" if document_metadata.get("dayu_meta") else "acquisition"
        if isinstance(new_inner, dict):
            for key, value in new_inner.items():
                provenance_fields[f"{container_name}.{key}"] = _provenance_record(
                    value_hash=_short_value_hash(value),
                    sources=[_source_record(
                        source_id=source_id, observed_at=scan_time,
                        role="incoming", declared=True,
                    )],
                    conflicts=[],
                )
        insert_metadata = _merge_metadata_json(
            {},
            document_metadata,
            prefer_new=True,
            provenance_fields=provenance_fields,
            aligned_columns=insert_columns,
        )
        connection.execute(
            """INSERT INTO documents(document_id,primary_source_id,title,source_type,document_kind,
            published_date,source_status,metadata_priority,metadata_json,first_seen_at,last_seen_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (
                document_id,
                source_id,
                title,
                source_type,
                document_kind,
                published,
                source_status,
                priority,
                insert_metadata,
                scan_time,
                scan_time,
            ),
        )
        return
    if existing_document["source_status"] == "retired":
        # Retirement is terminal: a rescan must never revive a
        # retired document even while its files remain on disk
        # (Phase 15.6 batch governance).  Its locations stay
        # retired as well, so a partially-active location can
        # never exist (see the location_status computation below).
        connection.execute(
            "UPDATE documents SET last_seen_at=? WHERE document_id=?",
            (scan_time, document_id),
        )
        return
    existing_meta = metadata_object(existing_document["metadata_json"])
    existing_inner = existing_meta.get("dayu_meta") or existing_meta.get("acquisition") or {}
    new_inner = document_metadata.get("dayu_meta") or document_metadata.get("acquisition") or {}
    fact_columns = verified_projection or {}
    if fact_columns:
        existing_document = {**dict(existing_document), **fact_columns}
        # An identical legacy observation is not a new disagreement with the
        # official correction. New contradictory declarations still reach B05.
        effective = {}
        for column, value in fact_columns.items():
            keys = _DECLARING_KEYS.get(column, ())
            new_raw = next((new_inner.get(key) for key in keys if new_inner.get(key) not in (None, "")), None)
            old_raw = next((existing_inner.get(key) for key in keys if existing_inner.get(key) not in (None, "")), None)
            if new_raw is None or new_raw == old_raw or _declaration_matches(column, new_raw, value):
                effective[column] = value
        document_kind = effective.get("document_kind", document_kind)
        source_type = effective.get("source_type", source_type)
        if "published_date" in effective:
            published = effective["published_date"]
    # Parse the shared column once. Both priority branches need its provenance.
    previous_fields = _previous_provenance_fields(existing_meta)
    capture_conflicts: dict[str, Any] = {}
    if isinstance(existing_inner, dict) and isinstance(new_inner, dict):
        # Same bytes do not prove that two complete sidecars describe the same
        # filing.  Preserve critical disagreements even when the incoming
        # root has lower metadata priority and cannot replace the winner.
        for key in (
            "canonical_entity_id", "market", "security_id", "document_kind",
            "fiscal_year", "fiscal_period", "period_end", "form_type",
            "provider", "provider_document_id", "source_url", "https_url",
            "source_title", "language",
        ):
            stored_value = existing_inner.get(key)
            incoming_value = new_inner.get(key)
            if stored_value in (None, "") or incoming_value in (None, ""):
                continue
            if _declaration_matches(key, stored_value, incoming_value):
                continue
            capture_conflicts[f"capture.{key}"] = _provenance_record(
                value_hash=_short_value_hash(stored_value),
                sources=[],
                conflicts=[
                    {"source_id": primary.source_id if primary else None,
                     "observed_at": scan_time,
                     "value_hash": _short_value_hash(stored_value)},
                    {"source_id": primary.source_id if primary else None,
                     "observed_at": scan_time,
                     "value_hash": _short_value_hash(incoming_value)},
                ],
            )
    if priority <= existing_document["metadata_priority"]:
        # B10-3: the parse is the single chain's (store.metadata_object).  Malformed means
        # "no mergeable metadata", never a crash in the ingest path (B-VR05M-04 history:
        # only JSONDecodeError was caught here, so a valid-JSON non-object payload fell
        # through and `.get(...)` raised AttributeError during a re-scan).
        # Phase 16.5: when the same content-addressed document is
        # re-ingested from another path, prefer the metadata that
        # carries a source URL (an old bare sidecar must not
        # overwrite a complete one).
        # Phase 17 pilot: likewise prefer metadata that carries
        # market/security identity when the stored copy predates
        # the identity backfill (Alphabet 10-K capture_ready
        # deadlock).
        # ADR-008 Strategy B: and prefer metadata that carries a
        # provider document id when the stored copy lacks one —
        # otherwise the scanner's ticker identity backfill would
        # block the promotion's acquisition metadata (whose
        # provider identity the REUSED_EXACT assert requires).
        prefer_new = (
            (
                not (existing_inner.get("source_url") or existing_inner.get("https_url"))
                and (new_inner.get("source_url") or new_inner.get("https_url"))
            )
            or (
                not (existing_inner.get("market") and existing_inner.get("security_id"))
                and (new_inner.get("market") and new_inner.get("security_id"))
            )
            or (
                not existing_inner.get("provider_document_id")
                and bool(new_inner.get("provider_document_id"))
            )
        )
        source_id = primary.source_id if primary else None
        # Per-column merge (design §B05): priority only ranks candidates now, it
        # no longer decides which truth is written, and a real disagreement is
        # recorded instead of silently resolved.
        stored_columns = {
            "title": existing_document["title"],
            "source_type": existing_document["source_type"],
            "document_kind": existing_document["document_kind"],
            "published_date": existing_document["published_date"],
            "source_status": existing_document["source_status"],
            "primary_source_id": existing_document["primary_source_id"],
        }
        # A recorded declaration is authoritative; only a row written before
        # B05 falls back to reading the stored container (B-VR05-02).
        stored_declared = _stored_column_declarations(
            existing_inner=existing_inner,
            stored_columns=stored_columns,
            previous_fields=previous_fields,
        )
        stored_declared.update({key: True for key in fact_columns})
        incoming_columns = {
            "title": title,
            "source_type": source_type,
            "document_kind": document_kind,
            "published_date": published,
            "source_status": source_status,
            "primary_source_id": source_id,
        }
        merged_columns, provenance_fields, _conflicted = _merge_columns(
            stored_columns,
            incoming=incoming_columns,
            source_id=source_id,
            observed_at=scan_time,
            fields={},
            incoming_declared=_declared_columns(new_inner, incoming_columns),
            stored_declared=stored_declared,
            previous_fields=previous_fields,
        )
        provenance_fields.update(capture_conflicts)
        # The business container follows the pre-B05 `prefer_new` rule; every
        # key it holds is recorded with the same per-field provenance shape.
        winning_inner = (
            (document_metadata if prefer_new else existing_meta).get("dayu_meta")
            or (document_metadata if prefer_new else existing_meta).get("acquisition")
            or {}
        )
        if isinstance(winning_inner, dict):
            container_name = (
                "dayu_meta" if document_metadata.get("dayu_meta") else "acquisition"
            )
            for key, value in winning_inner.items():
                provenance_fields[f"{container_name}.{key}"] = _provenance_record(
                    value_hash=_short_value_hash(value),
                    sources=[_source_record(
                        source_id=source_id if prefer_new else None,
                        observed_at=scan_time if prefer_new else None,
                        role="incoming" if prefer_new else "stored",
                        declared=prefer_new,
                    )],
                    conflicts=[],
                )
        update_metadata = _merge_metadata_json(
            existing_meta,
            document_metadata,
            prefer_new=prefer_new,
            provenance_fields=provenance_fields,
            aligned_columns={key: value for key, value in merged_columns.items() if key not in fact_columns},
        )
        connection.execute(
            """UPDATE documents SET primary_source_id=?,title=?,source_type=?,
            document_kind=?,published_date=?,source_status=?,metadata_priority=?,
            metadata_json=?,last_seen_at=? WHERE document_id=?""",
            (
                merged_columns["primary_source_id"],
                merged_columns["title"],
                merged_columns["source_type"],
                merged_columns["document_kind"],
                merged_columns["published_date"],
                merged_columns["source_status"],
                priority,
                update_metadata,
                scan_time,
                document_id,
            ),
        )
        return
    # A lower-priority capture cannot replace the selected metadata container,
    # but it still participates in field conflict/agreement provenance. If we
    # skip this merge, the recorded conflicts differ when only root priority is
    # reversed (e.g. Dayu vs Dropbox publication dates). Preserve only facts
    # represented by the current stored columns; don't claim a lower-priority
    # fill was written when this branch intentionally leaves values unchanged.
    stored_columns = {
        "title": existing_document["title"],
        "source_type": existing_document["source_type"],
        "document_kind": existing_document["document_kind"],
        "published_date": existing_document["published_date"],
        "source_status": existing_document["source_status"],
        "primary_source_id": existing_document["primary_source_id"],
    }
    incoming_columns = {
        "title": title,
        "source_type": source_type,
        "document_kind": document_kind,
        "published_date": published,
        "source_status": source_status,
        "primary_source_id": primary.source_id if primary else None,
    }
    stored_declared = _stored_column_declarations(
        existing_inner=existing_inner,
        stored_columns=stored_columns,
        previous_fields=previous_fields,
    )
    stored_declared.update({key: True for key in fact_columns})
    _, column_provenance, _ = _merge_columns(
        stored_columns,
        incoming=incoming_columns,
        source_id=primary.source_id if primary else None,
        observed_at=scan_time,
        fields={},
        incoming_declared=_declared_columns(new_inner, incoming_columns),
        stored_declared=stored_declared,
        previous_fields=previous_fields,
    )
    lower_priority_provenance = {
        name: record
        for name, record in column_provenance.items()
        if record.get("conflicts")
        or any(
            isinstance(source, dict) and source.get("role") == "incoming"
            for source in record.get("sources") or []
        ) and record.get("value") == _short_value_hash(stored_columns.get(name))
    }
    lower_priority_provenance.update(capture_conflicts)
    if lower_priority_provenance:
        updated_metadata = _merge_metadata_json(
            existing_meta, {}, prefer_new=False,
            provenance_fields=lower_priority_provenance,
        )
        connection.execute(
            "UPDATE documents SET metadata_json=?,last_seen_at=? WHERE document_id=?",
            (updated_metadata, scan_time, document_id),
        )
    else:
        connection.execute(
            "UPDATE documents SET last_seen_at=? WHERE document_id=?",
            (scan_time, document_id),
        )


def scan_catalog(
    config: CatalogConfig,
    store: CatalogStore | None,
    *,
    dry_run: bool = False,
    root_ids: set[str] | None = None,
    relative_paths: set[str] | None = None,
    progress: Callable[..., None] | None = None,
    v2_scan_shadow: bool = False,
    zero_diff_rounds: int | None = None,
    budget=None,
    on_registered=None,
) -> ScanReport:
    if on_registered is not None and (not callable(on_registered) or dry_run
            or relative_paths is None or len(relative_paths) != 1):
        raise ValueError("writer facts require one explicit registration group")
    if relative_paths is not None:
        if not root_ids or len(root_ids) != 1:
            raise ValueError("registration requires exactly one root_id")
        SourceRegistrationScope(next(iter(root_ids)), frozenset(relative_paths))
    # zero_diff_rounds is retained solely for historical call compatibility.
    # A read-only preview is not an activation ceremony.
    del zero_diff_rounds
    if dry_run:
        return _scan_catalog_impl(
            config,
            store,
            dry_run=True,
            root_ids=root_ids,
            relative_paths=relative_paths,
            progress=progress,
            v2_scan_shadow=v2_scan_shadow,
            budget=budget,
        )
    if store is None:
        raise TypeError("store is required for a non-dry-run scan")
    selected_roots = _select_roots(config, root_ids)
    full_scan = relative_paths is None
    run_id = ("scan-" if full_scan else "register-") + uuid.uuid4().hex
    scan_time = _utc_now()
    # Only the exclusive full scan rolls forward an interrupted scan. Directed
    # registration records its own completion or failure without adopting it.
    if full_scan:
        _begin_scan_run(store, run_id, scan_time)
    try:
        return _scan_catalog_impl(
            config,
            store,
            root_ids=root_ids,
            relative_paths=relative_paths,
            progress=progress,
            v2_scan_shadow=v2_scan_shadow,
            run_id=run_id,
            scan_time=scan_time,
            selected_roots=selected_roots,
            budget=budget,
            on_registered=on_registered,
        )
    except Exception:
        _interrupt_scan_run(store, run_id, scan_time)
        raise


__all__ = ["scan_catalog"]


class ScannerFacadeError(RuntimeError):
    """WU-500: the scanner seam failed closed."""


def scan_root_strategy(
    root: RootSpec,
    company_names: tuple[str, ...],
    *,
    progress: Callable[..., None] | None = None,
    master_identity: dict[str, tuple[str, str]] | None = None,
    portfolio_urls: dict[str, str] | None = None,
    v2_scan_shadow: bool = False,
    relative_paths: set[str] | None = None,
    metadata_reader=None, file_walker=None,
) -> tuple[list[_Candidate], int, int]:
    """WU-500 + FC-302: scanner facade seam.  Default = v1 with identical
    behavior; v2 shadow dispatches through the registered adapter
    (adapter_dispatch) and fails closed on unresolvable routes or any
    adapter runtime failure (FC-303 EX-08: never fall back to v1)."""
    if v2_scan_shadow:
        from .adapter_dispatch import AdapterDispatchError, scan_root_via_adapter

        options = {}
        if metadata_reader is not None:
            options["metadata_reader"] = metadata_reader
        if file_walker is not None:
            options["file_walker"] = file_walker
        try:
            candidates = scan_root_via_adapter(root, company_names, progress=progress, **options,
                **({"relative_paths": relative_paths} if relative_paths is not None else {}))
        except AdapterDispatchError as exc:
            raise ScannerFacadeError(f"v2 scanner unavailable (fail closed): {exc}") from exc
        except Exception as exc:  # adapter runtime failure -> fail closed, no v1 fallback
            if isinstance(exc, SourceReadError):
                raise
            raise ScannerFacadeError(
                f"v2 scanner failed (fail closed, no legacy fallback): "
                f"{type(exc).__name__}: {exc}"
            ) from exc
        return candidates, 0, 0
    return _scan_root_v1(
        root,
        company_names,
        progress=progress,
        master_identity=master_identity,
        portfolio_urls=portfolio_urls,
        **({"metadata_reader": metadata_reader} if metadata_reader is not None else {}),
        **({"file_walker": file_walker} if file_walker is not None else {}),
        **({"relative_paths": relative_paths} if relative_paths is not None else {}),
    )
