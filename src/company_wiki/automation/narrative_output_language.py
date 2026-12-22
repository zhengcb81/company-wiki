"""Zero-dependency Unicode script observer for summary prose (diagnostic only, R7)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from company_wiki.source_catalog.narrative_claims import SummaryClaim
from company_wiki.source_contract.evidence_span import EvidenceSpan


@dataclass(frozen=True)
class LanguageObservation:
    state: Literal["compatible", "different", "uncertain", "unavailable"]
    output_family: str | None
    source_families: tuple[str, ...]
    prose_claims: int


def language_observer_identity() -> dict[str, Any]:
    return {
        "schema_version": "narrative-language-observer/2-unicode",
        "detector": "unicode-script/1",
    }


def _script_family(text: str) -> str | None:
    han = sum("\u3400" <= ch <= "\u9fff" or "\U00020000" <= ch <= "\U0003134f" for ch in text)
    latin = sum(("A" <= ch <= "Z") or ("a" <= ch <= "z") for ch in text)
    if han < 6 and latin < 20:
        return None
    if han >= 6 and han * 3 >= latin:
        return "zh"
    if latin >= 20 and latin >= han * 4:
        return "en"
    return None


def observe_summary_language(
    claims: Sequence[SummaryClaim],
    *,
    evidence_spans: Sequence[EvidenceSpan],
) -> LanguageObservation:
    """Observe script family compatibility diagnostically without vetoing paid work."""
    known = {span.span_id: span for span in evidence_spans}
    cited_ids = tuple(dict.fromkeys(span_id for claim in claims for span_id in claim.evidence_ids))
    if any(span_id not in known for span_id in cited_ids):
        return LanguageObservation("uncertain", None, (), 0)
    prose_texts = [claim.text.strip() for claim in claims if claim.text.strip()]
    if not prose_texts:
        return LanguageObservation("uncertain", None, (), 0)
    output_family = _script_family("\n".join(prose_texts))
    source_families = tuple(sorted({
        fam for sid in cited_ids
        if (fam := _script_family(known[sid].raw_text or "")) is not None
    }))
    if output_family is None or not source_families:
        return LanguageObservation("uncertain", output_family, source_families, len(prose_texts))
    state: Literal["compatible", "different"] = (
        "compatible" if output_family in source_families else "different"
    )
    return LanguageObservation(state, output_family, source_families, len(prose_texts))
