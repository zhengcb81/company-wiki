"""Extract a bounded text sample from source bytes for language classification."""

from __future__ import annotations

from company_wiki.document_normalization import HTML_MIME_TYPES, html_transport_charset
from company_wiki.source_contract import SourceReadError, SourceRef
from company_wiki.document_model import (
    NarrativeLanguageError as NarrativeLanguageError,
    detect_narrative_text_language as detect_narrative_text_language,
    narrative_language_family as narrative_language_family,
)


_SUPPORTED_TEXT_MIME_TYPES = {
    "text/plain",
    "text/html",
    "application/xhtml+xml",
    "application/json",
}
_MAX_TEXT_SAMPLE_BYTES = 256 * 1024
_MAX_SAMPLE_CHARS = 100_000


def source_html_transport_charset(reader, ref: SourceRef) -> str | None:
    """Read the exact original owner's optional HTTP observation for narrative work."""
    describe = getattr(reader, "describe_processing_version", None)
    if ref.mime_type not in HTML_MIME_TYPES or not callable(describe):
        return None
    try:
        return describe(ref).html_transport_charset
    except SourceReadError as exc:
        if exc.reason != "source_manifest_unavailable":
            raise
        return None


def _decode_sample(data: bytes) -> str:
    sample = data[:_MAX_TEXT_SAMPLE_BYTES]
    # A byte cap can end in the middle of a UTF-8 character. Trim only that
    # incomplete tail; invalid bytes earlier in the sample remain a hard error.
    for trailing in range(4):
        candidate = sample[: len(sample) - trailing] if trailing else sample
        try:
            return candidate.decode("utf-8-sig", errors="strict")[:_MAX_SAMPLE_CHARS]
        except UnicodeDecodeError as exc:
            if exc.end != len(candidate) or trailing == 3:
                raise NarrativeLanguageError("SOURCE_LANGUAGE_TEXT_INVALID") from exc
    raise NarrativeLanguageError("SOURCE_LANGUAGE_TEXT_INVALID")


def _text_for_mime(data: bytes, mime_type: str, *, normalization=None, source_class=None) -> str:
    charset = html_transport_charset(mime_type)
    if charset is not None and source_class == "transcript":
        mime_type = mime_type.partition(";")[0]
    if (charset is not None and source_class != "transcript") or mime_type in {
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }:
        # Classification needs a reliable body sample, not complete document
        # coverage. The normalization owner preserves missing-header/image
        # diagnostics separately; duplicating its parser/error policy here
        # made default and composed calls disagree on the exact same bytes.
        if normalization is None:
            from .narrative_normalization import NarrativeNormalization
            normalization = NarrativeNormalization()
        try:
            return normalization.sample_text(data, mime_type)
        except NarrativeLanguageError:
            raise
        except (RuntimeError, ValueError) as exc:
            raise NarrativeLanguageError("SOURCE_LANGUAGE_TEXT_EXTRACTION_FAILED") from exc
    if mime_type == "application/pdf":
        from company_wiki.parser_adapters import NativePdfError, read_native_pdf_prefix

        try:
            return "\n".join(read_native_pdf_prefix(
                data, max_pages=5, max_chars_per_page=_MAX_SAMPLE_CHARS,
                checkpoint=lambda: None,
            ))[:_MAX_SAMPLE_CHARS]
        except ImportError as original_error:
            raise NarrativeLanguageError("SOURCE_LANGUAGE_PDF_UNAVAILABLE") from original_error
        except NativePdfError as exc:
            raise NarrativeLanguageError("SOURCE_LANGUAGE_PDF_INVALID") from exc

    if mime_type not in _SUPPORTED_TEXT_MIME_TYPES:
        raise NarrativeLanguageError("SOURCE_LANGUAGE_UNSUPPORTED_MIME")
    if mime_type == "text/plain":
        return _decode_sample(data)

    # HTML and JSON transcript sources already have a bounded, untranslated
    # extractor. Reuse it so tags and JSON structure do not skew script counts.
    from .transcript_text_extract import (
        TranscriptMaterialError,
        extract_transcript_material,
    )

    try:
        material = extract_transcript_material(data, mime_type=mime_type, html_transport_charset=charset)
    except TranscriptMaterialError as exc:
        detail = str(exc).lower()
        code = (
            "SOURCE_LANGUAGE_TEXT_INVALID"
            if "utf-8" in detail or "utf8" in detail
            else "SOURCE_LANGUAGE_TEXT_EXTRACTION_FAILED"
        )
        raise NarrativeLanguageError(code) from exc
    return material.text_utf8[:_MAX_SAMPLE_CHARS]


def detect_narrative_language(data: bytes, mime_type: str, *, normalization=None, source_class=None) -> str:
    """Return ``zh``, ``en``, or ``mixed``; never guess from entity or market."""
    if not isinstance(data, bytes) or not data:
        raise NarrativeLanguageError("SOURCE_LANGUAGE_TEXT_INVALID")
    return detect_narrative_text_language(_text_for_mime(data, mime_type, normalization=normalization, source_class=source_class))


__all__ = [
    'NarrativeLanguageError',
    'detect_narrative_language',
    'source_html_transport_charset',
    'narrative_language_family',
    'detect_narrative_text_language',
]
