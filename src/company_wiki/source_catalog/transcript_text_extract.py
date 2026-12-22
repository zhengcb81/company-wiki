"""Deterministic untranslated transcript text and byte locator extraction."""

from __future__ import annotations

import codecs
import hashlib
import html
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

from company_wiki.document_normalization import HTML_MIME_TYPES, decode_html_bytes, html_content_type
from company_wiki.source_contract import VerifiedContent, source_id_for_sha256
from .transcript_json_extract import (
    JsonTranscriptError,
    json_transcript_rows,
    replay_json_transcript_fragment,
)


TRANSCRIPT_MATERIAL_SCHEMA = "transcript-material/2"
TRANSCRIPT_MATERIAL_EXTRACTOR = "transcript-original-text/1.0.0"
TRANSCRIPT_JSON_EXTRACTOR = "transcript-original-json/1.0.0"
TRANSCRIPT_HTML_EXTRACTOR = "transcript-original-html/1.0.0"
MAX_TRANSCRIPT_ORIGINAL_BYTES = 64 * 1024 * 1024
MAX_TRANSCRIPT_LINES = 200_000
TRANSCRIPT_MIME_TYPES = frozenset(
    {"text/html", "application/xhtml+xml", "text/plain", "application/json"}
)
_SHA = re.compile(r"^[0-9a-f]{64}$")


class TranscriptMaterialError(ValueError):
    """Original/derived text or locator mapping is not replayable."""


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _clean(text: str, *, html_entities: bool = False) -> str:
    return " ".join((html.unescape(text) if html_entities else text).split())


@dataclass(frozen=True)
class TranscriptTextLine:
    line_number: int
    source_byte_start: int
    source_byte_end: int
    text_sha256: str

    @property
    def source_locator(self) -> str:
        return f"byte:{self.source_byte_start}:{self.source_byte_end}"


@dataclass(frozen=True)
class TranscriptMaterial:
    schema_version: str
    original_source_id: str
    original_sha256: str
    original_mime_type: str
    original_byte_size: int
    text_sha256: str
    text_byte_size: int
    extractor_version: str
    lines: tuple[TranscriptTextLine, ...]
    text_utf8: str
    html_transport_charset: str | None = None

    def lineage_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "original_source_id": self.original_source_id,
            "original_sha256": self.original_sha256,
            "original_mime_type": self.original_mime_type,
            "original_byte_size": self.original_byte_size,
            "text_sha256": self.text_sha256,
            "text_byte_size": self.text_byte_size,
            "extractor_version": self.extractor_version,
            "line_count": len(self.lines),
        }

    def verify(self, original: bytes) -> None:
        verify_transcript_material(self, original)


def transcript_material_extractor(mime_type: str, html_transport_charset: str | None = None) -> str:
    if mime_type == "application/json":
        return TRANSCRIPT_JSON_EXTRACTOR
    if mime_type in HTML_MIME_TYPES and html_transport_charset is not None:
        return TRANSCRIPT_HTML_EXTRACTOR
    return TRANSCRIPT_MATERIAL_EXTRACTOR


def _html_source(original: bytes, mime_type: str, charset: str | None) -> tuple[str, str, str]:
    if charset is None:
        # Preserve the exact byte-only recipe of successful historical transcripts,
        # including UTF-8 BOM line positions. Other bytes had no published v1 material.
        try:
            return original.decode("utf-8"), "utf-8", "strict"
        except UnicodeDecodeError:
            pass
    text, encoding, strategy, repaired = decode_html_bytes(original, content_type=html_content_type(mime_type, charset))
    if strategy == "bom" and encoding.endswith(("-le", "-be")):
        # The explicit-endian codec exposes the signature as a character. Its
        # BOM-aware form consumes those actual bytes without emitting material.
        text = text.removeprefix("\ufeff")
        encoding = encoding.rsplit("-", 1)[0]
    return text, encoding, "replace" if repaired else "strict"


def _verify_identity(material: TranscriptMaterial) -> None:
    if material.schema_version != TRANSCRIPT_MATERIAL_SCHEMA:
        raise TranscriptMaterialError("unsupported material schema")
    expected_extractor = transcript_material_extractor(material.original_mime_type, material.html_transport_charset)
    if material.extractor_version != expected_extractor:
        raise TranscriptMaterialError("unsupported extractor version")
    if material.original_mime_type not in TRANSCRIPT_MIME_TYPES:
        raise TranscriptMaterialError("unsupported original MIME type")
    if material.original_source_id != source_id_for_sha256(material.original_sha256):
        raise TranscriptMaterialError("source ID does not match original")


def _verified_original(material: TranscriptMaterial, original: object) -> bytes:
    if not isinstance(original, bytes):
        raise TranscriptMaterialError("original bytes changed")
    if not original:
        raise TranscriptMaterialError("original bytes changed")
    if material.original_byte_size != len(original) or (
        material.original_sha256 != _sha(original)
    ):
        raise TranscriptMaterialError("original bytes changed")
    return original


def _encoded_text(material: TranscriptMaterial, original: bytes) -> bytes:
    try:
        if material.original_mime_type not in HTML_MIME_TYPES:
            original.decode("utf-8", errors="strict")
        body = material.text_utf8.encode("utf-8", errors="strict")
    except (UnicodeDecodeError, UnicodeEncodeError) as exc:
        raise TranscriptMaterialError(
            "source or derived text is not UTF-8"
        ) from exc
    if material.text_byte_size != len(body) or material.text_sha256 != _sha(body):
        raise TranscriptMaterialError("derived text bytes changed")
    if not material.text_utf8.endswith("\n") or "\r" in material.text_utf8:
        raise TranscriptMaterialError("derived text line endings are not canonical")
    return body


def _replayed_source_text(
    original: bytes, line: TranscriptTextLine, mime_type: str
) -> str:
    try:
        source_text = original[line.source_byte_start : line.source_byte_end].decode(
            "utf-8"
        )
    except UnicodeDecodeError as exc:
        raise TranscriptMaterialError(
            "source locator splits UTF-8 code point"
        ) from exc
    if mime_type == "application/json":
        try:
            return replay_json_transcript_fragment(source_text)
        except JsonTranscriptError as exc:
            raise TranscriptMaterialError("invalid JSON source locator") from exc
    return _clean(source_text)


def _verify_line(
    *,
    text: str,
    line: TranscriptTextLine,
    index: int,
    prior_end: int,
    original: bytes,
    mime_type: str,
    decoder: codecs.IncrementalDecoder | None = None,
) -> int:
    if line.line_number != index or not (
        0 <= line.source_byte_start < line.source_byte_end <= len(original)
    ):
        raise TranscriptMaterialError("invalid source byte locator")
    if line.source_byte_start < prior_end:
        raise TranscriptMaterialError("source byte locators overlap or go backward")
    if not _SHA.fullmatch(line.text_sha256) or line.text_sha256 != _sha(
        text.encode("utf-8")
    ):
        raise TranscriptMaterialError("derived line hash mismatch")
    if decoder is None:
        replayed = _replayed_source_text(original, line, mime_type)
    else:
        # Start in the original decoder state, including stateful escape sequences
        # in skipped tags. A sender may use multiple byte spellings of one glyph.
        try:
            decoder.decode(original[prior_end:line.source_byte_start])
            if decoder.getstate()[0]:
                raise TranscriptMaterialError("source locator splits an HTML character")
            fragment = decoder.decode(original[line.source_byte_start:line.source_byte_end],
                                      final=line.source_byte_end == len(original))
        except UnicodeDecodeError as exc:
            raise TranscriptMaterialError("source locator splits an HTML character") from exc
        if decoder.getstate()[0]:
            raise TranscriptMaterialError("source locator splits an HTML character")
        replayed = _clean(fragment, html_entities=True)
    if replayed != text:
        raise TranscriptMaterialError("derived line does not replay from original")
    return line.source_byte_end


def _verify_lines(
    material: TranscriptMaterial, original: bytes, html_codec: tuple[str, str] | None = None,
) -> None:
    decoder = codecs.getincrementaldecoder(html_codec[0])(html_codec[1]) if html_codec else None
    text_lines = material.text_utf8.splitlines()
    if not text_lines or len(text_lines) != len(material.lines):
        raise TranscriptMaterialError("derived line count changed")
    prior_end = 0
    for index, (text, line) in enumerate(
        zip(text_lines, material.lines, strict=True), start=1
    ):
        prior_end = _verify_line(
            text=text,
            line=line,
            index=index,
            prior_end=prior_end,
            original=original,
            mime_type=material.original_mime_type,
            decoder=decoder,
        )


def verify_transcript_material(
    material: TranscriptMaterial, original: bytes
) -> None:
    _verify_identity(material)
    checked = _verified_original(material, original)
    _encoded_text(material, checked)
    html_codec = None
    if material.original_mime_type in HTML_MIME_TYPES:
        _, encoding, errors = _html_source(checked, material.original_mime_type, material.html_transport_charset)
        html_codec = (encoding, errors)
    _verify_lines(material, checked, html_codec)


def _text_lines(
    rows: list[tuple[str, int, int]]
) -> tuple[TranscriptTextLine, ...]:
    return tuple(
        TranscriptTextLine(index, start, end, _sha(text.encode("utf-8")))
        for index, (text, start, end) in enumerate(rows, start=1)
    )


def _material(
    original: bytes, mime_type: str, rows: list[tuple[str, int, int]], *,
    max_lines: int, original_sha256: str | None = None,
    html_transport_charset: str | None = None, html_codec: tuple[str, str] | None = None,
) -> TranscriptMaterial:
    if not rows or len(rows) > max_lines:
        raise TranscriptMaterialError("transcript has no text or exceeds line limit")
    text_utf8 = "\n".join(text for text, _, _ in rows) + "\n"
    original_sha = _sha(original) if original_sha256 is None else original_sha256
    body = text_utf8.encode("utf-8")
    material = TranscriptMaterial(
        schema_version=TRANSCRIPT_MATERIAL_SCHEMA,
        original_source_id=source_id_for_sha256(original_sha),
        original_sha256=original_sha,
        original_mime_type=mime_type,
        original_byte_size=len(original),
        text_sha256=_sha(body),
        text_byte_size=len(body),
        extractor_version=transcript_material_extractor(mime_type, html_transport_charset),
        html_transport_charset=html_transport_charset,
        lines=_text_lines(rows),
        text_utf8=text_utf8,
    )
    _verify_identity(material)
    _encoded_text(material, original)
    _verify_lines(material, original, html_codec)
    return material


class _HTMLTextLines(HTMLParser):
    def __init__(self, source: str, original: bytes, *, encoding: str, errors: str, max_lines: int):
        super().__init__(convert_charrefs=True)
        self.source = source
        self.original = original
        self.decoder = codecs.getincrementaldecoder(encoding)(errors)
        self.max_lines = max_lines
        self.line_starts = [0]
        for match in re.finditer("\n", source):
            self.line_starts.append(match.end())
        self.rows: list[tuple[str, int, int]] = []
        self.skip_depth = 0
        self._last_char_offset = 0
        self._last_byte_offset = 0

    def _char_offset(self, line: int, col: int) -> int:
        if line < 1 or line > len(self.line_starts):
            raise TranscriptMaterialError("HTML parser source position invalid")
        return self.line_starts[line - 1] + col

    def _byte_offset(self, char_offset: int) -> int:
        if char_offset < self._last_char_offset or char_offset > len(self.source):
            raise TranscriptMaterialError("HTML parser source offsets went backward")
        while self._last_char_offset < char_offset:
            remaining = char_offset - self._last_char_offset
            step = min(remaining, 8192, len(self.original) - self._last_byte_offset)
            state = self.decoder.getstate()
            while step:
                end = self._last_byte_offset + step
                decoded = self.decoder.decode(self.original[self._last_byte_offset:end],
                                              final=end == len(self.original))
                if len(decoded) <= remaining:
                    break
                # Some stateful codecs release several characters together.
                self.decoder.setstate(state)
                step //= 2
            if not step or not self.source.startswith(decoded, self._last_char_offset):
                raise TranscriptMaterialError("HTML character boundary has no exact original byte locator")
            self._last_byte_offset = end
            self._last_char_offset += len(decoded)
        return self._last_byte_offset - len(self.decoder.getstate()[0])

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if tag in {"script", "style", "noscript"}:
            self.skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self.skip_depth:
            self.skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self.skip_depth:
            return
        line, col = self.getpos()
        start = self._char_offset(line, col)
        end = self.source.find("<", start)
        # HTMLParser also emits a literal less-than sign as a data event.
        # Use its actual source span when this event begins at the delimiter.
        if end == start and self.source.startswith(data, start):
            end = start + len(data)
        if end < 0:
            end = len(self.source)
        raw = self.source[start:end]
        if html.unescape(raw) != data:
            raise TranscriptMaterialError("HTML data cannot be mapped to original")
        cleaned = _clean(raw, html_entities=True)
        if not cleaned:
            return
        self.rows.append(
            (cleaned, self._byte_offset(start), self._byte_offset(end))
        )
        if len(self.rows) > self.max_lines:
            raise TranscriptMaterialError("transcript exceeds line limit")


def _plain_rows(original: bytes) -> list[tuple[str, int, int]]:
    rows: list[tuple[str, int, int]] = []
    offset = 0
    for raw_line in original.splitlines(keepends=True):
        content = raw_line.rstrip(b"\r\n")
        text = _clean(content.decode("utf-8"))
        if text:
            rows.append((text, offset, offset + len(content)))
        offset += len(raw_line)
    return rows


def extract_transcript_material(
    original: bytes | VerifiedContent, *, mime_type: str, max_original_bytes: int | None = None,
    max_lines: int | None = None, html_transport_charset: str | None = None,
) -> TranscriptMaterial:
    """Derive untranslated UTF-8 lines with exact original byte locators."""
    if max_original_bytes is not None and (type(max_original_bytes) is not int or max_original_bytes <= 0):
        raise TranscriptMaterialError("invalid original byte allocation")
    limit = MAX_TRANSCRIPT_LINES if max_lines is None else max_lines
    if type(limit) is not int or limit <= 0:
        raise TranscriptMaterialError("invalid transcript line allocation")
    known_sha = None
    if isinstance(original, VerifiedContent):
        verified = original.verified_observation()
        known_sha, original = verified.content_sha256, verified.data
    if not isinstance(original, bytes) or not original or (
        max_original_bytes is not None and len(original) > max_original_bytes
    ):
        raise TranscriptMaterialError("original must be non-empty bounded bytes")
    if mime_type in HTML_MIME_TYPES:
        source, encoding, errors = _html_source(original, mime_type, html_transport_charset)
        parser = _HTMLTextLines(source, original, encoding=encoding, errors=errors, max_lines=limit)
        parser.feed(source)
        parser.close()
        return _material(original, mime_type, parser.rows, max_lines=limit, original_sha256=known_sha,
                         html_transport_charset=html_transport_charset, html_codec=(encoding, errors))
    try:
        source = original.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise TranscriptMaterialError("original is not strict UTF-8") from exc
    if mime_type == "text/plain":
        return _material(original, mime_type, _plain_rows(original), max_lines=limit, original_sha256=known_sha)
    if mime_type == "application/json":
        try:
            rows = json_transcript_rows(source, max_lines=limit)
            return _material(original, mime_type, rows, max_lines=limit, original_sha256=known_sha)
        except JsonTranscriptError as exc:
            raise TranscriptMaterialError(str(exc)) from exc
    raise TranscriptMaterialError("unsupported original MIME type")

def extract_verified_json_view(content: VerifiedContent, *, selected_index: int) -> TranscriptMaterial:
    """Derive one record from the already SHA-verified original and keep exact locators."""
    try:
        rows = json_transcript_rows(content.data.decode("utf-8", errors="strict"),
                                    max_lines=content.byte_size, selected_index=selected_index)
    except (JsonTranscriptError, UnicodeDecodeError) as exc:
        raise TranscriptMaterialError("could not replay selected transcript record") from exc
    return _material(content.data, "application/json", rows, max_lines=content.byte_size,
                     original_sha256=content.content_sha256)

__all__ = [
    'TRANSCRIPT_JSON_EXTRACTOR',
    'TRANSCRIPT_MATERIAL_EXTRACTOR',
    'TRANSCRIPT_MIME_TYPES',
    'TranscriptMaterial',
    'TranscriptMaterialError',
    'TranscriptTextLine',
    'extract_transcript_material',
    'transcript_material_extractor',
]
