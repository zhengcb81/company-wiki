"""Detached native-field view over source-owned official JSON projections."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from typing import Any, Callable, cast

from company_wiki.document_model import (
    NarrativeLanguageError,
    detect_narrative_text_language,
)
from company_wiki.narrative_subject import NarrativeSubject, NarrativeSubjectRef
from company_wiki.source_contract import EvidenceSpan


NARRATIVE_OFFICIAL_JSON_ADAPTER_VERSION = "1.0.1"

_SOURCE_ROLES = {
    "investor_question": "investor_question",
    "management_answer": "management",
    "company_official_answer": "company_filing",
    "company_statement": "company_filing",
}


class OfficialProjectionAdapterError(ValueError):
    """The compact request or the adapter's finite view cannot be interpreted."""


def _encoded(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _hash(value: Any) -> str:
    return hashlib.sha256(_encoded(value).encode("utf-8")).hexdigest()


def _native_fields(
    export: dict[str, Any],
) -> list[tuple[EvidenceSpan, dict[str, Any], dict[str, Any]]]:
    """Join by true parent and pointer; never by lexical proximity or issuer name."""
    records = {
        (record["parent_content_sha256"], record["record_pointer"]): record
        for record in export["projection"]["records"]
        if record["selected"]
    }
    native = []
    for value in export["evidence_spans"]:
        span = EvidenceSpan.from_dict(value)
        binding = span.structured_value
        record = records[(binding["parent_content_sha256"], binding["record_pointer"])]
        fields = {
            record["record_pointer"] + "/" + item["field"]: item
            for item in record["fields"]
        }
        original = fields[binding["pointer"]]
        if original["translation_of"] is not None or original["role"].endswith(
            "_provider_translation"
        ):
            continue
        native.append((span, record, original))
    return native


def _language(
    native: list[tuple[EvidenceSpan, dict[str, Any], dict[str, Any]]],
) -> str | None:
    text = "\n".join(span.raw_text or "" for span, _record, _binding in native)
    if not text.strip():
        return None
    try:
        return detect_narrative_text_language(text)
    except NarrativeLanguageError as exc:
        if exc.code == "SOURCE_LANGUAGE_UNDETERMINED":
            return None
        raise


def _adapted_span(
    span: EvidenceSpan,
    record: dict[str, Any],
    binding: dict[str, Any],
    *,
    projection_id: str,
    language: str | None,
) -> EvidenceSpan:
    metadata = span.to_dict()["structured_value"]
    role = binding["role"]
    group = "urn:company-wiki:official-json-record:sha256:" + _hash(
        {
            "projection_id": projection_id,
            "parent_content_sha256": record["parent_content_sha256"],
            "record_pointer": record["record_pointer"],
        }
    )
    metadata.update(
        {
            "original_role": role,
            "source_role": _SOURCE_ROLES.get(role, "unknown"),
            "language": language,
            "qa_group_id": group,
            "official_record_group_id": group,
            "speaker_known": binding["speaker_known"],
            "source_evidence_id": span.span_id,
            "record_times": record["times"],
            "record_created_date": record["record_created_date"],
            "as_of_eligibility": record["as_of_eligibility"],
        }
    )
    # qa_group_id is an association, not a contiguous quote or one mixed-role
    # summary group. selection_group_id is left to the existing selector.
    return EvidenceSpan.create(
        source_id=span.source_id,
        coordinates=span.coordinates,
        raw_text=span.raw_text,
        structured_value=metadata,
        parser_name=span.parser_name,
        parser_version=span.parser_version,
        parse_status=span.parse_status,
        quality_flags=span.quality_flags,
    )


@dataclass(frozen=True)
class VerifiedProjectionView:
    """One source-verified operation snapshot; callers receive detached JSON."""

    _export_json: str = field(repr=False)
    subject: NarrativeSubject = field(init=False)
    _spans: tuple[EvidenceSpan, ...] = field(init=False, repr=False)
    _adapter_json: str = field(init=False, repr=False)
    language: str | None = field(init=False)
    coverage_complete: bool = field(init=False)

    def __post_init__(self) -> None:
        try:
            export = self.export_dict()
            _encoded(export)
            value = export["projection"]
            subject = NarrativeSubject.from_dict(
                {
                    "kind": "official_json",
                    "item_key": value["projection_id"],
                    "subject_sha256": value["projection_sha256"],
                    "parent_source_refs": value["parent_source_refs"],
                    "issuer": value["issuer"],
                    "as_of_date": value["as_of_date"],
                    "adapter": value["adapter"],
                    "coverage": value["coverage"],
                }
            )
            native = _native_fields(export)
            language = _language(native)
            spans = tuple(
                _adapted_span(
                    span,
                    record,
                    binding,
                    projection_id=subject.item_key,
                    language=language,
                )
                for span, record, binding in native
            )
            coverage = value["coverage"]
            complete = (
                coverage["page_envelope_complete"] is True
                and coverage["pagination_complete"] is True
            )
        except NarrativeLanguageError:
            raise
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise OfficialProjectionAdapterError("invalid_projection_export") from exc
        object.__setattr__(self, "_adapter_json", _encoded(value["adapter"]))
        object.__setattr__(self, "subject", subject)
        object.__setattr__(self, "_spans", spans)
        object.__setattr__(self, "language", language)
        object.__setattr__(self, "coverage_complete", complete)

    def export_dict(self) -> dict[str, Any]:
        """Return the original source export as an independent finite JSON copy."""
        return cast(dict[str, Any], json.loads(self._export_json))

    @property
    def evidence_spans(self) -> tuple[EvidenceSpan, ...]:
        return self._spans

    @property
    def adapter(self) -> dict[str, Any]:
        return cast(dict[str, Any], json.loads(self._adapter_json))


ProjectionLoader = Callable[
    [NarrativeSubject | NarrativeSubjectRef], VerifiedProjectionView
]


__all__ = [
    "NARRATIVE_OFFICIAL_JSON_ADAPTER_VERSION",
    "OfficialProjectionAdapterError",
    "ProjectionLoader",
    "VerifiedProjectionView",
]
