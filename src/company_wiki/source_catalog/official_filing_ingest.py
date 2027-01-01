"""Bounded direct ingestion for official IR / international-exchange filings.

Supports registering primary filings from markets outside CN/HK/US (e.g. EU, CH,
TW, UK, KR, AU, CA) — or any official investor-relations PDF/HTML/TXT URL — into
``company-wiki``'s immutable raw storage and canonical SQLite catalog via the
single ``CanonicalSourceWriter.import_original_staged`` boundary.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
import hashlib
import ipaddress
import os
from pathlib import Path
import shutil
import socket
import tempfile
from typing import Any
from urllib.parse import urlsplit

import httpx

from .canonical_writer import CanonicalImportResult, CanonicalSourceWriter
from .document_kinds import SOURCE_FACT_KINDS
from .download_budget import AcquisitionBudget, AcquisitionLimits
from .source_request import SourceRequest

OFFICIAL_INGEST_SCHEMA_VERSION = "official-filing-ingest/1"
_DEFAULT_MAX_BYTES = 64 * 1024 * 1024  # 64 MiB hard default ceiling
_DEFAULT_TIMEOUT_SECONDS = 120.0
_MIN_PDF_BYTES = 100
_PDF_MAGIC = b"%PDF-"
_CHUNK_BYTES = 64 * 1024
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


class OfficialFilingIngestError(RuntimeError):
    """Typed failure when an official filing URL or local file cannot be ingested."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = code


@dataclass(frozen=True)
class OfficialFilingIngestRequest:
    """Validated parameters for ingesting one official filing into canonical raw."""

    entity: str
    document_kind: str
    title: str
    source_url: str
    market: str | None = None
    security_id: str | None = None
    publisher: str | None = None
    filing_date: str | None = None
    fiscal_year: int | None = None
    fiscal_period: str | None = None
    language: str | None = None
    form_type: str | None = None
    provider_document_id: str | None = None
    as_of_date: str | None = None
    local_file: Path | None = None
    allow_loopback: bool = False


def _validate_public_http_url(url: str, *, allow_loopback: bool = False) -> tuple[str, str]:
    cleaned = url.strip() if isinstance(url, str) else ""
    parsed = urlsplit(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise OfficialFilingIngestError(
            "invalid_source_url", "source_url must be a valid http(s) URL"
        )
    if parsed.username or parsed.password:
        raise OfficialFilingIngestError(
            "invalid_source_url", "source_url must not contain embedded credentials"
        )
    host = parsed.hostname.lower()
    if not allow_loopback:
        if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
            raise OfficialFilingIngestError(
                "source_url_host_refused",
                f"refusing loopback/local official filing host: {host!r}",
            )
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            try:
                infos = socket.getaddrinfo(host, None)
            except OSError:
                infos = []
            for info in infos:
                try:
                    resolved_ip = ipaddress.ip_address(info[4][0])
                except (ValueError, IndexError):
                    continue
                if resolved_ip.is_private or resolved_ip.is_loopback or resolved_ip.is_link_local:
                    raise OfficialFilingIngestError(
                        "source_url_host_refused",
                        f"official filing host resolves to private/loopback address: {host!r}",
                    ) from None
        else:
            if ip.is_private or ip.is_loopback or ip.is_link_local:
                raise OfficialFilingIngestError(
                    "source_url_host_refused",
                    f"refusing private/loopback official filing IP: {host!r}",
                )
    return cleaned, host


def _canonical_optional_date(raw: str | None, field: str) -> str | None:
    if raw is None or not raw.strip():
        return None
    cleaned = raw.strip()
    try:
        parsed = date.fromisoformat(cleaned)
    except ValueError as exc:
        raise OfficialFilingIngestError(
            "invalid_date", f"{field} must be canonical YYYY-MM-DD: {cleaned!r}"
        ) from exc
    if parsed.isoformat() != cleaned:
        raise OfficialFilingIngestError(
            "invalid_date", f"{field} must be canonical YYYY-MM-DD: {cleaned!r}"
        )
    return cleaned


def _infer_mime_and_ext(
    *, source_url: str, content_type: str | None, prefix: bytes, local_path: Path | None = None
) -> tuple[str, str]:
    base_mime = (content_type or "").split(";", 1)[0].strip().lower()
    url_suffix = Path(urlsplit(source_url).path).suffix.lower()
    local_suffix = local_path.suffix.lower() if local_path is not None else ""
    looks_pdf = (
        base_mime == "application/pdf"
        or url_suffix == ".pdf"
        or local_suffix == ".pdf"
        or prefix.startswith(_PDF_MAGIC)
    )
    if looks_pdf:
        if not prefix.startswith(_PDF_MAGIC):
            raise OfficialFilingIngestError(
                "official_pdf_magic_invalid",
                "downloaded/staged content failed %PDF- magic validation (likely HTML/challenge page)",
            )
        return "application/pdf", ".pdf"
    if base_mime in {"text/html", "application/xhtml+xml"} or url_suffix in {".html", ".htm"} or local_suffix in {".html", ".htm"}:
        return "text/html", ".html"
    if base_mime == "text/plain" or url_suffix in {".txt", ".md"} or local_suffix in {".txt", ".md"}:
        return "text/plain", ".txt"
    if base_mime == "application/json" or url_suffix == ".json" or local_suffix == ".json":
        return "application/json", ".json"
    return base_mime or "application/octet-stream", ".bin"


def _stage_from_local_file(
    local_file: Path, staging_dir: Path, *, max_bytes: int, source_url: str
) -> tuple[Path, str, int, str, dict[str, Any]]:
    src = local_file.resolve(strict=True)
    if not src.is_file() or src.is_symlink():
        raise OfficialFilingIngestError("invalid_local_file", f"local file is not a regular file: {src}")
    size = src.stat().st_size
    if size <= 0 or size > max_bytes:
        raise OfficialFilingIngestError(
            "byte_budget_exceeded",
            f"local file byte size {size} is outside allowed bounds (1..{max_bytes})",
        )
    digest = hashlib.sha256()
    prefix = bytearray()
    with src.open("rb") as fh:
        while True:
            chunk = fh.read(_CHUNK_BYTES)
            if not chunk:
                break
            if len(prefix) < len(_PDF_MAGIC):
                prefix.extend(chunk[: len(_PDF_MAGIC) - len(prefix)])
            digest.update(chunk)
    mime_type, ext = _infer_mime_and_ext(
        source_url=source_url, content_type=None, prefix=bytes(prefix), local_path=src
    )
    if mime_type == "application/pdf" and size <= _MIN_PDF_BYTES:
        raise OfficialFilingIngestError(
            "official_pdf_too_small",
            f"PDF payload too small ({size} bytes <= {_MIN_PDF_BYTES})",
        )
    staged = staging_dir / f"official_filing{ext}"
    shutil.copyfile(src, staged)
    return staged, digest.hexdigest(), size, mime_type, {
        "capture_method": "official_local_file_import",
        "source_url": source_url,
    }


def _stage_from_http(
    url: str,
    staging_dir: Path,
    *,
    budget: AcquisitionBudget,
    allow_loopback: bool,
    transport: httpx.BaseTransport | None = None,
) -> tuple[Path, str, int, str, dict[str, Any]]:
    budget.ensure_new_request()
    timeout = httpx.Timeout(budget.remaining_seconds)
    headers = {
        "User-Agent": _USER_AGENT,
        "Accept": "application/pdf,text/html,text/plain,*/*;q=0.8",
    }
    part_path = staging_dir / "official_download.part"
    digest = hashlib.sha256()
    prefix = bytearray()
    total_bytes = 0
    final_url = url
    status_code = 0
    content_type = ""
    etag: str | None = None
    last_modified: str | None = None
    try:
        with httpx.Client(
            follow_redirects=True,
            max_redirects=5,
            timeout=timeout,
            headers=headers,
            transport=transport,
        ) as client:
            with client.stream("GET", url) as response:
                status_code = response.status_code
                final_url = str(response.url)
                _validate_public_http_url(final_url, allow_loopback=allow_loopback)
                content_type = response.headers.get("content-type", "")
                etag = response.headers.get("etag")
                last_modified = response.headers.get("last-modified")
                if status_code < 200 or status_code >= 300:
                    raise OfficialFilingIngestError(
                        "upstream_http_error",
                        f"official filing URL returned HTTP {status_code}",
                    )
                declared_len = response.headers.get("content-length", "").strip()
                if declared_len.isdigit() and int(declared_len) > budget.remaining_response_bytes:
                    raise OfficialFilingIngestError(
                        "byte_budget_exceeded",
                        f"declared response size {declared_len} exceeds remaining budget {budget.remaining_response_bytes}",
                    )
                with part_path.open("wb") as out:
                    for chunk in response.iter_bytes(chunk_size=_CHUNK_BYTES):
                        if not chunk:
                            continue
                        total_bytes += len(chunk)
                        budget.consume_http_bytes(wire_bytes=len(chunk), response_bytes=len(chunk))
                        budget.ensure_deadline()
                        if len(prefix) < len(_PDF_MAGIC):
                            prefix.extend(chunk[: len(_PDF_MAGIC) - len(prefix)])
                        digest.update(chunk)
                        out.write(chunk)
                    out.flush()
                    os.fsync(out.fileno())
    except OfficialFilingIngestError:
        part_path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        part_path.unlink(missing_ok=True)
        raise OfficialFilingIngestError("official_download_failed", str(exc)) from exc

    if total_bytes <= 0:
        part_path.unlink(missing_ok=True)
        raise OfficialFilingIngestError("empty_response", "official filing URL returned 0 bytes")
    try:
        mime_type, ext = _infer_mime_and_ext(
            source_url=final_url, content_type=content_type, prefix=bytes(prefix)
        )
        if mime_type == "application/pdf" and total_bytes <= _MIN_PDF_BYTES:
            raise OfficialFilingIngestError(
                "official_pdf_too_small",
                f"PDF payload too small ({total_bytes} bytes <= {_MIN_PDF_BYTES})",
            )
    except OfficialFilingIngestError:
        part_path.unlink(missing_ok=True)
        raise
    staged = staging_dir / f"official_filing{ext}"
    part_path.replace(staged)
    receipt: dict[str, Any] = {
        "capture_method": "official_url_direct_ingest",
        "requested_url": url,
        "final_url": final_url,
        "http_status": status_code,
        "content_type": content_type,
        "byte_size": total_bytes,
    }
    if etag:
        receipt["etag"] = etag
    if last_modified:
        receipt["last_modified"] = last_modified
    return staged, digest.hexdigest(), total_bytes, mime_type, receipt


def ingest_official_filing(
    *,
    writer: CanonicalSourceWriter,
    request: OfficialFilingIngestRequest,
    limits: AcquisitionLimits | None = None,
    transport: httpx.BaseTransport | None = None,
) -> CanonicalImportResult:
    """Download/stage and commit one official IR or exchange filing into canonical raw."""
    doc_kind = request.document_kind.strip().lower()
    if doc_kind not in SOURCE_FACT_KINDS:
        raise OfficialFilingIngestError("unknown_document_kind", f"unsupported document_kind: {doc_kind!r}")
    entity = request.entity.strip()
    title = request.title.strip()
    if not entity or not title:
        raise OfficialFilingIngestError("invalid_request", "entity and title must be non-empty")

    source_url, host = _validate_public_http_url(
        request.source_url, allow_loopback=request.allow_loopback
    )
    filing_date = _canonical_optional_date(request.filing_date, "filing_date")
    as_of_date = (
        _canonical_optional_date(request.as_of_date, "as_of_date")
        or filing_date
        or datetime.now(timezone.utc).date().isoformat()
    )
    market = request.market.strip().upper() if request.market and request.market.strip() else None
    security_id = request.security_id.strip() if request.security_id and request.security_id.strip() else None
    publisher = (request.publisher.strip() if request.publisher and request.publisher.strip() else host)

    effective_limits = limits or AcquisitionLimits(
        max_response_bytes=_DEFAULT_MAX_BYTES,
        max_seconds=_DEFAULT_TIMEOUT_SECONDS,
        max_cost_usd="0",
    )
    ceiling = AcquisitionLimits(
        max_response_bytes=_DEFAULT_MAX_BYTES,
        max_seconds=_DEFAULT_TIMEOUT_SECONDS,
        max_cost_usd="0",
    )
    budget = ceiling.start_budget(
        effective_limits,
        default_seconds=_DEFAULT_TIMEOUT_SECONDS,
    )

    writer.staging_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="official-ingest-", dir=writer.staging_root) as tmp_dir:
        staging_dir = Path(tmp_dir)
        if request.local_file is not None:
            staged, sha256, byte_size, mime_type, capture_receipt = _stage_from_local_file(
                request.local_file,
                staging_dir,
                max_bytes=budget.max_response_bytes,
                source_url=source_url,
            )
        else:
            staged, sha256, byte_size, mime_type, capture_receipt = _stage_from_http(
                source_url,
                staging_dir,
                budget=budget,
                allow_loopback=request.allow_loopback,
                transport=transport,
            )

        retrieved_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        source_req = SourceRequest(
            entity=entity,
            market=market,
            security_id=security_id,
            document_kind=doc_kind,
            form_type=request.form_type.strip() if request.form_type and request.form_type.strip() else None,
            fiscal_year=request.fiscal_year,
            fiscal_period=request.fiscal_period.strip() if request.fiscal_period and request.fiscal_period.strip() else None,
            language=request.language.strip() if request.language and request.language.strip() else None,
            provider="official",
            provider_document_id=request.provider_document_id or sha256,
            as_of_date=as_of_date,
        )
        metadata: dict[str, Any] = {
            "entity": entity,
            "document_kind": doc_kind,
            "title": title,
            "source_url": source_url,
            "publisher": publisher,
            "provider": "official",
            "provider_document_id": request.provider_document_id or sha256,
        }
        if market is not None:
            metadata["market"] = market
        if security_id is not None:
            metadata["security_id"] = security_id
        if filing_date is not None:
            metadata["filing_date"] = filing_date
            metadata["published_date"] = filing_date
        if request.fiscal_year is not None:
            metadata["fiscal_year"] = request.fiscal_year
        if request.fiscal_period and request.fiscal_period.strip():
            metadata["fiscal_period"] = request.fiscal_period.strip()
        if request.language and request.language.strip():
            metadata["language"] = request.language.strip()
        if request.form_type and request.form_type.strip():
            metadata["form_type"] = request.form_type.strip()

        return writer.import_original_staged(
            request=source_req,
            metadata=metadata,
            staged_path=staged,
            content_sha256=sha256,
            byte_size=byte_size,
            mime_type=mime_type,
            retrieved_at=retrieved_at,
            capture_receipt={
                **capture_receipt,
                "schema_version": OFFICIAL_INGEST_SCHEMA_VERSION,
            },
            cleanup_staged=True,
        )


__all__ = [
    "OFFICIAL_INGEST_SCHEMA_VERSION",
    "OfficialFilingIngestError",
    "OfficialFilingIngestRequest",
    "ingest_official_filing",
]
