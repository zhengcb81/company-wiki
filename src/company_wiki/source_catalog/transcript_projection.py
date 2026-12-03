"""Local FMP transcript views over an already registered immutable source."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, replace
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from company_wiki.atomic_file import atomic_output
from company_wiki.file_mutex import win32_filesystem_path
from company_wiki.source_contract import SourceReadBudgetPort, SourceRef, VerifiedContent

from .service import SourceCatalog
from .source_reader import SourceVersionReader
from .source_request import SourceRequest
from .transcript_fmp_contract import (
    FmpRecordBinding,
    bind_fmp_record,
    decode_fmp_records,
)
from .transcript_projection_scope import TranscriptListing
from .transcript_text_extract import TRANSCRIPT_JSON_EXTRACTOR, TranscriptMaterial, extract_verified_json_view
from .transcript_tool_errors import TranscriptToolContractError


_SCHEMA = "fmp-transcript-view/1"
_SCOPED_SCHEMA = "fmp-transcript-view/2"
_ID_PREFIX = "urn:company-wiki:transcript-view:sha256:"
_DIGEST = re.compile("[0-9a-f]{64}")


class TranscriptProjectionError(ValueError):
    """A stored transcript view cannot be tied to the exact original."""


@dataclass(frozen=True)
class TranscriptView:
    projection_id: str
    source_ref: SourceRef
    ticker: str
    fiscal_year: int
    fiscal_quarter: int
    record: FmpRecordBinding
    extractor_version: str = TRANSCRIPT_JSON_EXTRACTOR
    publication_date: None = None
    as_of_cutoff_verified: bool = False
    listing: TranscriptListing | None = None

    def _payload(self) -> dict[str, Any]:
        return {
            "schema_version": _SCHEMA if self.listing is None else _SCOPED_SCHEMA,
            "source_ref": self.source_ref.to_dict(),
            "ticker": self.ticker,
            "fiscal_year": self.fiscal_year,
            "fiscal_quarter": self.fiscal_quarter,
            "record": asdict(self.record),
            "extractor_version": self.extractor_version,
            "publication_date": self.publication_date,
            "as_of_cutoff_verified": self.as_of_cutoff_verified,
            **({"listing": asdict(self.listing)} if self.listing is not None else {}),
        }

    def to_dict(self) -> dict[str, Any]:
        return {"projection_id": self.projection_id, **self._payload()}


@dataclass(frozen=True)
class ReadTranscriptView:
    view: TranscriptView
    material: TranscriptMaterial


def _canonical(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def _projection_id(payload: Mapping[str, Any]) -> str:
    return _ID_PREFIX + hashlib.sha256(_canonical(payload)).hexdigest()


def _path(catalog: SourceCatalog, projection_id: str) -> Path:
    if not isinstance(projection_id, str) or not projection_id.startswith(_ID_PREFIX):
        raise TranscriptProjectionError("invalid transcript projection ID")
    digest = projection_id[len(_ID_PREFIX):]
    if not _DIGEST.fullmatch(digest):
        raise TranscriptProjectionError("invalid transcript projection ID")
    owner = Path(catalog.config.catalog_dir).resolve()
    root = win32_filesystem_path(owner / "transcript-views")
    path = win32_filesystem_path(root / (digest + ".json"))
    if win32_filesystem_path(root.resolve()) != root or win32_filesystem_path(path.resolve()) != path:
        raise TranscriptProjectionError("transcript projection path is not owner-local")
    return path


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise TranscriptProjectionError("duplicate transcript projection field")
        result[key] = value
    return result


def _load(catalog: SourceCatalog, projection_id: str) -> dict[str, Any]:
    path = _path(catalog, projection_id)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
        if (not isinstance(payload, dict) or payload.get("schema_version") not in {_SCHEMA, _SCOPED_SCHEMA}
                or _projection_id(payload) != projection_id):
            raise TranscriptProjectionError("transcript projection identity mismatch")
    except (OSError, ValueError, RecursionError) as exc:
        raise TranscriptProjectionError("transcript projection is unavailable or corrupt") from exc
    return payload


def _save(catalog: SourceCatalog, view: TranscriptView) -> None:
    path = _path(catalog, view.projection_id)
    if path.exists():
        _load(catalog, view.projection_id)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with atomic_output(path, sync=True) as stream:
        stream.write(_canonical(view._payload()) + b"\n")


def _records(content: VerifiedContent) -> list[Any]:
    try:
        return decode_fmp_records(content.data)
    except TranscriptToolContractError as exc:
        raise TranscriptProjectionError("transcript projection parent is not a valid record carrier") from exc


def _record(record: Any, index: int) -> tuple[str, int, int, FmpRecordBinding]:
    try:
        return bind_fmp_record(record, index)
    except TranscriptToolContractError as exc:
        raise TranscriptProjectionError("transcript projection record is invalid") from exc


def _make_view(
    source_ref: SourceRef, ticker: str, year: int, quarter: int, record: FmpRecordBinding,
    *, listing: TranscriptListing | None = None,
) -> TranscriptView:
    base = TranscriptView("", source_ref, ticker, year, quarter, record, listing=listing)
    return replace(base, projection_id=_projection_id(base._payload()))


def publish_selected_transcript_view(
    catalog: SourceCatalog, source_ref: SourceRef, *, request: SourceRequest,
    selected: FmpRecordBinding, budget: SourceReadBudgetPort | None = None,
    listing: TranscriptListing | None = None,
) -> ReadTranscriptView:
    """Publish the one selected view after a real replay of its exact parent."""
    if source_ref.mime_type != "application/json" or request.document_kind != "investor_call_transcript":
        raise TranscriptProjectionError("transcript projection requires a JSON transcript carrier and request")
    if listing is not None and listing != TranscriptListing.from_request(request, listing.exchange):
        raise TranscriptProjectionError("selected transcript listing differs from the request")
    content = SourceVersionReader(catalog).open_version(source_ref, purpose="source_export", budget=budget)
    records = _records(content)
    if not 0 <= selected.index < len(records):
        raise TranscriptProjectionError("transcript projection record is missing")
    ticker, year, quarter, record = _record(records[selected.index], selected.index)
    if (
        record != selected
        or (ticker, year, f"Q{quarter}") != (request.security_id, request.fiscal_year, request.fiscal_period)
        or record.call_date > request.as_of_date
    ):
        raise TranscriptProjectionError("selected transcript projection differs from the verified parent or scope")
    view = _make_view(source_ref, ticker, year, quarter, record, listing=listing)
    material = extract_verified_json_view(content, selected_index=record.index)
    _save(catalog, view)
    return ReadTranscriptView(view, material)


def project_transcript_views(
    catalog: SourceCatalog, source_ref: SourceRef, *, request: SourceRequest,
    budget: SourceReadBudgetPort | None = None,
) -> tuple[TranscriptView, ...]:
    """Persist the eligible record views without changing or fetching the parent."""
    if source_ref.mime_type != "application/json" or request.document_kind != "investor_call_transcript":
        raise TranscriptProjectionError("transcript projection requires a JSON transcript carrier and request")
    content = SourceVersionReader(catalog).open_version(source_ref, purpose="source_export", budget=budget)
    eligible: dict[str, TranscriptView] = {}
    for index, raw in enumerate(_records(content)):
        ticker, year, quarter, record = _record(raw, index)
        if (ticker, year, f"Q{quarter}") != (request.security_id, request.fiscal_year, request.fiscal_period):
            continue
        if record.call_date > request.as_of_date or record.key in eligible:
            continue
        eligible[record.key] = _make_view(source_ref, ticker, year, quarter, record)
    for view in eligible.values():
        _save(catalog, view)
    return tuple(eligible.values())


def open_transcript_views(
    catalog: SourceCatalog, projection_ids: Iterable[str], *,
    budget: SourceReadBudgetPort | None = None,
) -> tuple[ReadTranscriptView, ...]:
    """Cold-read saved views, sharing the verified parent for this read only."""
    reader = SourceVersionReader(catalog)
    opened: dict[SourceRef, tuple[VerifiedContent, list[Any]]] = {}
    result = []
    for projection_id in projection_ids:
        payload = _load(catalog, projection_id)
        try:
            source_ref = SourceRef.from_dict(payload["source_ref"])
            index = payload["record"]["index"]
            listing = (TranscriptListing(**payload["listing"])
                       if payload["schema_version"] == _SCOPED_SCHEMA else None)
        except (KeyError, TypeError, ValueError) as exc:
            raise TranscriptProjectionError("transcript projection reference is invalid") from exc
        if source_ref.mime_type != "application/json" or type(index) is not int or index < 0:
            raise TranscriptProjectionError("transcript projection location is invalid")
        if source_ref not in opened:
            content = reader.open_version(source_ref, purpose="source_export", budget=budget)
            opened[source_ref] = content, _records(content)
        content, records = opened[source_ref]
        if index >= len(records):
            raise TranscriptProjectionError("transcript projection record is missing")
        ticker, year, quarter, record = _record(records[index], index)
        view = TranscriptView(projection_id, source_ref, ticker, year, quarter, record, listing=listing)
        if (payload != view._payload()
                or listing is not None and listing.security_id != ticker):
            raise TranscriptProjectionError("transcript projection differs from the verified parent")
        result.append(ReadTranscriptView(view, extract_verified_json_view(content, selected_index=index)))
    return tuple(result)
