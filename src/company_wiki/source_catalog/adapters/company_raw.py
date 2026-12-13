"""WU-601: company_raw adapter — mechanically extracted from scanner v1.

Enumerates company direct originals and legacy ``raw/`` with sidecar pairing.  The
decision/identity/hash semantics are byte-for-byte what scanner v1 produced
(parity tests lock this); known-bad behaviors are NOT fixed here — they get
separate RED owners (WU-603).
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import unicodedata

from ..acquisition_sidecar import (
    ACQUISITION_SIDECAR_SUFFIX,
    read_acquisition_sidecar,
)
from ..source_location import relative_source_path
from .interface import NormalizedCandidate
from ..source_group_scope import SourceRegistrationScope
from ..models import DOCUMENT_EXTENSIONS
from ..source_location import relative_segments


_INVALID_WINDOWS_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_RESERVED_WINDOWS_NAMES = frozenset({
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
})


def _safe_company_component(value: str, *, limit: int = 80) -> str:
    """Match canonical_writer._safe_component so sanitized dirs are discoverable."""
    normalized = unicodedata.normalize("NFC", value).strip()
    normalized = _INVALID_WINDOWS_CHARS.sub("_", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip(" .")
    if not normalized:
        normalized = "document"
    if normalized.upper() in _RESERVED_WINDOWS_NAMES:
        normalized = "_" + normalized
    return normalized[:limit].rstrip(" .") or "document"


class CompanyRawAdapter:
    """company_raw layout: companies/{company}/raw/... + .source.json."""

    adapter_id = "company_raw_v1"
    version = "1.0.0"

    def __init__(self, *, portfolio_urls: dict[str, str] | None = None):
        self._portfolio_urls = portfolio_urls or {}

    def discover_issuer_paths(
        self, root_path: Path, *, names: tuple[str, ...], security_ids: tuple[str, ...],
        is_local, metadata_reader, observe_group, observe_entry,
    ) -> set[str]:
        """Finite issuer-local originals; the caller owns I/O and budget checks."""
        selected, seen_directories = set(), set()
        candidate_names: set[str] = set()
        for raw_name in names:
            if not isinstance(raw_name, str) or not raw_name.strip():
                continue
            if relative_segments(raw_name) != (raw_name,):
                continue
            if not _INVALID_WINDOWS_CHARS.search(raw_name):
                candidate_names.add(raw_name)
            sanitized = _safe_company_component(raw_name, limit=80)
            if (
                sanitized
                and relative_segments(sanitized) == (sanitized,)
                and not _INVALID_WINDOWS_CHARS.search(sanitized)
            ):
                candidate_names.add(sanitized)
        for name in sorted(candidate_names):
            base = root_path / name
            try:
                if not is_local(base, directory=True):
                    continue
            except OSError:
                continue
            issuer_root = Path(os.path.realpath(base))
            stack = [base]
            while stack:
                directory = stack.pop()
                real_directory = Path(os.path.realpath(directory))
                if real_directory in seen_directories or not real_directory.is_relative_to(issuer_root):
                    continue
                seen_directories.add(real_directory)
                observe_group()
                with os.scandir(directory) as entries:
                    for entry in entries:
                        observe_entry()
                        path = Path(entry.path)
                        if entry.is_dir(follow_symlinks=False):
                            if ((directory != base or entry.name == "raw")
                                    and entry.name != ".rejections"
                                    and is_local(path, directory=True)):
                                stack.append(path)
                        elif (path.suffix.lower() in DOCUMENT_EXTENSIONS
                              and not entry.name.endswith(ACQUISITION_SIDECAR_SUFFIX)
                              and entry.name != "meta.json"
                              and is_local(path, directory=False)):
                            selected.add(path.relative_to(root_path).as_posix())
        return selected

    def enumerate(self, root_path: Path, *, limit: int | None = None,
                  relative_paths: set[str] | None = None, compute_hash: bool = True, metadata_reader=None, primary_filter=None) -> list[NormalizedCandidate]:
        read_metadata = metadata_reader or read_acquisition_sidecar
        candidates: list[NormalizedCandidate] = []
        for company in sorted(
            ({root_path / value.split("/", 1)[0] for value in relative_paths}
             if relative_paths is not None else {item for item in root_path.iterdir() if item.is_dir()}),
            key=lambda item: item.name,
        ):
            paths = (SourceRegistrationScope(self.adapter_id, frozenset(relative_paths)).company_paths(
                root_path, company.name, ACQUISITION_SIDECAR_SUFFIX)
                if relative_paths is not None else SourceRegistrationScope.all_company_paths(root_path, company.name))
            sidecars = {
                str(path)[: -len(ACQUISITION_SIDECAR_SUFFIX)]: path
                for path in paths
                if path.name.endswith(ACQUISITION_SIDECAR_SUFFIX)
            }
            primary_paths = [
                path for path in paths
                if not path.name.endswith(ACQUISITION_SIDECAR_SUFFIX)
            ]
            for path in primary_paths:
                relative = relative_source_path(path, root_path)
                if primary_filter is not None and not primary_filter(relative):
                    continue
                sidecar = sidecars.get(str(path))
                metadata = read_metadata(sidecar) if sidecar else {}
                # Phase 16.1: sidecar without URL enriched from dayu meta
                if not metadata.get("source_url") and not metadata.get("https_url"):
                    portfolio_url = self._portfolio_urls.get(company.name)
                    if portfolio_url:
                        metadata = dict(metadata)
                        metadata["source_url"] = portfolio_url
                # Phase 18.4: SEC company_raw identity backfill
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
                candidates.append(NormalizedCandidate(
                    relative_path=relative,
                    content_sha256=_sha256_file(path) if compute_hash else "",
                    group_key=relative,
                    role="original_primary",
                    normalized=metadata,
                    evidence={"entity": {"origin": "directory",
                                         "source_pointer": "company-name"}},
                ))
                if sidecar is not None:
                    candidates.append(NormalizedCandidate(
                        relative_path=relative_source_path(sidecar, root_path),
                        content_sha256=_sha256_file(sidecar) if compute_hash else "",
                        group_key=relative,
                        role="metadata",
                        normalized=metadata,
                    ))
            primary_names = {str(path) for path in primary_paths}
            for target, sidecar in sorted(sidecars.items()):
                if target in primary_names:
                    continue
                relative = relative_source_path(sidecar, root_path)
                if primary_filter is not None and not primary_filter(relative):
                    continue
                candidates.append(NormalizedCandidate(
                    relative_path=relative,
                    content_sha256=_sha256_file(sidecar) if compute_hash else "",
                    group_key=relative[: -len(ACQUISITION_SIDECAR_SUFFIX)],
                    role="metadata",
                    normalized=read_metadata(sidecar),
                ))
            if limit is not None and len(candidates) >= limit:
                break
        return candidates


def _sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()
