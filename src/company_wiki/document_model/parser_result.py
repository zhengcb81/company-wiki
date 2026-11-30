"""Immutable parser output before canonical source evidence publication."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from company_wiki.source_contract import EvidenceCoordinates, EvidenceSpan, ParseStatus, QualityFlag



@dataclass(frozen=True)
class ParserResult:
    """One immutable parser output before canonical evidence publication."""

    source_id: str
    coordinates: EvidenceCoordinates
    raw_text: str | None
    structured_value: Any
    parser_name: str
    parser_version: str
    parse_status: ParseStatus | str
    quality_flags: Sequence[QualityFlag | str]

    def __post_init__(self) -> None:
        span = EvidenceSpan.create(
            source_id=self.source_id,
            coordinates=self.coordinates,
            raw_text=self.raw_text,
            structured_value=self.structured_value,
            parser_name=self.parser_name,
            parser_version=self.parser_version,
            parse_status=self.parse_status,
            quality_flags=self.quality_flags,
        )
        object.__setattr__(self, "source_id", span.source_id)
        object.__setattr__(self, "coordinates", span.coordinates)
        object.__setattr__(self, "raw_text", span.raw_text)
        object.__setattr__(self, "structured_value", span.structured_value)
        object.__setattr__(self, "parser_name", span.parser_name)
        object.__setattr__(self, "parser_version", span.parser_version)
        object.__setattr__(self, "parse_status", span.parse_status)
        object.__setattr__(self, "quality_flags", span.quality_flags)

    def to_evidence_span(self) -> EvidenceSpan:
        """Publish this parser output through the versioned evidence contract."""

        return EvidenceSpan.create(
            source_id=self.source_id,
            coordinates=self.coordinates,
            raw_text=self.raw_text,
            structured_value=self.structured_value,
            parser_name=self.parser_name,
            parser_version=self.parser_version,
            parse_status=self.parse_status,
            quality_flags=self.quality_flags,
        )
