"""One-parse exact replay for current and frozen normalization versions."""

from __future__ import annotations

from collections.abc import Mapping
import re

from company_wiki.source_contract.source_version import VerifiedContent

from ._source_input import _NormalizationSource, _SourceDigestMismatch
from .errors import ReplayError
from .limits import NormalizationLimits
from .local_ocr import LocalOCRError
from .normalize import _normalize_source
from .ocr_composition import OCR_LOCATOR_SCHEMA, adapter_identity, enrich_pptx
from .units import (
    PARSER_NAME, PPTX_LOCATOR_SCHEMA,
    PPTX_OCR_PARSER_VERSION, PPTX_PARSER_VERSION,
)


def _plain(value):
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def _parse(
    source: _NormalizationSource,
    *,
    mime_type,
    version,
    limits,
    ocr,
    ocr_limits,
    locators,
):
    if version == PPTX_OCR_PARSER_VERSION:
        if ocr is None:
            raise LocalOCRError("OCR_ADAPTER_REQUIRED")
        # Parse the already verified package once, then infer only selected media.
        pure = _normalize_source(
            source,
            mime_type=mime_type,
            parser_version=PPTX_PARSER_VERSION,
            limits=limits,
        )
        _, fingerprint = adapter_identity(ocr)
        assets = {
            (a.slide_number, a.shape_path, a.media_sha256)
            for a in pure.opaque_assets
            if a.asset_kind == "image"
            and a.original_bytes is not None
            and a.media_sha256 is not None
        }
        selected: set[tuple[int, str, str]] = set()
        for locator in locators:
            if not isinstance(locator, str):
                raise ReplayError("selected source locator must be text")
            if locator.startswith(OCR_LOCATOR_SCHEMA + "|"):
                match = re.fullmatch(
                    re.escape(OCR_LOCATOR_SCHEMA)
                    + r"\|s=([1-9][0-9]*)\|p=([0-9]+(?:\.[0-9]+)*)\|m=([0-9a-f]{64})\|ocr=([0-9a-f]{64})\|l=([0-9]+)\|b=(.+)",
                    locator,
                )
                if match is None or match.group(4) != fingerprint:
                    raise ReplayError("selected OCR locator/config identity is invalid")
                slide_raw, path_raw, media_raw = match.group(1), match.group(2), match.group(3)
                if slide_raw is None or path_raw is None or media_raw is None:
                    raise ReplayError("selected OCR locator/config identity is invalid")
                key = (int(slide_raw), path_raw, media_raw)
                if key not in assets:
                    raise ReplayError(
                        "selected OCR media/shape differs from verified package"
                    )
                selected.add(key)
            elif not locator.startswith(PPTX_LOCATOR_SCHEMA + "|") or not locator.endswith(
                "|ocr=" + fingerprint
            ):
                raise ReplayError("selected OCR parser locator/config is invalid")
        return enrich_pptx(
            pure,
            ocr=ocr,
            limits=limits,
            ocr_limits=ocr_limits,
            selected_images=frozenset(selected),
        )
    return _normalize_source(
        source,
        mime_type=mime_type,
        parser_version=version,
        limits=limits,
    )


def _verify_original_for_replay(
    original: bytes, *, source_id: str, source_sha256: str, limits: NormalizationLimits,
) -> _NormalizationSource:
    if not isinstance(original, bytes):
        raise ReplayError("source bytes do not match source_sha256")
    try:
        return _NormalizationSource.from_bytes(
            original, source_id=source_id, source_sha256=source_sha256, limits=limits,
        )
    except _SourceDigestMismatch as exc:
        raise ReplayError(str(exc)) from exc


def _index_units(units):
    index = {}
    for unit in units:
        locator = unit.metadata["source_locator"]
        if locator in index:
            raise ReplayError("ambiguous normalized source locator")
        index[locator] = unit
    return index


def replay_evidence_spans(
    original: bytes,
    *,
    source_id: str,
    source_sha256: str,
    mime_type: str,
    evidence_spans,
    limits: NormalizationLimits,
    ocr=None,
    ocr_limits=None,
) -> int:
    """Verify raw bytes and re-derive the selected spans and their locators."""
    spans = _checked_spans(evidence_spans, source_id)
    source = _verify_original_for_replay(
        original, source_id=source_id, source_sha256=source_sha256, limits=limits,
    )
    return _replay_spans(
        source, mime_type=mime_type, spans=spans, limits=limits, ocr=ocr, ocr_limits=ocr_limits,
    )


def replay_verified_evidence_spans(
    content: VerifiedContent,
    *,
    mime_type: str,
    evidence_spans,
    limits: NormalizationLimits,
    ocr=None,
    ocr_limits=None,
) -> int:
    """Replay selected spans against the source owner's already verified bytes.

    This proves the selected spans, not exhaustive OCR recall.
    """
    source = _NormalizationSource.from_verified(content, limits=limits)
    spans = _checked_spans(evidence_spans, source.source_id)
    return _replay_spans(
        source, mime_type=mime_type, spans=spans, limits=limits, ocr=ocr, ocr_limits=ocr_limits,
    )


def _checked_spans(evidence_spans, source_id):
    spans = tuple(evidence_spans)
    if not spans:
        raise ReplayError("replay requires at least one evidence span")
    version = spans[0].parser_version
    for span in spans:
        if not isinstance(span.structured_value, Mapping):
            raise ReplayError("selected span requires normalized source metadata")
        if (span.source_id, span.parser_name, span.parser_version) != (
            source_id,
            PARSER_NAME,
            version,
        ):
            raise ReplayError("mixed span source/parser identity")
    return spans


def _replay_spans(source, *, mime_type, spans, limits, ocr, ocr_limits):
    document = _parse(
        source,
        mime_type=mime_type,
        version=spans[0].parser_version,
        limits=limits,
        ocr=ocr,
        ocr_limits=ocr_limits,
        locators=[s.structured_value.get("source_locator") for s in spans],
    )
    return verify_parsed_evidence_spans(
        document.units, source_id=source.source_id, evidence_spans=spans
    )


def verify_parsed_evidence_spans(units, *, source_id, evidence_spans) -> int:
    """Prove selected normalized spans against this already parsed source.

    The caller owns verified bytes and parsing. This pure matching port is
    shared by initial selection and later original replay; it never opens,
    reparses, downloads or enriches a document.

    Parser quality is source-owned and cannot be removed. Selection may append
    conservative diagnostics from EvidenceSpan's existing quality vocabulary;
    these do not prove an extraction method or replace parser/media locators.
    """
    spans = tuple(evidence_spans)
    if not spans:
        raise ReplayError("replay requires at least one evidence span")
    index = _index_units(units)
    for span in spans:
        if not isinstance(span.structured_value, Mapping):
            raise ReplayError("selected span requires normalized source metadata")
        metadata = _plain(span.structured_value)
        candidate = index.get(metadata.get("source_locator"))
        if (
            candidate is None
            or (span.source_id, span.parser_name, span.parser_version)
            != (source_id, PARSER_NAME, candidate.parser_version)
            or candidate.source_id != source_id
            or candidate.parser_name != PARSER_NAME
            or span.raw_text != candidate.raw_text
            or span.coordinates != candidate.coordinates
            or not set(candidate.quality_flags).issubset(span.quality_flags)
        ):
            raise ReplayError(
                "selected span text/coordinates/quality differs from source"
            )
        if any(
            metadata.get(k) != _plain(v)
            for k, v in candidate.evidence_metadata().items()
        ):
            raise ReplayError("selected span source metadata differs")
        if (
            metadata.get("unit_kind") != candidate.unit_kind
            or metadata.get("source_role") != candidate.source_role
            or metadata.get("text_sha256") != candidate.text_sha256
        ):
            raise ReplayError("selected span role/text identity differs")
    return len(spans)


__all__ = [
    "replay_evidence_spans",
    "replay_verified_evidence_spans", "verify_parsed_evidence_spans",
]
