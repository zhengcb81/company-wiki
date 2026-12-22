"""PDF reading implementation boundary: one owner for read, identity and replay."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
import math
import time
from typing import Any, Protocol

from company_wiki.source_contract import EvidenceSpan
from company_wiki.source_contract.source_version import VerifiedContent

import company_wiki.source_catalog.narrative_evidence as native
from .narrative_document import NarrativeEvidencePackage, NarrativeParseResult


class PdfReadingError(RuntimeError):
    """A failure reported by the PDF reading implementation."""


@dataclass(frozen=True)
class PdfReadingRequest:
    source_id: str
    source_sha256: str
    language: str
    title: str = ""
    document_kind: str = "unknown"


class PdfBytesParser(Protocol):
    def __call__(
        self,
        data: bytes,
        *,
        source_id: str,
        source_sha256: str,
        language: str = "zh",
        full_table_scan: bool = False,
        selector_version: str | None = None,
        work_budget: Any | None = None,
        layout_max_seconds: float = 15,
    ) -> NarrativeParseResult: ...


class PdfReadingBackend(Protocol):
    def describe_recipe(self) -> Mapping[str, Any]: ...
    def read(
        self,
        data: bytes,
        request: PdfReadingRequest,
        *,
        selector_version: str,
        work_budget: Any | None = None,
        full_table_scan: bool = False,
        deadline: float | None = None,
    ) -> NarrativeParseResult: ...
    def verify_material(
        self, parsed: NarrativeParseResult, evidence_spans: Sequence[EvidenceSpan]
    ) -> None: ...
    def replay(
        self,
        data: bytes,
        *,
        source_id: str,
        source_sha256: str,
        evidence_spans: Sequence[EvidenceSpan],
        language: str,
    ) -> tuple[tuple[str, ...], tuple[str, ...]]: ...


class NativePdfBackend:
    """Canonical native text/locator contract, including compatible test ports."""

    def __init__(
        self,
        *,
        parser: PdfBytesParser | None = None,
        replayer: Callable[..., Any] | None = None,
    ) -> None:
        self._parser = parser
        self._replayer = replayer

    def describe_recipe(self) -> Mapping[str, Any]:
        try:
            runtime_version = version("pymupdf")
        except PackageNotFoundError as exc:
            raise PdfReadingError("PDF_DEPENDENCY_UNAVAILABLE: pymupdf") from exc
        return {
            "format": "pdf",
            "parser_name": native.NARRATIVE_PARSER_NAME,
            "parser_version": native.NARRATIVE_PARSER_VERSION,
            "reader_recipe": "native-pdf/2",
            "runtime": {"pymupdf": runtime_version},
        }

    def read(
        self,
        data: bytes | VerifiedContent,
        request: PdfReadingRequest,
        *,
        selector_version: str,
        work_budget: Any | None = None,
        full_table_scan: bool = False,
        deadline: float | None = None,
    ) -> NarrativeParseResult:
        arguments: dict[str, Any] = {
            "source_id": request.source_id,
            "source_sha256": request.source_sha256,
            "language": request.language,
            "full_table_scan": full_table_scan,
        }
        if selector_version == "0.9.0":
            arguments.update(
                selector_version=selector_version,
                work_budget=work_budget,
                layout_max_seconds=(
                    15 if deadline is None else min(15, _remaining_seconds(deadline))
                ),
            )
        if self._parser is None and isinstance(data, VerifiedContent):
            return native.parse_pdf_verified(data, **arguments)
        raw_bytes = data.data if isinstance(data, VerifiedContent) else data
        parser = self._parser or native.parse_pdf_bytes
        return parser(raw_bytes, **arguments)

    def verify_material(
        self, parsed: NarrativeParseResult, evidence_spans: Sequence[EvidenceSpan]
    ) -> None:
        verified, failed = native.verify_replayed_pdf_spans(evidence_spans, parsed.units)
        if failed or len(verified) != len(evidence_spans):
            raise ValueError("selected evidence differs from parsed PDF material")

    def replay(
        self,
        data: bytes,
        *,
        source_id: str,
        source_sha256: str,
        evidence_spans: Sequence[EvidenceSpan],
        language: str,
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        replayer = self._replayer or native.verify_pdf_evidence_spans_bytes
        return replayer(
            data,
            source_id=source_id,
            source_sha256=source_sha256,
            evidence_spans=evidence_spans,
            language=language,
        )

    def replay_verified(
        self,
        content: VerifiedContent,
        *,
        evidence_spans: Sequence[EvidenceSpan],
        language: str,
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        if self._replayer is not None:
            return self.replay(
                content.data,
                source_id=content.source_id,
                source_sha256=content.content_sha256,
                evidence_spans=evidence_spans,
                language=language,
            )
        return native.verify_pdf_evidence_spans_verified(
            content, evidence_spans=evidence_spans, language=language
        )


class PdfReading:
    """One implementation set shared by reading, publication and replay."""

    def __init__(
        self,
        backend: PdfReadingBackend | None = None,
        *,
        parser: PdfBytesParser | None = None,
        replayer: Callable[..., Any] | None = None,
        deadline: float | None = None,
    ) -> None:
        if backend is not None and (parser is not None or replayer is not None):
            raise ValueError("provide a complete backend or native-compatible callbacks")
        self._native_backend: NativePdfBackend | None = None
        if backend is None:
            self._native_backend = NativePdfBackend(parser=parser, replayer=replayer)
            backend = self._native_backend
        self._backend = backend
        self._deadline = _valid_deadline(deadline)

    def describe_recipe(self) -> dict[str, Any]:
        descriptor = dict(self._backend.describe_recipe())
        if any(
            not isinstance(descriptor.get(key), str) or not descriptor[key].strip()
            for key in ("parser_name", "parser_version")
        ):
            raise ValueError("PDF reading producer descriptor is invalid")
        return descriptor

    def parser_identity(self) -> tuple[str, str]:
        if self._native_backend is not None:
            return native.NARRATIVE_PARSER_NAME, native.NARRATIVE_PARSER_VERSION
        descriptor = self.describe_recipe()
        return str(descriptor["parser_name"]), str(descriptor["parser_version"])

    def read(
        self,
        data: bytes | VerifiedContent,
        request: PdfReadingRequest,
        *,
        selector_version: str,
        work_budget: Any | None = None,
        deadline: float | None = None,
    ) -> NarrativeParseResult:
        return self._read(
            data,
            request,
            selector_version=selector_version,
            work_budget=work_budget,
            full_table_scan=False,
            deadline=deadline,
        )

    def _read(
        self,
        data: bytes | VerifiedContent,
        request: PdfReadingRequest,
        *,
        selector_version: str,
        work_budget: Any | None,
        full_table_scan: bool,
        deadline: float | None = None,
    ) -> NarrativeParseResult:
        bounds = [v for v in (self._deadline, _valid_deadline(deadline)) if v is not None]
        effective_deadline = min(bounds) if bounds else None
        _remaining_seconds(effective_deadline)
        if self._native_backend is not None:
            parsed = self._native_backend.read(
                data,
                request,
                selector_version=selector_version,
                work_budget=work_budget,
                full_table_scan=full_table_scan,
                deadline=effective_deadline,
            )
        else:
            raw_bytes = data.data if isinstance(data, VerifiedContent) else data
            parsed = self._backend.read(
                raw_bytes,
                request,
                selector_version=selector_version,
                work_budget=work_budget,
                full_table_scan=full_table_scan,
                deadline=effective_deadline,
            )
        _remaining_seconds(effective_deadline)
        identity = self.parser_identity()
        if (
            parsed.source_id != request.source_id
            or parsed.source_sha256 != request.source_sha256
            or any(
                unit.source_id != request.source_id
                or (unit.parser_name, unit.parser_version) != identity
                for unit in parsed.units
            )
        ):
            raise ValueError("PDF reader returned a different source or producer")
        return parsed

    def select(
        self,
        data: bytes | VerifiedContent,
        request: PdfReadingRequest,
        *,
        selector: Any,
        work_budget: Any | None,
        checkpoint: Callable[[], Any],
        deadline: float | None = None,
    ) -> tuple[NarrativeParseResult, NarrativeEvidencePackage]:
        checkpoint()
        parsed = self._parse_for_selection(
            data,
            request,
            selector_version=selector.selector_version,
            work_budget=work_budget,
            deadline=deadline,
        )
        checkpoint()
        package = selector(
            parsed,
            title=request.title or "untitled",
            existing_kind=request.document_kind,
            work_budget=work_budget,
        )
        return parsed, package

    def _parse_for_selection(
        self,
        data: bytes | VerifiedContent,
        request: PdfReadingRequest,
        *,
        selector_version: str,
        work_budget: Any | None,
        deadline: float | None,
    ) -> NarrativeParseResult:
        try:
            return self.read(
                data,
                request,
                selector_version=selector_version,
                work_budget=work_budget,
                deadline=deadline,
            )
        except PdfReadingError:
            raise
        except (RuntimeError, ValueError) as exc:
            raise PdfReadingError("verified PDF cannot be parsed completely") from exc

    def verify_material(
        self, parsed: NarrativeParseResult, evidence_spans: Sequence[EvidenceSpan]
    ) -> None:
        self._backend.verify_material(parsed, evidence_spans)

    def replay(
        self,
        data: bytes,
        *,
        source_id: str,
        source_sha256: str,
        evidence_spans: Sequence[EvidenceSpan],
        language: str,
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        return self._backend.replay(
            data,
            source_id=source_id,
            source_sha256=source_sha256,
            evidence_spans=evidence_spans,
            language=language,
        )

    def replay_verified(
        self,
        content: VerifiedContent,
        *,
        evidence_spans: Sequence[EvidenceSpan],
        language: str,
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        if self._native_backend is not None:
            return self._native_backend.replay_verified(
                content, evidence_spans=evidence_spans, language=language
            )
        return self._backend.replay(
            content.data,
            source_id=content.source_id,
            source_sha256=content.content_sha256,
            evidence_spans=evidence_spans,
            language=language,
        )


def _valid_deadline(value: float | None) -> float | None:
    if value is not None and (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
    ):
        raise ValueError("PDF reading deadline must be finite")
    return value


def _remaining_seconds(deadline: float | None) -> float:
    remaining = math.inf if deadline is None else deadline - time.monotonic()
    if remaining <= 0:
        raise PdfReadingError("PDF_READING_DEADLINE: absolute task deadline exceeded")
    return remaining


__all__ = [
    "PdfBytesParser",
    "PdfReading",
    "PdfReadingError",
    "PdfReadingRequest",
]
