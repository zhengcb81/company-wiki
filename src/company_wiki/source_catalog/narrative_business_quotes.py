"""Project selected, verified summary scopes as business evidence quotations."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from company_wiki.source_contract import EvidenceSpan

from .narrative_claims import SummaryClaim

__all__ = ["project_business_quotes", "project_automatic_business_quotes"]


def project_business_quotes(
    evidence_spans: Sequence[EvidenceSpan],
    claims: Sequence[SummaryClaim],
    claim_ids: Sequence[str],
) -> list[dict[str, Any]]:
    """Keep original support, the separate context, and each original locator.

    The caller selects from a verified, pinned summary. A claim contributes
    its scope only. Its generated wording and modality cannot enter the view.
    """
    claims_by_id = {claim.claim_id: claim for claim in claims}
    scopes = (
        (
            claim_id,
            None,
            claims_by_id[claim_id].evidence_ids,
            claims_by_id[claim_id].context_evidence_ids,
        )
        for claim_id in claim_ids
    )
    return _quotes({span.span_id: span for span in evidence_spans}, scopes)


def project_automatic_business_quotes(
    evidence_spans: Sequence[EvidenceSpan],
    claims: Sequence[SummaryClaim],
    reading_context: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    """Project source-owned support/context citation views from ``reading_context``."""
    spans = {span.span_id: span for span in evidence_spans}
    by_scope = {
        (claim.evidence_ids, claim.context_evidence_ids): claim.claim_id
        for claim in reversed(claims)
    }
    scopes: list[tuple[str | None, str | None, tuple[str, ...], tuple[str, ...]]] = []

    groups = reading_context.get("groups") if isinstance(reading_context, Mapping) else None
    if isinstance(groups, Sequence) and not isinstance(groups, (str, bytes)):
        for group in groups:
            if not isinstance(group, Mapping):
                continue
            group_id = str(group.get("group_id") or "")
            views = group.get("citation_views")
            if isinstance(views, Sequence) and not isinstance(views, (str, bytes)) and views:
                # Prefer the first non-analyst-question view (e.g. management answer over question).
                for view_idx, view in enumerate(views):
                    if not isinstance(view, Mapping):
                        continue
                    support = tuple(
                        sid for sid in view.get("support_evidence_ids", ()) if sid in spans
                    )
                    context = tuple(
                        sid for sid in view.get("context_evidence_ids", ()) if sid in spans
                    )
                    if not support:
                        continue
                    support_roles = {
                        str(spans[sid].structured_value.get("source_role") or "")
                        for sid in support
                        if isinstance(spans[sid].structured_value, Mapping)
                    }
                    if support_roles and support_roles <= {"analyst", "investor_question"}:
                        continue
                    scope = (support, context)
                    scopes.append((by_scope.get(scope), f"{group_id}#{view_idx}", *scope))
            else:
                eids = tuple(sid for sid in group.get("evidence_ids", ()) if sid in spans)
                if eids:
                    scope = (eids, ())
                    scopes.append((by_scope.get(scope), group_id or None, *scope))
    else:
        for claim in claims:
            support = tuple(sid for sid in claim.evidence_ids if sid in spans)
            context = tuple(sid for sid in claim.context_evidence_ids if sid in spans)
            if support:
                scopes.append((claim.claim_id, None, support, context))

    return _quotes(spans, scopes)


def _quotes(
    spans_by_id: Mapping[str, EvidenceSpan],
    scopes: Iterable[tuple[str | None, str | None, tuple[str, ...], tuple[str, ...]]],
) -> list[dict[str, Any]]:
    def part(span_id: str) -> dict[str, Any]:
        span = spans_by_id[span_id]
        result: dict[str, Any] = {
            "source_id": span.source_id,
            "span_id": span.span_id,
            "locator": span.locator,
            "text": span.raw_text,
            "parse_status": span.parse_status.value,
            "quality_flags": list(span.quality_flags),
        }
        if isinstance(span.structured_value, Mapping):
            for name in ("source_role", "speaker", "turn_id"):
                value = span.structured_value.get(name)
                if isinstance(value, str) and value:
                    result[name] = value
            printed_turn = span.structured_value.get("printed_turn")
            if isinstance(printed_turn, Mapping):
                result["printed_turn"] = {
                    name: printed_turn[name]
                    for name in ("speaker", "title", "role", "turn_id", "label_locator")
                    if isinstance(printed_turn.get(name), str)
                }
        return result

    rows: list[dict[str, Any]] = []
    emitted_scopes: set[tuple[tuple[str, ...], tuple[str, ...]]] = set()
    for claim_id, task_key, support, context in scopes:
        scope = (support, context)
        if scope in emitted_scopes:
            continue
        emitted_scopes.add(scope)
        rows.append(
            {
                "claim_id": claim_id,
                **({"task_key": task_key} if task_key is not None else {}),
                "support": [part(span_id) for span_id in support],
                "context": [part(span_id) for span_id in context],
            }
        )
    return rows
