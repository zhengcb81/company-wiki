"""Budgeted narrative evidence selector emitting EvidenceSpans + RF-compatible citation_views.

Design principles (AGENTS.md 2026-11-02 & R7):
- Zero company, industry, or product name dictionaries.
- Qualitative plans, business catalogs, product descriptions, operating metrics,
  and financial-note operating tables are all eligible evidence.
- Filters only genuine noise (TOC, safe-harbor boilerplate, pure top-level
  financial-statement total tables, purely procedural notices).
- Emits exact RF-compatible ``reading_context`` (``du-production-reading/2``)
  with ``citation_views`` partitioning every group into disjoint
  ``support_evidence_ids`` + ``context_evidence_ids``.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from company_wiki.document_model.narrative import (
    DocumentStructure,
    NarrativeEvidencePackage,
    NarrativeUnit,
)
from company_wiki.source_contract import EvidenceSpan

from .layout import build_section_tree, is_toc_line
from .profiles import DocumentProfile, is_procedural_document, resolve_document_profile
from .tables import bind_table_contexts

__all__ = [
    "DEFAULT_MAX_BYTES",
    "DEFAULT_MAX_SPANS",
    "NARRATIVE_SELECTOR_NAME",
    "NARRATIVE_SELECTOR_VERSION",
    "NarrativeSelectorVersionError",
    "SUPPORTED_SELECTOR_VERSIONS",
    "resolve_narrative_selector_version",
    "select_narrative_evidence",
]

NARRATIVE_SELECTOR_NAME = "select_narrative_evidence"
NARRATIVE_SELECTOR_VERSION = "0.8.0"
SUPPORTED_SELECTOR_VERSIONS = frozenset({"0.8.0", "0.9.0"})
DEFAULT_MAX_SPANS = 64
DEFAULT_MAX_BYTES = 180_000


class NarrativeSelectorVersionError(ValueError):
    """An unrecognized selection policy version."""

_BOILERPLATE_RE = re.compile(
    r"(?:safe[ -]harbou?r|forward[- ]looking\s+statements?\b.*actual\s+results\s+(?:may|could)\s+differ|"
    r"本报告(?:书)?中涉及的未来计划.*?不构成公司对投资者的实质承诺|"
    r"本公司董事会、监事会及董事、监事、高级管理人员保证.*?真实、准确、完整|"
    r"all\s+rights\s+reserved\.?|about\s+the\s+motley\s+fool)",
    re.IGNORECASE | re.DOTALL,
)

_OPERATING_SIGNAL_RE = re.compile(
    r"(?:产品|业务|客户|订单|产能|产线|研发|项目|市场|海外|境外|销售|销量|出货|交付|量产|投产|验证|认证|"
    r"合作|协议|基地|门店|用户|毛利率|营收|收入|成本|价格|增长|下降|推进|计划|布局|拓展|募投|"
    r"product|business|customer|order|capacity|production|r&d|research|project|market|overseas|international|"
    r"sales|volume|shipment|delivery|launch|commercial|validation|qualification|agreement|contract|facility|"
    r"store|user|subscriber|margin|revenue|pricing|demand|supply|plan|expand|invest|growth|guidance)",
    re.IGNORECASE,
)

_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:%|亿元|万元|千元|百万|亿|万|套|台|片|吨|GW|MW|GWh|MWh|million|billion|thousand)?")

_ROLE_BASE_SCORE: dict[str, int] = {
    "business_overview": 30,
    "mda": 30,
    "prepared_remarks": 30,
    "qa": 28,
    "fundraising_projects": 26,
    "financial_notes": 22,
    "risk_factors": 16,
    "general": 14,
    "governance": 6,
    "financial_statements": 4,
}


def resolve_narrative_selector_version(version: str | None = None) -> str:
    if version is None:
        return NARRATIVE_SELECTOR_VERSION
    if not isinstance(version, str) or version not in SUPPORTED_SELECTOR_VERSIONS:
        raise NarrativeSelectorVersionError(f"unsupported narrative selector version: {version!r}")
    return version


def _sha256_json(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _unit_topics(text: str, section_role: str) -> tuple[str, ...]:
    topics: list[str] = []
    if re.search(r"(?:新产品|研发|product|r&d|launch)", text, re.I):
        topics.append("products_rd")
    if re.search(r"(?:海外|境外|国际|overseas|international|export)", text, re.I):
        topics.append("overseas")
    if re.search(r"(?:产能|产线|基地|募投|扩产|capacity|facility|factory|plant)", text, re.I):
        topics.append("capacity_projects")
    if re.search(r"(?:客户|订单|合同|customer|order|contract|commercial)", text, re.I):
        topics.append("customers_orders")
    if section_role in {"business_overview", "mda", "prepared_remarks", "qa"} or not topics:
        topics.append("core_business")
    return tuple(dict.fromkeys(topics))


def _score_unit(
    unit: NarrativeUnit,
    *,
    section_role: str,
    heading_level: int,
    is_operating_table: bool,
    profile: DocumentProfile,
) -> tuple[int, tuple[str, ...]]:
    """Score one candidate unit structurally (no industry/company dictionaries)."""
    text = unit.raw_text.strip()
    if heading_level > 0 and len(text) < 40:
        return 0, ()
    if len(text) < 12:
        return 0, ()

    score = _ROLE_BASE_SCORE.get(section_role, 12)
    reasons: list[str] = []

    if section_role in profile.priority_section_roles[:3]:
        score += 6
        reasons.append(f"priority_section:{section_role}")
    if is_operating_table:
        score += 14
        reasons.append("operating_table")
    if _OPERATING_SIGNAL_RE.search(text):
        score += 12
        reasons.append("business_narrative_signal")
    if _NUMBER_RE.search(text):
        score += 5
        reasons.append("quantitative_detail")
    if unit.source_role in {"analyst", "investor_question"}:
        # Questions are pulled in automatically as paired context companions for
        # management answers via qa_parent_id rather than as standalone claims.
        return 0, ()
    if unit.source_role == "management":
        score += 8
        reasons.append("management_statement")
    if len(text) >= 60:
        score += 4

    # Exclude purely decorative / governance-only noise if no operating signal is present.
    if section_role in {"governance", "financial_statements"} and "business_narrative_signal" not in reasons and not is_operating_table:
        return 0, ()
    if not reasons:
        return 0, ()
    return score, tuple(reasons)


def _build_reading_context(
    *,
    profile: DocumentProfile,
    parsed: DocumentStructure,
    groups_payload: list[dict[str, Any]],
) -> dict[str, Any]:
    policy_entry = {
        "profile_id": profile.profile_id,
        "profile_version": "2.0.0",
        "family": profile.family,
        "summary_focus": list(profile.summary_focus),
        "policy_components": [],
        "reading_questions": list(profile.reading_questions),
        "context_requirements": [],
        "family_policy": {"market": profile.market},
        "negative_hints": [],
        "semantic_units": [],
        "section_priorities": list(profile.priority_section_roles),
    }
    policy_digest = _sha256_json(policy_entry)
    return {
        "schema_version": "du-production-reading/2",
        "reading_policy_version": f"du-sent-policy/1+{policy_digest}",
        "reading_policies": [policy_entry],
        "business_facets": [],
        "constraints": [
            "Preserve source language; never translate.",
            "Cite only pinned evidence spans; keep support and context distinct.",
        ],
        "groups": groups_payload,
        "unread": {
            "native_scan": "complete" if parsed.coverage_complete else "partial",
            "opaque_pages": list(parsed.opaque_pages),
            "deferred_pages": list(parsed.deferred_table_pages),
            "deferred_unit_ids": [],
            "unassigned_unit_ids": [],
            "structure_complete": parsed.coverage_complete,
        },
        "deferred": [],
        "layout_coverage": dict(parsed.layout_coverage)
        if parsed.layout_coverage is not None
        else {
            "complete": parsed.coverage_complete,
            "geometry_available": bool(parsed.page_count),
            "deferred_page_count": len(parsed.deferred_table_pages),
            "deferred_unit_count": 0,
            "deferred_limited": False,
        },
    }


def select_narrative_evidence(
    parsed: DocumentStructure,
    *,
    document_kind: str | None = None,
    existing_kind: str = "unknown",
    title: str | None = None,
    max_spans: int | None = None,
    max_selected: int | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
    selector_version: str | None = None,
    work_budget: Any | None = None,
    **kwargs: object,
) -> NarrativeEvidencePackage:
    """Select budgeted EvidenceSpans and construct RF-compatible citation_views."""
    del work_budget, kwargs
    version = resolve_narrative_selector_version(selector_version)
    effective_kind = document_kind if document_kind is not None else existing_kind
    effective_max_spans = (
        max_spans
        if max_spans is not None
        else (max_selected if max_selected is not None else DEFAULT_MAX_SPANS)
    )
    units = parsed.units
    if parsed.errors:
        return NarrativeEvidencePackage(
            source_id=parsed.source_id,
            source_sha256=parsed.source_sha256,
            document_kind=effective_kind,
            status="blocked",
            evidence_spans=(),
            selection_limit=effective_max_spans,
            candidate_count=0,
            dropped_financial_count=0,
            source_units=len(units),
            omitted_candidate_count=0,
            coverage_complete=False,
        )

    body_sample = "\n".join(u.raw_text for u in units[:25])
    profile = resolve_document_profile(
        document_kind=effective_kind,
        title=title,
        language=parsed.language,
        first_pages_text=body_sample,
    )
    if is_procedural_document(document_kind=effective_kind, title=title, body_sample=body_sample):
        return NarrativeEvidencePackage(
            source_id=parsed.source_id,
            source_sha256=parsed.source_sha256,
            document_kind=effective_kind,
            status="skipped_no_narrative" if parsed.coverage_complete else "partial",
            evidence_spans=(),
            selection_limit=effective_max_spans,
            candidate_count=0,
            dropped_financial_count=0,
            source_units=len(units),
            omitted_candidate_count=0,
            coverage_complete=parsed.coverage_complete,
        )

    section_assignments = build_section_tree(units)
    section_roles = [a.section_role for a in section_assignments]
    table_contexts = bind_table_contexts(units, section_roles)

    # Identify candidate units & filter pure financial-statement totals + boilerplate.
    scored: list[tuple[int, int, tuple[str, ...]]] = []  # (-score, idx, reasons)
    dropped_financial = 0

    for idx, unit in enumerate(units):
        text = unit.raw_text
        if is_toc_line(text) or _BOILERPLATE_RE.search(text):
            continue
        tctx = table_contexts.get(idx)
        if tctx is not None and tctx.is_pure_financial_statement:
            dropped_financial += 1
            continue
        score, reasons = _score_unit(
            unit,
            section_role=section_assignments[idx].section_role,
            heading_level=section_assignments[idx].heading_level,
            is_operating_table=(tctx is not None and tctx.is_operating_table),
            profile=profile,
        )
        if score > 0:
            scored.append((-score, idx, reasons))

    if not scored:
        return NarrativeEvidencePackage(
            source_id=parsed.source_id,
            source_sha256=parsed.source_sha256,
            document_kind=effective_kind,
            status="skipped_no_narrative" if parsed.coverage_complete else "partial",
            evidence_spans=(),
            selection_limit=effective_max_spans,
            candidate_count=0,
            dropped_financial_count=dropped_financial,
            source_units=len(units),
            omitted_candidate_count=0,
            coverage_complete=parsed.coverage_complete,
        )

    # Select top-scoring candidates within (max_spans, max_bytes), pulling required Q&A / table context.
    scored.sort()
    chosen_indices: set[int] = set()
    chosen_reasons: dict[int, tuple[str, ...]] = {}
    used_bytes = 0
    qa_parent_by_uid = {u.unit_id: i for i, u in enumerate(units)}
    qa_questions_by_group: dict[str, list[int]] = {}
    for i, u in enumerate(units):
        gid = u.metadata.get("qa_group_id")
        if isinstance(gid, str) and gid and u.source_role in {"analyst", "investor_question"}:
            qa_questions_by_group.setdefault(gid, []).append(i)
    omitted = 0

    for _neg_score, idx, reasons in scored:
        if idx in chosen_indices:
            continue
        needed = [idx]
        # Pull table header/unit/footnote context if this is a table.
        tctx = table_contexts.get(idx)
        if tctx is not None:
            for ctx_i in tctx.context_indices:
                if ctx_i not in chosen_indices and ctx_i not in needed:
                    needed.append(ctx_i)
        # Pull parent analyst question if this is a management Q&A answer.
        qa_parent = units[idx].metadata.get("qa_parent_id")
        if isinstance(qa_parent, str) and qa_parent in qa_parent_by_uid:
            q_idx = qa_parent_by_uid[qa_parent]
            if q_idx not in chosen_indices and q_idx not in needed:
                needed.append(q_idx)
        qa_group = units[idx].metadata.get("qa_group_id")
        if isinstance(qa_group, str) and qa_group:
            for q_idx in qa_questions_by_group.get(qa_group, ()):
                if q_idx not in chosen_indices and q_idx not in needed:
                    needed.append(q_idx)

        added_bytes = sum(len(units[i].raw_text.encode("utf-8")) for i in needed)
        if len(chosen_indices) + len(needed) > effective_max_spans or (
            chosen_indices and used_bytes + added_bytes > max_bytes
        ):
            omitted += 1
            continue
        for i in needed:
            chosen_indices.add(i)
            chosen_reasons.setdefault(i, reasons if i == idx else ("context_companion",))
        used_bytes += added_bytes

    ordered_indices = sorted(chosen_indices)

    # Convert chosen units into canonical EvidenceSpans (preserving document order).
    span_by_idx: dict[int, EvidenceSpan] = {}
    for idx in ordered_indices:
        unit = units[idx]
        role = section_assignments[idx].section_role
        topics = _unit_topics(unit.raw_text, role)
        span_by_idx[idx] = unit.to_evidence_span(
            topics=topics,
            selection_reasons=chosen_reasons[idx],
        )

    spans = tuple(span_by_idx[idx] for idx in ordered_indices)

    # Build RF-compatible reading_context with exact citation_views (support / context partition)
    # when selector_version == "0.9.0" (kept None on legacy "0.8.0" for historical golden compatibility).
    reading_context: dict[str, Any] | None = None
    if version == "0.9.0" and spans:
        groups_payload: list[dict[str, Any]] = []
        grouped_indices: set[int] = set()

        # 1. Q&A pairs: support = management answer(s), context = analyst question!
        qa_groups: dict[str, list[int]] = {}
        for idx in ordered_indices:
            gid = units[idx].metadata.get("qa_group_id")
            if isinstance(gid, str) and gid:
                qa_groups.setdefault(gid, []).append(idx)
        for gid, member_idxs in qa_groups.items():
            q_ids = [span_by_idx[i].span_id for i in member_idxs if units[i].source_role in {"analyst", "investor_question"}]
            a_ids = [span_by_idx[i].span_id for i in member_idxs if units[i].source_role not in {"analyst", "investor_question"}]
            all_ids = [span_by_idx[i].span_id for i in member_idxs]
            views: list[dict[str, list[str]]] = []
            if a_ids:
                views.append({"support_evidence_ids": a_ids, "context_evidence_ids": q_ids})
            if q_ids and not a_ids:
                views.append({"support_evidence_ids": q_ids, "context_evidence_ids": []})
            elif q_ids and a_ids:
                views.append({"support_evidence_ids": q_ids, "context_evidence_ids": a_ids})
            groups_payload.append(
                {
                    "group_id": "urn:company-wiki:reading-group:sha256:" + _sha256_json({"qa": gid, "ids": all_ids}),
                    "kind": "qa_exchange",
                    "section_role": "qa",
                    "evidence_ids": all_ids,
                    "citation_views": views,
                }
            )
            grouped_indices.update(member_idxs)

        # 2. Operating tables with bound title/unit/footnote context!
        for idx in ordered_indices:
            if idx in grouped_indices or idx not in table_contexts:
                continue
            tctx = table_contexts[idx]
            ctx_ids = [span_by_idx[i].span_id for i in tctx.context_indices if i in span_by_idx and i not in grouped_indices]
            tbl_id = span_by_idx[idx].span_id
            all_ids = list(dict.fromkeys([*ctx_ids, tbl_id]))
            groups_payload.append(
                {
                    "group_id": "urn:company-wiki:reading-group:sha256:" + _sha256_json({"table": tbl_id, "ids": all_ids}),
                    "kind": "operating_table",
                    "section_role": section_assignments[idx].section_role,
                    "evidence_ids": all_ids,
                    "citation_views": [
                        {
                            "support_evidence_ids": [tbl_id],
                            "context_evidence_ids": [cid for cid in all_ids if cid != tbl_id],
                        }
                    ],
                }
            )
            grouped_indices.add(idx)
            grouped_indices.update(i for i in tctx.context_indices if i in span_by_idx)

        # 3. Remaining narrative passages (each self-supporting).
        for idx in ordered_indices:
            if idx in grouped_indices:
                continue
            sid = span_by_idx[idx].span_id
            groups_payload.append(
                {
                    "group_id": "urn:company-wiki:reading-group:sha256:" + _sha256_json({"span": sid}),
                    "kind": "narrative_passage",
                    "section_role": section_assignments[idx].section_role,
                    "evidence_ids": [sid],
                    "citation_views": [
                        {"support_evidence_ids": [sid], "context_evidence_ids": []}
                    ],
                }
            )

        reading_context = _build_reading_context(
            profile=profile,
            parsed=parsed,
            groups_payload=groups_payload,
        )

    status: Literal["selected", "partial", "skipped_no_narrative", "needs_review", "blocked"] = (
        "selected" if parsed.coverage_complete else "partial"
    )
    return NarrativeEvidencePackage(
        source_id=parsed.source_id,
        source_sha256=parsed.source_sha256,
        document_kind=effective_kind,
        status=status,
        evidence_spans=spans,
        selection_limit=effective_max_spans,
        candidate_count=max(len(scored), len(spans)),
        dropped_financial_count=dropped_financial,
        source_units=len(units),
        omitted_candidate_count=omitted,
        coverage_complete=parsed.coverage_complete,
        reading_context=reading_context,
    )
