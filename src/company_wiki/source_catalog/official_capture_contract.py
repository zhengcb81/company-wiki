"""Validate capture observations without constructing storage or provider owners."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
import json
from typing import Any

PPTX_MIME = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
CAPTURE_SUFFIXES = {"application/pdf": ".pdf", "text/html": ".html",
                     "application/xhtml+xml": ".html", "text/plain": ".txt",
                     "application/json": ".json", PPTX_MIME: ".pptx", DOCX_MIME: ".docx"}


class OfficialSourceError(ValueError):
    """Named source-data refusal, not another permission gate."""


def attach_capture_http_observation(error: Exception, receipt: dict[str, Any]) -> None:
    """Project the same finite captured observation at every import failure.

    A completed download may fail SHA/MIME/storage after the network has
    closed; that must not discard known HTTP usage. Local imports have no
    such observation, and nothing is inferred from the caller's source MIME.
    """
    observed = receipt.get("http_observation")
    if isinstance(observed, dict):
        finite: dict[str, Any] = {}
        status = observed.get("status_code")
        if type(status) is int and 100 <= status <= 599:
            finite["status_code"] = status
        for field in ("mime_type", "content_encoding"):
            value = observed.get(field)
            if isinstance(value, str):
                finite[field] = value[:128]
        size = observed.get("wire_content_length")
        if size is None or (type(size) is int and 0 <= size < 10 ** 20):
            finite["wire_content_length"] = size
        if finite:
            setattr(error, "http_observation", finite)
    wire = receipt.get("http_wire_bytes")
    if type(wire) is int and wire >= 0:
        setattr(error, "http_wire_bytes", wire)
    complete = receipt.get("http_wire_usage_complete")
    if type(complete) is bool:
        setattr(error, "http_wire_usage_complete", complete)


def require_capture_text(value, field):
    if (
        not isinstance(value, str)
        or not value.strip()
        or value.strip() != value
    ):
        raise OfficialSourceError("invalid_" + field)
    return value


def validate_capture_receipt(capture, *, sha, byte_size=None):
    """Validate persisted observation shapes before reporting real capture/usage."""
    if (not isinstance(capture, dict) or capture.get("content_sha256") != sha
            or type(capture.get("response_bytes")) is not int
            or not 0 <= capture["response_bytes"]
            or (byte_size is not None and capture["response_bytes"] != byte_size)):
        raise OfficialSourceError("capture_byte_identity_mismatch")
    try:
        json.dumps(capture, ensure_ascii=False, allow_nan=False).encode()
    except (TypeError, ValueError, RecursionError) as original_error:
        raise OfficialSourceError("invalid_capture_receipt") from original_error
    for field in ["capture_method", "tool_name", "tool_call_id", "captured_at"]:
        require_capture_text(capture.get(field), field)
    try:
        dt = datetime.fromisoformat(capture["captured_at"].replace("Z", "+00:00"))
        if dt.tzinfo is None:
            raise ValueError()
    except (ValueError, TypeError) as original_error:
        raise OfficialSourceError("invalid_capture_time") from original_error
    if "http_status" in capture and (type(capture["http_status"]) is not int
                                     or not 100 <= capture["http_status"] <= 599):
        raise OfficialSourceError("invalid_capture_receipt")
    if "http_requests" in capture and (type(capture["http_requests"]) is not int
                                       or capture["http_requests"] < 0):
        raise OfficialSourceError("invalid_capture_receipt")
    for field in ("usage_complete", "provider_started"):
        if field in capture and type(capture[field]) is not bool:
            raise OfficialSourceError("invalid_capture_receipt")
    for field in ("acquisition_usage", "cumulative_acquisition_usage"):
        if field not in capture:
            continue
        usage = capture[field]
        if (not isinstance(usage, dict) or usage.get("schema_version") != "1.0"
                or type(usage.get("response_bytes")) is not int or usage["response_bytes"] < 0
                or not isinstance(usage.get("cost_usd"), str)):
            raise OfficialSourceError("invalid_capture_receipt")
        try:
            cost = Decimal(usage["cost_usd"])
            if not cost.is_finite() or cost < 0:
                raise ValueError()
        except (InvalidOperation, ValueError) as original_error:
            raise OfficialSourceError("invalid_capture_receipt") from original_error
    return dt
