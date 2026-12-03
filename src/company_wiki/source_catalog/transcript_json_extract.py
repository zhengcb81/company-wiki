"""Decode one provider JSON transcript while retaining encoded byte spans."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any


_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
_TOKEN = re.compile(r'\\(?:u[0-9a-fA-F]{4}|["\\/bfnrt])|[^\\]')
_BREAKS = frozenset('\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029')


class JsonTranscriptError(ValueError):
    """Provider JSON has no unambiguous, replayable transcript content."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise JsonTranscriptError('duplicate JSON key')
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise JsonTranscriptError(f'invalid JSON constant: {value}')


def replay_json_transcript_fragment(encoded: str) -> str:
    """Replay an encoded string-body span (the enclosing quotes are omitted)."""
    try:
        text = json.loads('"' + encoded + '"')
        text.encode('utf-8', errors='strict')
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise JsonTranscriptError('invalid JSON transcript string') from exc
    return ' '.join(text.split())


def _record_content(source: str, selected_index: int | None) -> str:
    try:
        payload = json.loads(source, object_pairs_hook=_unique_object,
                             parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        raise JsonTranscriptError('invalid provider JSON') from exc
    if selected_index is not None:
        if (not isinstance(payload, list) or type(selected_index) is not int
                or not 0 <= selected_index < len(payload)):
            raise JsonTranscriptError('invalid transcript record location')
        payload = payload[selected_index]
    elif isinstance(payload, list) and len(payload) == 1:
        payload = payload[0]
    if not isinstance(payload, dict) or not isinstance(payload.get('content'), str):
        raise JsonTranscriptError('expected exactly one transcript record')
    content: str = payload['content']
    return content


def _next_json_token(source: str, index: int) -> int:
    while index < len(source) and source[index] in ' \t\r\n':
        index += 1
    return index


def _content_span(source: str, selected_index: int | None) -> tuple[int, int]:
    content = _record_content(source, selected_index)
    # The whole document and the unique record were validated above. Walk only
    # that object's direct fields; similarly named nested metadata is not a
    # candidate transcript and cannot change the original-byte offset.
    decoder = json.JSONDecoder()
    opening = _next_json_token(source, 0)
    if source[opening] == '[':
        opening = _next_json_token(source, opening + 1)
        for _ in range(selected_index or 0):
            _, end = decoder.raw_decode(source, opening)
            comma = _next_json_token(source, end)
            opening = _next_json_token(source, comma + 1)
    field = _next_json_token(source, opening + 1)
    while source[field] != '}':
        key, key_end = decoder.raw_decode(source, field)
        colon = _next_json_token(source, key_end)
        value = _next_json_token(source, colon + 1)
        if key == 'content':
            encoded = _STRING.match(source, value)
            if encoded is not None and decoder.decode(encoded.group()) == content:
                return encoded.start() + 1, encoded.end() - 1
            break
        _, value_end = decoder.raw_decode(source, value)
        delimiter = _next_json_token(source, value_end)
        field = _next_json_token(source, delimiter + 1) if source[delimiter] == ',' else delimiter
    raise JsonTranscriptError('transcript content is not the selected record')


def _is_break(token: str) -> bool:
    if token.startswith('\\u'):
        return chr(int(token[2:], 16)) in _BREAKS
    return token in _BREAKS or token in {'\\n', '\\r', '\\f'}


def _line_spans(source: str, start: int, end: int) -> Iterator[tuple[int, int]]:
    prior = start
    for token in _TOKEN.finditer(source, start, end):
        if _is_break(token.group()):
            yield prior, token.start()
            prior = token.end()
    yield prior, end


def json_transcript_rows(
    source: str, *, max_lines: int, selected_index: int | None = None,
) -> list[tuple[str, int, int]]:
    """Return untranslated lines with offsets into the exact UTF-8 JSON bytes."""
    start, end = _content_span(source, selected_index)
    rows: list[tuple[str, int, int]] = []
    cursor_char = 0
    cursor_byte = 0
    for row_start, row_end in _line_spans(source, start, end):
        cursor_byte += len(source[cursor_char:row_start].encode('utf-8'))
        byte_start = cursor_byte
        encoded = source[row_start:row_end]
        cursor_byte += len(encoded.encode('utf-8'))
        cursor_char = row_end
        text = replay_json_transcript_fragment(encoded)
        if text:
            if len(rows) >= max_lines:
                raise JsonTranscriptError('transcript exceeds line limit')
            rows.append((text, byte_start, cursor_byte))
    return rows
