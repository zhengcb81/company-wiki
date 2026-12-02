"""FC-602: dayu portfolio adapter — group semantics + v1 enrichment.

Enumerates ``portfolio/{ticker}/filings/...`` groups: the group
``meta.json`` is merged with the v1 enrichment (provider/language
mapping, security_id/market backfill, EDGAR URL construction), the
preferred primary is selected by the same rules as scanner v1, and
metadata-only groups (byte-less placeholders — the real capture-
incomplete cause) never become candidates.  The enrichment lives here,
single source of truth; scanner v1 imports it (behavior unchanged).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path

from company_wiki.source_contract.source_version import SourceReadError

from ..acquisition_sidecar import ACQUISITION_SIDECAR_SUFFIX
from ..optional_sec_cache import read_optional_sec_cache
from ..filesystem_discovery import walk_document_files
from .interface import NormalizedCandidate
from ..source_group_scope import SourceRegistrationScope, filing_group_key
from ..models import DOCUMENT_EXTENSIONS
from ..source_location import relative_segments


_logger = logging.getLogger(__name__)


def read_dayu_metadata(path: Path, metadata_reader=None) -> dict:
    """Read a derived group/entity hint without exposing its path or bytes."""
    def observe():
        value = metadata_reader(path) if metadata_reader else json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise SourceReadError("blocked", "local_metadata_unreadable")
        return value

    return read_optional_sec_cache(
        observe, on_invalid=lambda reason: _logger.warning("Dayu optional metadata ignored: %s", reason),
    ) or {}


def is_dayu_document(path: Path) -> bool:
    return (path.suffix.lower() in DOCUMENT_EXTENSIONS
            and path.name != "meta.json"
            and not path.name.endswith(("manifest.json", "_docling.json", ACQUISITION_SIDECAR_SUFFIX)))


def sole_dayu_primary(paths) -> Path | None:
    """Recognize one raw document, allowing SEC HTML and its XML/XSD companions."""
    candidates = [path for path in paths if is_dayu_document(path)]
    if len(candidates) == 1:
        return candidates[0]
    originals = [path for path in candidates if path.suffix.lower() not in {".xml", ".xsd"}]
    if len(originals) == 1 and originals[0].suffix.lower() in {".htm", ".html"}:
        return originals[0]
    return None


def enrich_dayu_metadata(path: Path, metadata: dict, *, metadata_reader=None) -> dict:
    """Merge the rich dayu filing ``meta.json`` (sibling of the primary
    document) into the document metadata (v1 ADR-008 Strategy B)."""
    meta_path = path.parent / "meta.json"
    return _merge_dayu_hints(path, metadata, read_dayu_metadata(meta_path, metadata_reader), metadata_reader)


def _merge_dayu_hints(path, metadata, payload, metadata_reader):
    if not payload:
        return metadata
    enriched: dict[str, object] = {}
    for key in (
        "document_id",
        "form_type",
        "fiscal_year",
        "fiscal_period",
        "source_url",
        "source_title",
        "source_language",
        "filing_date",
        "source_id",
        "provider_company_id",
        "amended",
    ):
        if key in payload and payload[key] not in (None, ""):
            enriched[key] = payload[key]
    if "source_provider" in payload and payload["source_provider"] not in (None, ""):
        enriched["provider"] = payload["source_provider"]
    if "source_language" in enriched:
        enriched["language"] = enriched["source_language"]
    if not enriched.get("security_id"):
        filing_ticker = str(payload.get("ticker") or "").strip()
        if filing_ticker:
            enriched["security_id"] = filing_ticker
    if not enriched.get("market"):
        entity_meta_path = path.parents[2] / "meta.json"
        entity_meta = read_dayu_metadata(entity_meta_path, metadata_reader)
        if isinstance(entity_meta, dict):
            market = str(entity_meta.get("market") or "").strip()
            if market:
                enriched["market"] = market
            if not enriched.get("security_id"):
                entity_ticker = str(entity_meta.get("ticker") or "").strip()
                if entity_ticker:
                    enriched["security_id"] = entity_ticker
    if not enriched:
        return metadata
    merged = dict(metadata)
    merged["dayu_meta"] = enriched
    merged.update(enriched)  # top level too, so the classifier sees form_type etc.
    return merged


def construct_edgar_url(metadata: dict) -> str | None:
    """Deterministically construct an SEC EDGAR URL from dayu SEC metadata
    (accession_number + company_id + primary_document)."""
    acc = str(metadata.get("accession_number") or "").strip()
    cik = str(metadata.get("company_id") or "").strip()
    primary = str(metadata.get("primary_document") or "").strip()
    if not (acc and cik and primary):
        return None
    cik10 = cik.zfill(10)
    return (
        f"https://www.sec.gov/Archives/edgar/data/{cik10}/"
        f"{acc.replace('-', '')}/{primary}"
    )


def _group_key(relative: str) -> str:
    """v1 group-key rule: ticker/filings/{filing-id} (+ .rejections)."""
    return filing_group_key(relative)


class DayuAdapter:
    """dayu layout: portfolio/{ticker}/filings/... + meta.json enrichment."""

    adapter_id = "dayu_filing_v1"
    version = "1.0.0"

    def discover_issuer_paths(
        self, root_path: Path, *, names: tuple[str, ...], security_ids: tuple[str, ...],
        is_local, metadata_reader, observe_group, observe_entry,
        is_registered_primary=None, record_unresolved_primary=None, primary_filter=None,
    ) -> set[str]:
        """Locate filing bytes; cache and catalog roles supply discovery hints."""
        selected = set()
        unresolved = False

        def local_original(path):
            relative = path.relative_to(root_path).as_posix()
            if (is_dayu_document(path) and (primary_filter is None or primary_filter(relative))
                    and is_local(path, directory=False)):
                return relative
            return None

        for ticker in sorted(set(security_ids)):
            if relative_segments(ticker) != (ticker,):
                continue
            base = root_path / ticker / "filings"
            if not is_local(base, directory=True):
                continue
            with os.scandir(base) as entries:
                for entry in entries:
                    observe_entry()
                    group = Path(entry.path)
                    if group.name == ".rejections" or not is_local(group, directory=True):
                        continue
                    observe_group()
                    cached = read_dayu_metadata(group / "meta.json", metadata_reader)
                    primary = cached.get("primary_document")
                    hint = None
                    if isinstance(primary, str) and relative_segments(primary) == (primary,):
                        hint = local_original(group / primary)
                        if hint is not None and (is_registered_primary is None or is_registered_primary(hint)):
                            selected.add(hint)
                            continue
                    # A previously registered primary outranks a cache hint.
                    # All selections still pass the owner byte/scope verifier.
                    with os.scandir(group) as possible:
                        paths = []
                        for file in possible:
                            observe_entry()
                            relative = local_original(Path(file.path))
                            if relative is not None:
                                paths.append(relative)
                    if len(paths) > 1:
                        registered = ([path for path in paths if is_registered_primary(path)]
                                      if is_registered_primary is not None else [])
                        if registered:
                            if hint is not None and hint not in registered:
                                _logger.warning("Dayu optional metadata ignored: provider_cache_primary_hint_conflict")
                            paths = registered
                        else:
                            sole = sole_dayu_primary(map(Path, paths))
                            if sole is not None:
                                paths = [sole.as_posix()]
                            elif hint in paths:
                                paths = [hint]
                    if len(paths) == 1:
                        selected.add(paths[0])
                    elif paths:
                        unresolved = True
        if unresolved:
            reason = "dayu_local_original_ambiguous"
            if record_unresolved_primary is None:
                raise SourceReadError("blocked", reason)
            record_unresolved_primary(reason)
        return selected

    def enumerate(self, root_path: Path, *, limit: int | None = None,
                  relative_paths: set[str] | None = None, compute_hash: bool = True, metadata_reader=None, file_walker=None, primary_filter=None) -> list[NormalizedCandidate]:
        candidates: list[NormalizedCandidate] = []
        groups: dict[str, list[Path]] = {}
        paths_to_visit = (_selected_dayu_paths(root_path, relative_paths, file_walker=file_walker)
                          if relative_paths is not None else sorted(walk_document_files(root_path)))
        for path in paths_to_visit:
            groups.setdefault(
                _group_key(path.relative_to(root_path).as_posix()), []
            ).append(path)
        for group_key, paths in sorted(groups.items()):
            parts = Path(group_key).parts
            group_dir = (
                root_path.joinpath(*parts)
                if len(paths) > 1 or Path(group_key).suffix == ""
                else paths[0].parent
            )
            metadata = read_dayu_metadata(group_dir / "meta.json", metadata_reader)
            names = {path.name: path for path in paths}
            preferred: Path | None = None
            for name in (
                str(metadata.get("selected_primary_document") or ""),
                str(metadata.get("primary_document") or ""),
            ):
                if name in names and is_dayu_document(names[name]):
                    preferred = names[name]
                    break
            if relative_paths is not None:
                directed = sole_dayu_primary(paths)
                if directed is not None and directed.relative_to(root_path).as_posix() in relative_paths:
                    preferred = directed
            if preferred is None:
                preferred = next(
                    (path for path in paths if path.suffix.lower() == ".pdf"),
                    None,
                )
            if preferred is None:
                preferred = next(
                    (path for path in paths
                     if path.suffix.lower() in {".htm", ".html"}
                     and path.name != "meta.json"),
                    None,
                )
            if preferred is None:
                preferred = next(
                    (path for path in paths if is_dayu_document(path)),
                    None,
                )
            if preferred is None:
                # metadata-only group (no preferred file): never ingest a
                # byte-less placeholder (v1 Phase 15.4 rule).
                continue
            if primary_filter is not None and not primary_filter(preferred.relative_to(root_path).as_posix()):
                continue
            metadata = _merge_dayu_hints(preferred, metadata, metadata, metadata_reader)
            if not metadata.get("source_url") and not metadata.get("https_url"):
                edgar_url = construct_edgar_url(metadata)
                if edgar_url is not None:
                    metadata.setdefault("source_url", edgar_url)
            if not metadata.get("market") and metadata.get("accession_number"):
                metadata["market"] = "US"
            if not metadata.get("security_id") and metadata.get("ticker"):
                metadata["security_id"] = str(metadata["ticker"])
            if not metadata.get("market") and parts:
                ticker = parts[0]
                entity_meta_path = root_path / ticker / "meta.json"
                entity_payload = read_dayu_metadata(entity_meta_path, metadata_reader)
                market_value = str(entity_payload.get("market") or "").strip()
                if market_value:
                    metadata["market"] = market_value
            for path in sorted(paths):
                if path.name == "meta.json" or path.name.endswith("manifest.json"):
                    role = "metadata"
                elif path.name.endswith("_docling.json"):
                    role = "processed_docling"
                elif path == preferred:
                    role = "original_primary"
                else:
                    role = "original_attachment"
                candidates.append(NormalizedCandidate(
                    relative_path=path.relative_to(root_path).as_posix(),
                    content_sha256=_sha256_file(path) if compute_hash else "",
                    group_key=group_key,
                    role=role,
                    normalized=metadata,
                ))
            if limit is not None and len(candidates) >= limit:
                break
        return candidates


def _selected_dayu_paths(root: Path, paths: set[str], *, file_walker=None) -> list[Path]:
    scope = SourceRegistrationScope("dayu", frozenset(paths))
    return scope.filing_paths(root, file_walker or walk_document_files)


def _sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


__all__ = ["DayuAdapter", "construct_edgar_url", "enrich_dayu_metadata", "is_dayu_document", "read_dayu_metadata"]
