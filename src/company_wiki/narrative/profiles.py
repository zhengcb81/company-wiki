"""Multi-market document-type routing across CN, HK, US filings, transcripts, and IR decks.

Uses structural form/title/header signals only — zero company-, product-, or
industry-specific dictionaries (R7 / AGENTS.md 2026-11-02).
"""

from __future__ import annotations

from dataclasses import dataclass
import re

__all__ = [
    "DocumentProfile",
    "classify_document_kind",
    "is_procedural_document",
    "resolve_document_profile",
]


@dataclass(frozen=True)
class DocumentProfile:
    """Structural reading profile for one document family and market regime."""

    profile_id: str
    family: str  # annual_filing | periodic_filing | prospectus | transcript | ir_presentation | material_event | administrative | general
    market: str  # CN | HK | US | global
    priority_section_roles: tuple[str, ...]
    summary_focus: tuple[str, ...]
    reading_questions: tuple[str, ...]
    skip_if_purely_procedural: bool = False


_PROFILES: dict[str, DocumentProfile] = {
    "annual_filing": DocumentProfile(
        profile_id="narrative-profile/annual-filing/2",
        family="annual_filing",
        market="global",
        priority_section_roles=(
            "business_overview",
            "mda",
            "fundraising_projects",
            "financial_notes",
            "risk_factors",
            "general",
        ),
        summary_focus=(
            "business_and_product_lines",
            "operating_metrics_and_capacity",
            "segment_and_geographic_mix",
            "rd_and_capex_projects",
            "supply_demand_and_risks",
        ),
        reading_questions=(
            "What are the main operating segments, products, customers, and regional developments?",
            "What concrete operating metrics, capacity changes, R&D milestones, or capex plans were disclosed?",
        ),
    ),
    "periodic_filing": DocumentProfile(
        profile_id="narrative-profile/periodic-filing/2",
        family="periodic_filing",
        market="global",
        priority_section_roles=(
            "mda",
            "business_overview",
            "financial_notes",
            "fundraising_projects",
            "risk_factors",
            "general",
        ),
        summary_focus=(
            "period_operating_drivers",
            "segment_and_volume_trends",
            "new_products_and_orders",
            "guidance_and_outlook",
        ),
        reading_questions=(
            "What operational changes drove period performance and segment trends?",
            "What near-term capacity, product launch, or order updates were disclosed?",
        ),
    ),
    "prospectus": DocumentProfile(
        profile_id="narrative-profile/prospectus/2",
        family="prospectus",
        market="global",
        priority_section_roles=(
            "business_overview",
            "fundraising_projects",
            "mda",
            "financial_notes",
            "risk_factors",
            "general",
        ),
        summary_focus=(
            "business_model_and_value_chain",
            "core_products_and_customers",
            "capacity_utilization_and_expansion",
            "use_of_proceeds_projects",
        ),
        reading_questions=(
            "How does the business operate across products, customers, suppliers, and capacity?",
            "What specific projects and capacity additions are funded by offering proceeds?",
        ),
    ),
    "transcript": DocumentProfile(
        profile_id="narrative-profile/transcript/2",
        family="transcript",
        market="global",
        priority_section_roles=("prepared_remarks", "qa", "general"),
        summary_focus=(
            "management_operating_updates",
            "guidance_and_demand_commentary",
            "material_qa_disclosures",
        ),
        reading_questions=(
            "What concrete business, product, demand, pricing, or capacity updates did management report?",
            "What material clarifications did management give in Q&A?",
        ),
    ),
    "ir_presentation": DocumentProfile(
        profile_id="narrative-profile/ir-presentation/2",
        family="ir_presentation",
        market="global",
        priority_section_roles=("business_overview", "mda", "qa", "general"),
        summary_focus=(
            "strategic_priorities",
            "operating_kpis_and_roadmap",
            "segment_and_market_expansion",
        ),
        reading_questions=(
            "What operating KPIs, product roadmaps, or strategic initiatives are presented?",
        ),
    ),
    "material_event": DocumentProfile(
        profile_id="narrative-profile/material-event/2",
        family="material_event",
        market="global",
        priority_section_roles=("business_overview", "mda", "fundraising_projects", "general"),
        summary_focus=(
            "event_scope_and_terms",
            "operational_impact",
            "timeline_and_conditions",
        ),
        reading_questions=(
            "What concrete transaction, contract, investment, or operational milestone was announced?",
        ),
    ),
    "administrative": DocumentProfile(
        profile_id="narrative-profile/administrative/2",
        family="administrative",
        market="global",
        priority_section_roles=("business_overview", "qa", "general"),
        summary_focus=("substantive_operating_attachments_if_any",),
        reading_questions=("Does the body contain substantive operating updates beyond procedural notices?",),
        skip_if_purely_procedural=True,
    ),
    "general": DocumentProfile(
        profile_id="narrative-profile/general/2",
        family="general",
        market="global",
        priority_section_roles=("business_overview", "mda", "prepared_remarks", "qa", "financial_notes", "general"),
        summary_focus=("business_and_operating_updates",),
        reading_questions=("What concrete company, product, customer, or operating updates are disclosed?",),
    ),
}

_KIND_TO_FAMILY: dict[str, str] = {
    "annual_report": "annual_filing",
    "10-k": "annual_filing",
    "20-f": "annual_filing",
    "40-f": "annual_filing",
    "semi_annual_report": "periodic_filing",
    "interim_report": "periodic_filing",
    "quarterly_report": "periodic_filing",
    "10-q": "periodic_filing",
    "6-k": "periodic_filing",
    "results_announcement": "periodic_filing",
    "prospectus": "prospectus",
    "equity_offering_prospectus": "prospectus",
    "offering_circular": "prospectus",
    "s-1": "prospectus",
    "f-1": "prospectus",
    "investor_call_transcript": "transcript",
    "earnings_transcript": "transcript",
    "ir_qa": "transcript",
    "investor_presentation": "ir_presentation",
    "presentation": "ir_presentation",
    "8-k": "material_event",
    "announcement": "material_event",
    "circular": "material_event",
    "bond_prospectus": "prospectus",
    "ir_policy": "administrative",
    "governance_policy": "administrative",
    "administrative_notice": "administrative",
}

_PROCEDURAL_TITLE_RE = re.compile(
    r"(?:管理办法|管理制度|工作细则|议事规则|章程(?:修正案)?|独立董事(?:工作)?制度|"
    r"确认意见|法律意见书|核查意见|保荐(?:机构)?(?:持续督导|核查)|"
    r"关于召开.*?(?:股东大会|董事会|监事会)的通知|"
    r"股东大会(?:决议|法律意见)|董事会决议公告|监事会决议公告|"
    r"权益分派实施公告|利润分配实施公告|股份回购进展|减持(?:计划|结果)|"
    r"proxy statement|notice of annual general meeting|articles of association|"
    r"board meeting notice|monthly return of equity issuer)",
    re.IGNORECASE,
)

_PROCEDURAL_BODY_RE = re.compile(
    r"(?:meeting administration procedures|rules of procedure|charter of the|articles of association|"
    r"为规范公司投资者关系管理|为完善公司治理结构|特此公告|本办法自.*?起施行|"
    r"现将本次股东大会的有关事项通知如下|经核查，保荐机构认为)",
    re.IGNORECASE,
)

_SUBSTANTIVE_OPERATING_RE = re.compile(
    r"(?:产能|产线|客户|订单|产品|研发|量产|投产|营收|收入|毛利率|销量|出货|市占率|业务|海外|"
    r"capacity|customer|product|launch|shipment|order|pipeline|segment|operating|facility|overseas|revenue)",
    re.IGNORECASE,
)


def _infer_market(title: str, text_hint: str, language: str) -> str:
    probe = f"{title}\n{text_hint[:1500]}"
    if re.search(r"\b(?:form\s+(?:10-K|10-Q|20-F|40-F|6-K|8-K|S-1|F-1)|SEC|NASDAQ|NYSE|U\.S\.\s*GAAP)\b", probe, re.I):
        return "US"
    if re.search(r"(?:香港聯合交易所有限公司|香港联交所|HKEX|Stock\s+Code|股份代號|股份代号|Global\s+Offering)", probe, re.I):
        return "HK"
    if re.search(r"(?:上海证券交易所|深圳证券交易所|北京证券交易所|中国证监会|证券代码|年度报告|半年度报告|季度报告|招股说明书)", probe):
        return "CN"
    if language == "zh":
        return "CN"
    return "global"


def classify_document_kind(
    title: str | None = None,
    text_hint: str | None = None,
    declared_kind: str | None = None,
) -> str:
    """Classify a document into a canonical ``document_kind`` without industry dictionaries."""
    if declared_kind and declared_kind.strip().lower() not in {"", "unknown", "other"}:
        norm = declared_kind.strip().lower()
        if norm in _KIND_TO_FAMILY:
            return norm
    probe = f"{title or ''}\n{(text_hint or '')[:2000]}"
    lowered = probe.casefold()

    if re.search(r"(?:investor\s+relations\s+activity|投资者关系活动记录|电话会议纪要|earnings\s+call\s+transcript|conference\s+call\s+transcript|业绩说明会)", probe, re.I):
        return "investor_call_transcript"
    if _PROCEDURAL_TITLE_RE.search(title or ""):
        return "ir_policy"
    if re.search(r"(?:招股说明书|招股意向书|募集说明书|global\s+offering|prospectus|\bform\s+(?:s-1|f-1)\b)", probe, re.I):
        return "prospectus"
    if re.search(r"(?:半年度报告|中期报告|interim\s+report|half[- ]year\s+report)", probe, re.I):
        return "semi_annual_report"
    if re.search(r"(?:第[一三]季度报告|季度报告|\bform\s+10-q\b|\bq[1-4]\s+\d{4}\s+results\b|quarterly\s+report)", probe, re.I):
        return "quarterly_report"
    if re.search(r"(?:年度报告|年报|\bform\s+(?:10-k|20-f|40-f)\b|annual\s+report)", probe, re.I):
        return "annual_report"
    if re.search(r"(?:investor\s+(?:day|presentation)|earnings\s+presentation|\bpresentation\b|roadshow|推介材料|演示文稿)", lowered):
        return "investor_presentation"
    if re.search(r"(?:\bform\s+(?:8-k|6-k)\b|重大合同|对外投资|收购|扩产|项目投资|公告)", probe, re.I):
        return "announcement"
    return declared_kind.strip().lower() if declared_kind and declared_kind.strip() else "unknown"


def is_procedural_document(
    *,
    document_kind: str,
    title: str | None,
    body_sample: str,
) -> bool:
    """True only when a document is genuinely procedural/administrative with no operating updates."""
    kind = (document_kind or "").strip().lower()
    title_procedural = bool(_PROCEDURAL_TITLE_RE.search(title or ""))
    if kind not in {"ir_policy", "governance_policy", "administrative_notice"} and not title_procedural:
        return False
    # Never skip purely by title if the body actually contains concrete operating disclosures!
    if _SUBSTANTIVE_OPERATING_RE.search(body_sample):
        return False
    return bool(_PROCEDURAL_BODY_RE.search(body_sample) or kind == "ir_policy" or len(body_sample.strip()) < 600)


def resolve_document_profile(
    *,
    document_kind: str,
    title: str | None = None,
    language: str = "zh",
    first_pages_text: str = "",
) -> DocumentProfile:
    """Resolve the structural reading profile for any CN/HK/US filing, transcript, or IR deck."""
    canonical_kind = classify_document_kind(title, first_pages_text, document_kind)
    family = _KIND_TO_FAMILY.get(canonical_kind, "general")
    base = _PROFILES[family]
    market = _infer_market(title or "", first_pages_text, language)
    return DocumentProfile(
        profile_id=base.profile_id,
        family=base.family,
        market=market,
        priority_section_roles=base.priority_section_roles,
        summary_focus=base.summary_focus,
        reading_questions=base.reading_questions,
        skip_if_purely_procedural=base.skip_if_purely_procedural,
    )
