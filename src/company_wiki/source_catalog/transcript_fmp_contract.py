"""FMP-only transcript envelope checks, isolated from the legacy provider path."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime
import re
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .acquisition_contracts import DownloadCandidate
from .source_request import SourceRequest
from .transcript_tool_errors import TranscriptToolContractError

_FMP_HOST = "financialmodelingprep.com"
_FMP_PATH = "/stable/earning-call-transcript"


@dataclass(frozen=True)
class FmpRecordBinding:
    """Validated logical identity and its location in a separately hashed capture."""

    key: str
    index: int
    pointer: str
    call_date: str
    observed_time: str
    canonical_content_sha256: str
    content_bytes: int


def _canonical_date(value: Any, name: str) -> str:
    if not isinstance(value, str):
        raise TranscriptToolContractError(f"invalid {name}")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise TranscriptToolContractError(f"invalid {name}") from exc
    if parsed.isoformat() != value:
        raise TranscriptToolContractError(f"invalid {name}")
    return value


def _query_matches(query: dict[str, list[str]], request: SourceRequest) -> bool:
    return (
        set(query) == {"symbol", "year", "quarter"}
        and all(len(values) == 1 and values[0] for values in query.values())
        and query.get("symbol") == [request.security_id]
        and query.get("year") == [str(request.fiscal_year)]
        and query.get("quarter") == [(request.fiscal_period or "").removeprefix("Q")]
    )


def _url_authority_matches(parsed: Any) -> bool:
    return (
        parsed.scheme == "https"
        and parsed.hostname == _FMP_HOST
        and parsed.port is None
        and parsed.path == _FMP_PATH
        and parsed.username is None
        and parsed.password is None
        and not parsed.fragment
    )


def validate_fmp_url(source_url: str, request: SourceRequest) -> None:
    parsed = urlsplit(source_url)
    if not _url_authority_matches(parsed):
        raise TranscriptToolContractError("FMP source URL is not canonical")
    try:
        query = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True)
    except ValueError as exc:
        raise TranscriptToolContractError("FMP source URL query is invalid") from exc
    if not _query_matches(query, request):
        raise TranscriptToolContractError("FMP source URL does not match requested security and period")


def _unknown_cutoff(candidate: DownloadCandidate, verified: Any) -> None:
    if verified or candidate.filing_date is not None:
        raise TranscriptToolContractError("unknown publication date has invalid cutoff")


def _known_cutoff(value: Any, candidate: DownloadCandidate, request: SourceRequest, verified: Any) -> str:
    publication_date = _canonical_date(value, "publication_date")
    if not verified or publication_date > request.as_of_date or publication_date != candidate.filing_date:
        raise TranscriptToolContractError("publication cutoff is not verified")
    return publication_date


def _validate_cutoff(payload: dict[str, Any], candidate: DownloadCandidate, request: SourceRequest) -> tuple[str, str | None, bool]:
    call_date = _canonical_date(payload.get("call_date"), "call_date")
    verified = payload.get("as_of_cutoff_verified")
    if type(verified) is not bool or call_date > request.as_of_date:
        raise TranscriptToolContractError("invalid FMP cutoff metadata")
    publication_date = payload.get("publication_date")
    if publication_date is None:
        _unknown_cutoff(candidate, verified)
        return call_date, None, False
    publication_date = _known_cutoff(publication_date, candidate, request, verified)
    return call_date, publication_date, True


def validate_fmp_period(payload: dict[str, Any], candidate: DownloadCandidate, request: SourceRequest) -> tuple[str, str | None, bool]:
    if payload.get("fiscal_period") != f"{request.fiscal_year}-{request.fiscal_period}":
        raise TranscriptToolContractError("result fiscal period does not match request")
    if payload.get("as_of_date") != request.as_of_date:
        raise TranscriptToolContractError("result as_of_date does not match request")
    return _validate_cutoff(payload, candidate, request)


def decode_fmp_records(original: bytes) -> list[Any]:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        record: dict[str, Any] = {}
        for key, value in pairs:
            if key in record:
                raise TranscriptToolContractError("duplicate FMP original JSON key")
            record[key] = value
        return record

    def reject_constant(value: str) -> None:
        raise TranscriptToolContractError("invalid FMP original JSON constant")

    try:
        data = json.loads(original.decode("utf-8", errors="strict"), object_pairs_hook=unique,
                          parse_constant=reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, TranscriptToolContractError) as exc:
        raise TranscriptToolContractError("FMP original JSON is invalid") from exc
    if not isinstance(data, list):
        raise TranscriptToolContractError("FMP original must contain a record array")
    return data


def _decode_record(original: bytes, *, index: int | None) -> dict[str, Any]:
    data = decode_fmp_records(original)
    if index is None:
        if len(data) != 1:
            raise TranscriptToolContractError("FMP original must contain one record without a selection")
        index = 0
    if index >= len(data) or not isinstance(data[index], dict):
        raise TranscriptToolContractError("FMP selected original record is missing")
    return data[index]


def _record_scope(record: dict[str, Any]) -> tuple[str, int, int, str]:
    # Provider raw JSON is preserved, not rewritten into our envelope schema.
    # Optional metadata does not change the required identity/content binding.
    if not {"symbol", "year", "date", "content"}.issubset(record):
        raise TranscriptToolContractError("FMP original is missing required fields")
    year = record["year"]
    if isinstance(year, str) and re.fullmatch(r"[0-9]{4}", year):
        year = int(year)
    if type(year) is not int:
        raise TranscriptToolContractError("FMP original fiscal year is invalid")
    quarters = []
    for name in ("period", "quarter"):
        if name not in record:
            continue
        value = record[name]
        if type(value) is int and 1 <= value <= 4:
            quarters.append(f"Q{value}")
        elif isinstance(value, str) and (match := re.fullmatch(r"Q?([1-4])", value.strip(), re.IGNORECASE)):
            quarters.append("Q" + match.group(1))
        else:
            raise TranscriptToolContractError("FMP original fiscal quarter is invalid")
    if not quarters or len(set(quarters)) != 1:
        raise TranscriptToolContractError("FMP original fiscal quarter is absent or conflicting")
    raw_symbol = record["symbol"]
    symbol = raw_symbol.strip().upper() if isinstance(raw_symbol, str) else ""
    if not symbol:
        raise TranscriptToolContractError("FMP original identity is invalid")
    raw_date = record["date"]
    if not isinstance(raw_date, str):
        raise TranscriptToolContractError("invalid FMP original call date")
    try:
        call_date = datetime.fromisoformat(raw_date.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        call_date = _canonical_date(raw_date, "FMP original call date")
    return symbol, year, int(quarters[0][1:]), call_date


def _record_content(record: dict[str, Any]) -> tuple[str, int]:
    content = record["content"]
    if not isinstance(content, str) or not content.strip():
        raise TranscriptToolContractError("FMP original transcript content is empty")
    try:
        canonical = content.replace("\r\n", "\n").replace("\r", "\n").strip().encode("utf-8")
    except UnicodeEncodeError as exc:
        raise TranscriptToolContractError("FMP original transcript content is not UTF-8") from exc
    return hashlib.sha256(canonical).hexdigest(), len(canonical)


def _selected_record(payload: dict[str, Any]) -> tuple[dict[str, Any], int] | None:
    if "selected_record" not in payload:
        return None
    selection = payload["selected_record"]
    if not isinstance(selection, dict):
        raise TranscriptToolContractError("invalid FMP selected record location")
    index = selection.get("index")
    if type(index) is not int or index < 0 or selection.get("pointer") != f"/{index}/content":
        raise TranscriptToolContractError("invalid FMP selected record location")
    return selection, index


def _observe_selected_time(raw_date: str, call_date: str) -> str:
    if raw_date == call_date:
        return call_date
    if raw_date[:10] != call_date or raw_date[10:11] not in {"T", " "}:
        raise TranscriptToolContractError("invalid FMP selected record time")
    try:
        timestamp = raw_date.removesuffix("Z") + ("+00:00" if raw_date.endswith("Z") else "")
        return datetime.fromisoformat(timestamp).isoformat()
    except ValueError as exc:
        raise TranscriptToolContractError("invalid FMP selected record time") from exc


def _bind_record(
    record: dict[str, Any], index: int, ticker: str, year: int, quarter: int, call_date: str,
    content_sha256: str, content_bytes: int,
) -> FmpRecordBinding:
    observed = _observe_selected_time(record["date"], call_date)
    key_input = json.dumps((ticker, year, quarter, observed, content_sha256),
                           separators=(",", ":")).encode("utf-8")
    key = "fmp-record/1:" + hashlib.sha256(key_input).hexdigest()
    return FmpRecordBinding(key, index, f"/{index}/content", call_date, observed,
                            content_sha256, content_bytes)


def bind_fmp_record(record: Any, index: int) -> tuple[str, int, int, FmpRecordBinding]:
    """Describe a row re-opened from a verified canonical carrier."""
    if not isinstance(record, dict):
        raise TranscriptToolContractError("FMP selected original record is missing")
    ticker, year, quarter, call_date = _record_scope(record)
    content_sha256, content_bytes = _record_content(record)
    return ticker, year, quarter, _bind_record(
        record, index, ticker, year, quarter, call_date, content_sha256, content_bytes)


def validate_fmp_original(
    payload: dict[str, Any], original: bytes, request: SourceRequest, candidate: DownloadCandidate,
) -> FmpRecordBinding | None:
    selected = _selected_record(payload)
    record = _decode_record(original, index=selected[1] if selected is not None else None)
    ticker, year, quarter, call_date = _record_scope(record)
    if (ticker, f"Q{quarter}", year) != (request.security_id, request.fiscal_period, request.fiscal_year):
        raise TranscriptToolContractError("FMP original identity or period mismatch")
    document_date = candidate.provider_document_id.rsplit(":", maxsplit=1)[-1]
    if call_date != payload["call_date"] or document_date != call_date:
        raise TranscriptToolContractError("FMP original call date mismatch")
    content_sha256, content_bytes = _record_content(record)
    if (content_sha256, content_bytes) != (payload["canonical_content_sha256"], payload["content_bytes"]):
        raise TranscriptToolContractError("FMP canonical content hash or size mismatch")
    if selected is None:
        return None
    selection, index = selected
    actual = _bind_record(record, index, ticker, year, quarter, call_date, content_sha256, content_bytes)
    if (selection.get("key"), selection.get("call_date"), selection.get("observed_time"),
            selection.get("canonical_content_sha256"), selection.get("content_bytes")) != (
                actual.key, actual.call_date, actual.observed_time,
                actual.canonical_content_sha256, actual.content_bytes
            ) or type(selection.get("content_bytes")) is not int:
        raise TranscriptToolContractError("FMP selected record differs from the original")
    return actual
