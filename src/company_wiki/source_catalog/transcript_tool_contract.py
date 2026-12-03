"""Pure consumer contract for an earnings-transcript result `/2` envelope."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from .acquisition_contracts import DownloadCandidate
from .source_request import SourceRequest
from .transcript_fmp_contract import (
    FmpRecordBinding,
    validate_fmp_original,
    validate_fmp_period,
    validate_fmp_url,
)
from .transcript_tool_errors import TranscriptToolContractError


TRANSCRIPT_RESULT_SCHEMA = "earnings-transcript-result/2"
MAX_TOOL_RESULT_BYTES = 25 * 1024 * 1024
MAX_PROVIDER_PAYLOAD_BYTES = 16 * 1024 * 1024
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_RETRIEVAL_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]+)?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
_MIME_TYPES = frozenset({"text/html", "application/xhtml+xml", "text/plain"})
_FMP_MIME = "application/json"
_RESULT_FIELDS = frozenset(
    {
        "schema_version",
        "request_id",
        "status",
        "provider",
        "ticker",
        "exchange",
        "fiscal_period",
        "as_of_date",
        "title",
        "source_url",
        "provider_document_id",
        "published_date",
        "extraction_version",
        "provider_payload_sha256",
        "canonical_content_sha256",
        "content_bytes",
        "provider_payload_encoding",
        "provider_payload_base64",
        "provider_payload_mime_type",
        "effective_url",
        "http_status",
        "retrieved_at",
        "adapter_name",
        "adapter_version",
    }
)
_FMP_RESULT_FIELDS = frozenset(
    (_RESULT_FIELDS - {"published_date"})
    | {"call_date", "publication_date", "as_of_cutoff_verified"}
)


@dataclass(frozen=True)
class ValidatedTranscriptPayload:
    original: bytes
    mime_type: str
    security_id: str
    retrieved_at: str
    adapter_name: str
    adapter_version: str
    provider_payload_sha256: str
    extraction_version: str
    effective_url: str
    http_status: int
    canonical_content_sha256: str
    content_bytes: int
    call_date: str | None = None
    publication_date: str | None = None
    as_of_cutoff_verified: bool = True
    selected_record: FmpRecordBinding | None = None
    exchange: str | None = None
    json_content_verified: bool = False


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise TranscriptToolContractError("duplicate JSON object key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise TranscriptToolContractError(f"invalid JSON constant: {value}")


def _text(value: Any, name: str, *, max_length: int = 2048) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or len(value) > max_length
    ):
        raise TranscriptToolContractError(f"invalid {name}")
    return value


def _digest(value: Any, name: str) -> str:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise TranscriptToolContractError(f"invalid {name}")
    return value


def _timestamp(value: Any) -> str:
    """Translate the producer's aware timestamp to the catalog's UTC precision."""
    if not isinstance(value, str) or not _RETRIEVAL_TIMESTAMP.fullmatch(value):
        raise TranscriptToolContractError("invalid retrieved_at")
    try:
        instant = datetime.fromisoformat(value[:-1] + "Z" if value.endswith("z") else value)
        return instant.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    except (ValueError, OverflowError) as exc:
        raise TranscriptToolContractError("invalid retrieved_at") from exc


def _raw_text(raw_result: bytes | str) -> str:
    if isinstance(raw_result, bytes):
        if not raw_result:
            raise TranscriptToolContractError("tool result exceeds byte limit")
        try:
            return raw_result.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise TranscriptToolContractError("tool result is not UTF-8") from exc
    if isinstance(raw_result, str):
        if not raw_result:
            raise TranscriptToolContractError("tool result exceeds byte limit")
        return raw_result
    raise TranscriptToolContractError("tool result must be UTF-8 bytes or text")


def _load_payload(raw_result: bytes | str) -> dict[str, Any]:
    try:
        payload = json.loads(
            _raw_text(raw_result),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except (json.JSONDecodeError, TranscriptToolContractError) as exc:
        raise TranscriptToolContractError("tool result is invalid JSON") from exc
    if not isinstance(payload, dict):
        raise TranscriptToolContractError("tool result must be an object")
    if payload.get("schema_version") != TRANSCRIPT_RESULT_SCHEMA:
        raise TranscriptToolContractError("unsupported transcript result schema")
    if payload.get("status") != "fetched":
        raise TranscriptToolContractError("transcript result is not fetched")
    return payload


def _decode_original(payload: dict[str, Any], *, max_bytes: int = MAX_PROVIDER_PAYLOAD_BYTES) -> bytes:
    if payload["provider_payload_encoding"] != "base64":
        raise TranscriptToolContractError("unsupported provider payload encoding")
    encoded_value = payload["provider_payload_base64"]
    if isinstance(encoded_value, str) and len(encoded_value) > 4 * ((max_bytes + 2) // 3):
        raise TranscriptToolContractError("provider payload exceeds byte cap")
    encoded = _text(
        payload["provider_payload_base64"],
        "provider_payload_base64",
        max_length=4 * ((max_bytes + 2) // 3),
    )
    try:
        original = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise TranscriptToolContractError("invalid base64 provider payload") from exc
    if not original or len(original) > max_bytes:
        raise TranscriptToolContractError("provider payload is empty or oversized")
    return original


def _validate_result_binding(
    payload: dict[str, Any], request: SourceRequest, candidate: DownloadCandidate
) -> None:
    if payload["request_id"] != request.request_id:
        raise TranscriptToolContractError("result request_id does not match request")
    if _text(payload["provider"], "provider", max_length=64) != candidate.provider:
        raise TranscriptToolContractError("result provider does not match candidate")
    if payload["provider_document_id"] != candidate.provider_document_id:
        raise TranscriptToolContractError(
            "result document identity does not match candidate"
        )
    if payload["source_url"] != candidate.source_url:
        raise TranscriptToolContractError("result source URL does not match candidate")


def _source_origin(url: str, *, allow_query: bool = False) -> tuple[str, int]:
    if any(ord(character) < 32 or character in "\x7f\\" or character.isspace() for character in url):
        raise TranscriptToolContractError("transcript URL is invalid")
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise TranscriptToolContractError("transcript URL is invalid") from exc
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.fragment or (parsed.query and not allow_query)):
        raise TranscriptToolContractError("transcript URL is not publishable")
    return parsed.hostname, 443 if port is None else port


def _validate_source_urls(
    source_url: str, effective_url: Any, *, provider: str, request: SourceRequest,
) -> str:
    """Preserve both links while keeping publisher authority and scope bound."""
    if not isinstance(effective_url, str):
        raise TranscriptToolContractError("result effective URL is invalid")
    fmp = provider == "fmp"
    if _source_origin(source_url, allow_query=fmp) != _source_origin(effective_url, allow_query=fmp):
        raise TranscriptToolContractError("result effective URL differs from selected source origin")
    if fmp:
        validate_fmp_url(source_url, request)
        if effective_url != source_url:
            validate_fmp_url(effective_url, request)
    return effective_url


def _validate_period(
    payload: dict[str, Any], request: SourceRequest, candidate: DownloadCandidate
) -> tuple[str | None, str | None, bool]:
    if payload["as_of_date"] != request.as_of_date:
        raise TranscriptToolContractError("result as_of_date does not match request")
    if payload["fiscal_period"] != f"{request.fiscal_year}-{request.fiscal_period}":
        raise TranscriptToolContractError("result fiscal period does not match request")
    if payload["published_date"] != candidate.filing_date:
        raise TranscriptToolContractError(
            "result publication date does not match candidate"
        )
    try:
        published = date.fromisoformat(payload["published_date"])
        as_of = date.fromisoformat(request.as_of_date)
    except (TypeError, ValueError) as exc:
        raise TranscriptToolContractError("invalid published_date") from exc
    if published.isoformat() != payload["published_date"] or published > as_of:
        raise TranscriptToolContractError("invalid or future published_date")
    return None, payload["published_date"], True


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


def _candidate_identity(candidate: DownloadCandidate) -> dict[str, Any]:
    try:
        identity = json.loads(candidate.adapter_payload_json or "null")
    except json.JSONDecodeError as exc:
        raise TranscriptToolContractError(
            "candidate security identity is invalid"
        ) from exc
    if not isinstance(identity, dict):
        raise TranscriptToolContractError("candidate security identity is missing")
    return identity


def _ticker_key(value: str) -> str:
    return value.upper().replace(".", "-")


def _validate_security(
    payload: dict[str, Any], request: SourceRequest, candidate: DownloadCandidate
) -> str:
    identity = _candidate_identity(candidate)
    security_id = identity.get("security_id")
    expected_exchange = identity.get("exchange")
    result_ticker = _text(payload["ticker"], "ticker", max_length=32)
    result_exchange = _text(payload["exchange"], "exchange", max_length=32)
    matches = (
        isinstance(request.security_id, str)
        and _ticker_key(result_ticker) == _ticker_key(request.security_id)
        and isinstance(expected_exchange, str)
        and result_exchange.casefold() == expected_exchange.casefold()
        and result_exchange.casefold() in {"nyse", "nasdaq"}
        and identity.get("market") == request.market
        and security_id == request.security_id
    )
    if not matches:
        raise TranscriptToolContractError(
            "result ticker/exchange does not match selected security"
        )
    assert isinstance(security_id, str)
    return security_id


def _validate_byte_cap(original: bytes, max_bytes: int) -> None:
    if type(max_bytes) is not int or max_bytes <= 0:
        raise TranscriptToolContractError("invalid provider payload byte cap")
    if len(original) > max_bytes:
        raise TranscriptToolContractError("provider payload exceeds byte cap")


def _validate_payload_metadata(
    payload: dict[str, Any], original: bytes, *, max_bytes: int
) -> tuple[str, str, str]:
    _text(payload["title"], "title", max_length=512)
    extraction = _text(
        payload["extraction_version"], "extraction_version", max_length=128
    )
    payload_sha = _digest(
        payload["provider_payload_sha256"], "provider_payload_sha256"
    )
    _digest(payload["canonical_content_sha256"], "canonical_content_sha256")
    if hashlib.sha256(original).hexdigest() != payload_sha:
        raise TranscriptToolContractError("provider payload SHA-256 mismatch")
    if type(payload["content_bytes"]) is not int or not (
        0 < payload["content_bytes"]
    ):
        raise TranscriptToolContractError("invalid content_bytes")
    if type(payload["http_status"]) is not int or payload["http_status"] != 200:
        raise TranscriptToolContractError("provider HTTP status is not successful")
    mime_type = _text(
        payload["provider_payload_mime_type"], "provider payload MIME type"
    ).lower()
    if mime_type not in _MIME_TYPES | {_FMP_MIME}:
        raise TranscriptToolContractError("unsupported transcript MIME type")
    _validate_byte_cap(original, max_bytes)
    return mime_type, extraction, payload_sha


def _validate_provider_format(provider: str, mime_type: str, extraction: str) -> None:
    if provider == "fmp":
        if mime_type != _FMP_MIME or extraction != "fmp-api-content/1":
            raise TranscriptToolContractError("FMP MIME or extraction version mismatch")
    elif mime_type not in _MIME_TYPES:
        raise TranscriptToolContractError("unsupported transcript MIME type")


def parse_transcript_tool_result(
    raw_result: bytes | str,
    *,
    request: SourceRequest,
    candidate: DownloadCandidate,
    max_bytes: int = MAX_PROVIDER_PAYLOAD_BYTES,
) -> ValidatedTranscriptPayload:
    payload = _load_payload(raw_result)
    required_fields = _FMP_RESULT_FIELDS if candidate.provider == "fmp" else _RESULT_FIELDS
    if not required_fields.issubset(payload):
        raise TranscriptToolContractError("provider result lacks required fields")
    _validate_result_binding(payload, request, candidate)
    effective_url = _validate_source_urls(
        candidate.source_url, payload["effective_url"], provider=candidate.provider, request=request,
    )
    _validate_byte_cap(b"", max_bytes)
    original = _decode_original(payload, max_bytes=max_bytes)
    call_date: str | None
    publication_date: str | None
    cutoff_verified: bool
    if candidate.provider == "fmp":
        call_date, publication_date, cutoff_verified = validate_fmp_period(
            payload, candidate, request
        )
    else:
        call_date, publication_date, cutoff_verified = _validate_period(
            payload, request, candidate
        )
    security_id = _validate_security(payload, request, candidate)
    mime_type, extraction, payload_sha = _validate_payload_metadata(
        payload, original, max_bytes=max_bytes
    )
    _validate_provider_format(candidate.provider, mime_type, extraction)
    selected_record = None
    json_content_verified = False
    if candidate.provider == "fmp":
        selected_record = validate_fmp_original(payload, original, request, candidate)
        json_content_verified = True
    return ValidatedTranscriptPayload(
        original=original,
        mime_type=mime_type,
        security_id=security_id,
        retrieved_at=_timestamp(payload["retrieved_at"]),
        adapter_name=_text(payload["adapter_name"], "adapter_name", max_length=128),
        adapter_version=_text(
            payload["adapter_version"], "adapter_version", max_length=64
        ),
        provider_payload_sha256=payload_sha,
        extraction_version=extraction,
        effective_url=effective_url,
        http_status=payload["http_status"],
        canonical_content_sha256=payload["canonical_content_sha256"],
        content_bytes=payload["content_bytes"],
        call_date=call_date,
        publication_date=publication_date,
        as_of_cutoff_verified=cutoff_verified,
        selected_record=selected_record,
        exchange=payload["exchange"] if candidate.provider == "fmp" else None,
        json_content_verified=json_content_verified,
    )
