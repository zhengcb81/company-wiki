"""Deterministic decoding shared by HTML admission and normalization."""

from __future__ import annotations

import codecs
from email.message import Message
import re


_META_CHARSET_RE = re.compile(
    rb"""<meta[^>]+charset\s*=\s*["']?\s*([A-Za-z0-9_.:-]+)""",
    re.IGNORECASE,
)
_HTML_LANG_RE = re.compile(
    rb'''<html(?=[\s>])[^>]*?\s(?:xml:)?lang\s*=\s*["']?([A-Za-z0-9-]+)''',
    re.IGNORECASE,
)
_BOMS = (
    (b"\xef\xbb\xbf", "utf-8-sig"),
    (b"\xff\xfe\x00\x00", "utf-32-le"),
    (b"\x00\x00\xfe\xff", "utf-32-be"),
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
)
_FALLBACK_ENCODING = "windows-1252"
HTML_MIME_TYPES = frozenset({"text/html", "application/xhtml+xml"})


def html_content_type(mime_type: str, charset: str | None) -> str:
    """Supply the captured codec only to responsible HTML parser inputs."""
    if charset is not None and mime_type in HTML_MIME_TYPES:
        return f"{mime_type}; charset={charset}"
    return mime_type

def _text_codec(label: str) -> str | None:
    try:
        codec = codecs.lookup(label)
        # A nonempty HTML character tests the actual bytes/text codec API and
        # supplies the width and signature required by UTF-16 and UTF-32.
        if "<".encode(codec.name).decode(codec.name) == "<":
            return codec.name
    except (LookupError, ValueError):
        pass
    return None


def html_transport_charset(content_type: str | None) -> str | None:
    """Canonicalize a usable HTTP media charset without inventing a default."""
    if not content_type or "\r" in content_type or "\n" in content_type:
        return None
    mime = Message()
    mime["Content-Type"] = content_type
    if mime.get_content_type() not in HTML_MIME_TYPES:
        return None
    charset = mime.get_content_charset()
    return _text_codec(charset) if charset else None


def decode_html_bytes(
    data: bytes, *, content_type: str | None = None,
) -> tuple[str, str, str, bool]:
    """Decode HTML bytes with a deterministic, fully offline strategy.

    Returns ``(text, encoding_used, strategy, encoding_repaired)``.
    """
    if not isinstance(data, bytes):
        raise TypeError("HTML data must be bytes")
    if not data:
        return "", "utf-8", "empty_input", False
    for bom, encoding in _BOMS:
        if data.startswith(bom):
            try:
                return data.decode(encoding), encoding, "bom", False
            except UnicodeDecodeError:  # pragma: no cover - BOM implies validity
                break
    transport = html_transport_charset(content_type)
    if transport:
        try:
            return data.decode(transport), transport, "transport_charset", False
        except (LookupError, ValueError):
            pass
    declared = None
    match = _META_CHARSET_RE.search(data[:4096])
    if match:
        candidate = match.group(1).decode("ascii", "replace").strip().lower()
        if candidate:
            declared = candidate
    if declared and _text_codec(declared):
        try:
            return data.decode(declared), declared, "meta_charset", False
        except (LookupError, ValueError):
            pass
    try:
        return data.decode("utf-8"), "utf-8", "utf8_strict", False
    except UnicodeDecodeError:
        # Explicit Unicode or declared charset already won. Old HTML may
        # omit charset while declaring simplified Chinese as its language.
        # Restrict the inference to that signal; neutral and Western pages
        # retain the established fallback.
        language = _HTML_LANG_RE.search(data[:4096])
        if language:
            primary, *subtags = language[1].lower().split(b"-")
            if primary == b"zh" and b"hant" not in subtags and (
                b"hans" in subtags or b"cn" in subtags or b"sg" in subtags
            ):
                try:
                    return data.decode("gb18030"), "gb18030", "language_charset_hint", False
                except UnicodeDecodeError:
                    pass
        return (
            data.decode(_FALLBACK_ENCODING, "replace"),
            _FALLBACK_ENCODING,
            "fallback_repair",
            True,
        )
