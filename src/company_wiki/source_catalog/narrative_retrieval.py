"""Ephemeral retrieval over selected narrative evidence packages.

This module does not scan full source documents, read or write the catalog, or
persist an inverted index. Results retain the evidence IDs and raw locators so
callers can resolve them through the existing source query contract.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import math
import unicodedata
from typing import Any, Mapping, Sequence


NARRATIVE_EVIDENCE_BUNDLE_SCHEMA_VERSION = "narrative-evidence-selection-bundle/0.2.0"
SUMMARY_INPUT_SCHEMA_VERSION = "narrative-summary-input/0.2.0"
_VISIBLE_SELECTION_STATUSES = frozenset({"selected", "partial", "needs_review"})
_KNOWN_SELECTION_STATUSES = _VISIBLE_SELECTION_STATUSES | frozenset(
    {"skipped_no_narrative", "blocked"}
)
_CJK_RANGES = (
    (0x4E00, 0x9FFF),
    (0x3400, 0x4DBF),
    (0x20000, 0x2A6DF),
    (0x2A700, 0x2B73F),
    (0x2B740, 0x2B81F),
    (0xF900, 0xFAFF),
)
_MAX_SNIPPET_CHARS = 360


class NarrativeEvidenceSearchError(ValueError):
    """Raised when a selected-evidence bundle violates its read contract."""


@dataclass(frozen=True)
class NarrativeEvidenceHit:
    source_id: str
    source_sha256: str
    document_kind: str
    selection_status: str
    coverage_complete: bool
    evidence_group_id: str
    evidence_ids: tuple[str, ...]
    locators: tuple[str, ...]
    snippet: str
    score: float
    matched_terms: tuple[str, ...]
    phrase_match: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "source_sha256": self.source_sha256,
            "document_kind": self.document_kind,
            "selection_status": self.selection_status,
            "coverage_complete": self.coverage_complete,
            "evidence_group_id": self.evidence_group_id,
            "evidence_ids": list(self.evidence_ids),
            "locators": list(self.locators),
            "snippet": self.snippet,
            "score": self.score,
            "matched_terms": list(self.matched_terms),
            "phrase_match": self.phrase_match,
        }


@dataclass(frozen=True)
class _EvidenceGroup:
    source_id: str
    source_sha256: str
    document_kind: str
    selection_status: str
    coverage_complete: bool
    evidence_group_id: str
    evidence_ids: tuple[str, ...]
    locators: tuple[str, ...]
    text: str
    normalized_text: str
    term_frequency: Counter[str]


class NarrativeEvidenceSearch:
    """Build a query-local BM25 index from a selected-evidence bundle in memory.

    Only `summary_scope=selected_evidence_only` packages are accepted. Search
    returns selected evidence groups, never full-document text or summary
    claims. A search result is not source authorization: callers must resolve
    it against a caller-authorized raw path before presenting source text.
    """

    def __init__(self, bundle: Mapping[str, Any]):
        if not isinstance(bundle, Mapping):
            raise TypeError("bundle must be a mapping")
        if bundle.get("schema_version") != NARRATIVE_EVIDENCE_BUNDLE_SCHEMA_VERSION:
            raise NarrativeEvidenceSearchError("unsupported evidence bundle schema")
        records = bundle.get("sources")
        if not isinstance(records, list):
            raise NarrativeEvidenceSearchError("bundle sources must be a list")

        groups: list[_EvidenceGroup] = []
        for record in records:
            groups.extend(self._groups_for_record(record))
        self._groups = tuple(groups)
        self._document_frequency: Counter[str] = Counter()
        for group in self._groups:
            self._document_frequency.update(group.term_frequency.keys())
        self._average_length = (
            sum(sum(group.term_frequency.values()) for group in self._groups)
            / len(self._groups)
            if self._groups
            else 0.0
        )

    @staticmethod
    def _groups_for_record(record: Any) -> list[_EvidenceGroup]:
        if not isinstance(record, Mapping):
            raise NarrativeEvidenceSearchError("each source record must be an object")
        status = record.get("selection_status")
        if not isinstance(status, str) or status not in _KNOWN_SELECTION_STATUSES:
            raise NarrativeEvidenceSearchError("unknown selection status")
        if status not in _VISIBLE_SELECTION_STATUSES:
            return []
        coverage_complete = record.get("coverage_complete")
        if not isinstance(coverage_complete, bool):
            raise NarrativeEvidenceSearchError("coverage_complete must be boolean")
        summary_input = record.get("summary_input")
        if not isinstance(summary_input, Mapping):
            raise NarrativeEvidenceSearchError("source record lacks summary_input")
        if summary_input.get("schema_version") != SUMMARY_INPUT_SCHEMA_VERSION:
            raise NarrativeEvidenceSearchError("unsupported summary input schema")
        if summary_input.get("summary_scope") != "selected_evidence_only":
            raise NarrativeEvidenceSearchError("only selected evidence may be indexed")

        source_id = _required_string(summary_input, "source_id")
        source_sha256 = _required_string(summary_input, "source_sha256")
        document_kind = _required_string(summary_input, "document_kind")
        evidence_rows = summary_input.get("evidence")
        if not isinstance(evidence_rows, list):
            raise NarrativeEvidenceSearchError("summary evidence must be a list")

        output: list[_EvidenceGroup] = []
        for entry in evidence_rows:
            if not isinstance(entry, Mapping):
                raise NarrativeEvidenceSearchError("evidence entries must be objects")
            text = entry.get("raw_text")
            if not isinstance(text, str):
                raise NarrativeEvidenceSearchError("evidence raw_text must be a string")
            if not text.strip():
                continue
            evidence_ids = _string_tuple(entry.get("evidence_ids"), "evidence_ids")
            locators = _string_tuple(entry.get("locators"), "locators")
            if not evidence_ids or len(evidence_ids) != len(locators):
                raise NarrativeEvidenceSearchError(
                    "each selected evidence ID must have exactly one locator"
                )
            group_id = entry.get("context_group_id") or entry.get("evidence_id")
            if not isinstance(group_id, str) or not group_id:
                group_id = evidence_ids[0]
            normalized_text = _normalize_text(text)
            terms = Counter(_tokenize(normalized_text))
            if not terms:
                continue
            output.append(
                _EvidenceGroup(
                    source_id=source_id,
                    source_sha256=source_sha256,
                    document_kind=document_kind,
                    selection_status=str(status),
                    coverage_complete=coverage_complete,
                    evidence_group_id=group_id,
                    evidence_ids=evidence_ids,
                    locators=locators,
                    text=text,
                    normalized_text=normalized_text,
                    term_frequency=terms,
                )
            )
        return output

    @property
    def indexed_group_count(self) -> int:
        """Number of in-memory selected evidence groups; no disk index exists."""
        return len(self._groups)

    def search(self, query: str, *, limit: int = 10) -> tuple[NarrativeEvidenceHit, ...]:
        if not isinstance(query, str):
            raise TypeError("query must be a string")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit must be a positive integer")
        normalized_query = _normalize_text(query)
        query_terms = tuple(dict.fromkeys(_tokenize(normalized_query)))
        if not query_terms or not self._groups:
            return ()

        scored: list[tuple[tuple[Any, ...], NarrativeEvidenceHit]] = []
        for group in self._groups:
            matched_terms = tuple(
                term for term in query_terms if group.term_frequency.get(term, 0) > 0
            )
            if not matched_terms:
                continue
            phrase_match = normalized_query in group.normalized_text
            score = self._bm25(group, matched_terms)
            hit = NarrativeEvidenceHit(
                source_id=group.source_id,
                source_sha256=group.source_sha256,
                document_kind=group.document_kind,
                selection_status=group.selection_status,
                coverage_complete=group.coverage_complete,
                evidence_group_id=group.evidence_group_id,
                evidence_ids=group.evidence_ids,
                locators=group.locators,
                snippet=_make_snippet(group.text, query),
                score=score,
                matched_terms=matched_terms,
                phrase_match=phrase_match,
            )
            rank = (
                -int(phrase_match),
                -len(matched_terms) / len(query_terms),
                -score,
                group.source_id,
                group.evidence_group_id,
            )
            scored.append((rank, hit))
        scored.sort(key=lambda item: item[0])
        return tuple(hit for _, hit in scored[:limit])

    def _bm25(self, group: _EvidenceGroup, matched_terms: Sequence[str]) -> float:
        document_count = len(self._groups)
        document_length = sum(group.term_frequency.values())
        average_length = self._average_length or 1.0
        k1 = 1.2
        b = 0.75
        score = 0.0
        for term in matched_terms:
            frequency = group.term_frequency[term]
            document_frequency = self._document_frequency[term]
            inverse_frequency = math.log(
                1.0
                + (document_count - document_frequency + 0.5)
                / (document_frequency + 0.5)
            )
            denominator = frequency + k1 * (
                1.0 - b + b * document_length / average_length
            )
            score += inverse_frequency * frequency * (k1 + 1.0) / denominator
        return score


def _required_string(value: Mapping[str, Any], key: str) -> str:
    result = value.get(key)
    if not isinstance(result, str) or not result:
        raise NarrativeEvidenceSearchError(f"{key} must be a non-empty string")
    return result


def _string_tuple(value: Any, field_name: str) -> tuple[str, ...]:
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise NarrativeEvidenceSearchError(f"{field_name} must be a list of non-empty strings")
    return tuple(value)


def _is_cjk(character: str) -> bool:
    codepoint = ord(character)
    return any(start <= codepoint <= end for start, end in _CJK_RANGES)


def _normalize_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    cjk_run: list[str] = []
    word_run: list[str] = []

    def flush_cjk() -> None:
        if len(cjk_run) == 1:
            tokens.append(cjk_run[0])
        elif len(cjk_run) > 1:
            tokens.extend(cjk_run[index] + cjk_run[index + 1] for index in range(len(cjk_run) - 1))
        cjk_run.clear()

    def flush_word() -> None:
        if word_run:
            tokens.append("".join(word_run))
            word_run.clear()

    for character in text:
        if _is_cjk(character):
            flush_word()
            cjk_run.append(character)
        elif character.isalnum() or character == "_":
            flush_cjk()
            word_run.append(character)
        else:
            flush_cjk()
            flush_word()
    flush_cjk()
    flush_word()
    return tokens


def _make_snippet(text: str, query: str) -> str:
    if len(text) <= _MAX_SNIPPET_CHARS:
        return text
    position = text.casefold().find(query.casefold())
    if position < 0:
        position = 0
    start = max(0, position - _MAX_SNIPPET_CHARS // 3)
    end = min(len(text), start + _MAX_SNIPPET_CHARS)
    if end - start < _MAX_SNIPPET_CHARS:
        start = max(0, end - _MAX_SNIPPET_CHARS)
    prefix = "…" if start else ""
    suffix = "…" if end < len(text) else ""
    return f"{prefix}{text[start:end]}{suffix}"


__all__ = [
    "NARRATIVE_EVIDENCE_BUNDLE_SCHEMA_VERSION",
    "NarrativeEvidenceHit",
    "NarrativeEvidenceSearch",
    "NarrativeEvidenceSearchError",
]
