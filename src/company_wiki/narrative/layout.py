"""Font-size-aware logical section tree, multi-column reading order, and furniture filtering.

Uses REAL PyMuPDF span font size, bold flags, and bbox metadata instead of
micro-geometry guessing.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
import re

from company_wiki.document_model.narrative import NarrativeUnit
from company_wiki.parser_adapters.native_pdf import PdfRichPage, PdfTextBlock

__all__ = [
    "SectionAssignment",
    "build_section_tree",
    "classify_section_role",
    "detect_heading_level",
    "filter_running_furniture",
    "is_toc_line",
    "order_page_blocks",
]

_PAGE_NUMBER_RE = re.compile(
    r"^(?:[-—–·•\s]*\d{1,4}[-—–·•\s]*|第\s*\d{1,4}\s*页(?:\s*/\s*共\s*\d{1,4}\s*页)?|"
    r"page\s+\d{1,4}(?:\s+of\s+\d{1,4})?|\d{1,4}\s*/\s*\d{1,4})$",
    re.IGNORECASE,
)

_TOC_LEADER_RE = re.compile(r"(?:\.{4,}|…{2,}|·{4,})\s*\d{1,4}\s*$")
_TOC_HEADING_RE = re.compile(r"^(?:目\s*录|table\s+of\s+contents|contents)\s*$", re.IGNORECASE)

_LEVEL1_HEADING_RE = re.compile(
    r"^(?:第[一二三四五六七八九十百\d]+[章节部分]\s*\S|"
    r"(?:PART|CHAPTER|SECTION)\s+[IVX\d]+[\s.:：-]|"
    r"ITEM\s+\d+[A-Z]?[\s.:：-])",
    re.IGNORECASE,
)
_LEVEL2_HEADING_RE = re.compile(
    r"^(?:[一二三四五六七八九十]+、\s*\S|"
    r"\d{1,2}\.\s+[^\d\s]|"
    r"Note\s+\d+[\s.:：-])",
    re.IGNORECASE,
)
_LEVEL3_HEADING_RE = re.compile(
    r"^(?:[（(][一二三四五六七八九十\d]+[）)]\s*\S|"
    r"\d{1,2}\.\d{1,2}(?:\.\d{1,2})?\s+\S)"
)

# Section-role classifiers (structural filing headings across CN / HK / US — zero industry bias)
_SECTION_ROLE_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "qa",
        re.compile(
            r"(?:questions?\s*(?:&|and)\s*answers?|q\s*&\s*a|问答环节|交流问答|互动问答|投资者提问)",
            re.IGNORECASE,
        ),
    ),
    (
        "prepared_remarks",
        re.compile(r"(?:prepared\s+remarks|opening\s+remarks|管理层陈述|公司介绍|致辞)", re.IGNORECASE),
    ),
    (
        "fundraising_projects",
        re.compile(
            r"(?:募集资金|募投项目|募集资金运用|募集资金使用|use\s+of\s+proceeds|capital\s+expenditure\s+plans?)",
            re.IGNORECASE,
        ),
    ),
    (
        "mda",
        re.compile(
            r"(?:管理层讨论[与及]分析|经营情况讨论与分析|报告期内主要经营情况|主要经营情况|经营业绩|"
            r"业务回顾|经营回顾|未来发展(?:的)?展望|management'?s?\s+discussion\s+and\s+analysis|"
            r"\bmd&a\b|operating\s+and\s+financial\s+review|business\s+review|review\s+of\s+operations)",
            re.IGNORECASE,
        ),
    ),
    (
        "business_overview",
        re.compile(
            r"(?:公司业务概要|业务与技术|主营业务|核心竞争力|行业情况|公司简介与主要业务|"
            r"\bitem\s+1\.\s*business\b|\bbusiness\s+overview\b|\bour\s+business\b|company\s+overview|"
            r"products?\s+and\s+services?|research\s+and\s+development|研发情况)",
            re.IGNORECASE,
        ),
    ),
    (
        "risk_factors",
        re.compile(
            r"(?:风险因素|可能面对的风险|主要风险|\bitem\s+1a\.\s*risk\s+factors\b|\brisk\s+factors?\b|principal\s+risks)",
            re.IGNORECASE,
        ),
    ),
    (
        "financial_notes",
        re.compile(
            r"(?:财务报表附注|合并财务报表项目注释|分部报告|分部信息|营业收入和营业成本|"
            r"notes?\s+to\s+(?:the\s+)?(?:consolidated\s+)?financial\s+statements?|"
            r"segment\s+(?:information|reporting|disclosures?)|disaggregation\s+of\s+revenue|"
            r"revenue\s+by\s+(?:product|segment|geography|region))",
            re.IGNORECASE,
        ),
    ),
    (
        "financial_statements",
        re.compile(
            r"(?:财务报告|合并资产负债表|合并利润表|合并现金流量表|母公司资产负债表|审计报告|"
            r"consolidated\s+(?:balance\s+sheets?|statements?\s+of\s+(?:operations|income|cash\s+flows))|"
            r"independent\s+auditor'?s?\s+report|financial\s+statements?\s+and\s+supplementary\s+data)",
            re.IGNORECASE,
        ),
    ),
    (
        "governance",
        re.compile(
            r"(?:公司治理|股份变动|股东情况|董事、监事、高级管理人员|重要事项|环境和社会责任|"
            r"corporate\s+governance|directors?,?\s+senior\s+management|shareholding|remuneration|esg\s+report)",
            re.IGNORECASE,
        ),
    ),
)


@dataclass(frozen=True)
class SectionAssignment:
    """Logical section context attached to a parsed NarrativeUnit."""

    heading_level: int  # 0 for body, 1..3 for headings
    section_path: tuple[str, ...]
    section_role: str


def is_toc_line(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    if _TOC_HEADING_RE.match(stripped):
        return True
    lines = [line.strip() for line in stripped.splitlines() if line.strip()]
    if not lines:
        return False
    toc_hits = sum(1 for line in lines if _TOC_LEADER_RE.search(line))
    return toc_hits > 0 and toc_hits * 2 >= len(lines)


def filter_running_furniture(pages: Sequence[PdfRichPage]) -> dict[int, set[int]]:
    """Return per-page block indices that are repeated running headers/footers or bare page numbers."""
    top_bottom_counts: Counter[str] = Counter()
    candidates: dict[int, list[tuple[int, str]]] = {}

    for page in pages:
        h = page.height or 842.0
        top_band = h * 0.085
        bottom_band = h * 0.915
        page_cands: list[tuple[int, str]] = []
        for idx, blk in enumerate(page.blocks):
            y0, y1 = blk.bbox[1], blk.bbox[3]
            if y1 <= top_band or y0 >= bottom_band:
                norm = re.sub(r"\d+", "#", blk.text.strip())
                page_cands.append((idx, norm))
                top_bottom_counts[norm] += 1
        candidates[page.page_number] = page_cands

    min_repeat = max(3, len(pages) // 5) if len(pages) >= 6 else 3
    furniture: dict[int, set[int]] = {}
    for page in pages:
        drop: set[int] = set()
        for idx, blk in enumerate(page.blocks):
            if _PAGE_NUMBER_RE.match(blk.text.strip()):
                drop.add(idx)
        for idx, norm in candidates.get(page.page_number, ()):
            if len(norm) <= 120 and top_bottom_counts[norm] >= min_repeat:
                drop.add(idx)
        if drop:
            furniture[page.page_number] = drop
    return furniture


def order_page_blocks(
    blocks: Sequence[PdfTextBlock],
    *,
    page_width: float,
    page_height: float,
) -> tuple[PdfTextBlock, ...]:
    """Order blocks in true reading order, handling bilingual/multi-column PDF pages cleanly."""
    del page_height
    if len(blocks) <= 1:
        return tuple(blocks)
    mid_x = page_width * 0.5
    margin = page_width * 0.04

    full_width: list[PdfTextBlock] = []
    left_col: list[PdfTextBlock] = []
    right_col: list[PdfTextBlock] = []

    for blk in blocks:
        x0, _y0, x1, _y1 = blk.bbox
        width_ratio = (x1 - x0) / max(page_width, 1.0)
        if width_ratio >= 0.58 or (x0 < mid_x - margin and x1 > mid_x + margin):
            full_width.append(blk)
        elif x1 <= mid_x + margin:
            left_col.append(blk)
        elif x0 >= mid_x - margin:
            right_col.append(blk)
        else:
            full_width.append(blk)

    # Confirm genuine 2-column layout: at least 2 blocks in each column with vertical overlap.
    is_two_col = len(left_col) >= 2 and len(right_col) >= 2 and (
        min(b.bbox[1] for b in left_col) < max(b.bbox[3] for b in right_col)
        and min(b.bbox[1] for b in right_col) < max(b.bbox[3] for b in left_col)
    )
    if not is_two_col:
        return tuple(sorted(blocks, key=lambda b: (round(b.bbox[1], 1), round(b.bbox[0], 1))))

    # Partition around full-width banners (e.g. top section titles spanning both columns).
    banners = sorted(full_width, key=lambda b: (b.bbox[1], b.bbox[0]))
    left_sorted = sorted(left_col, key=lambda b: (b.bbox[1], b.bbox[0]))
    right_sorted = sorted(right_col, key=lambda b: (b.bbox[1], b.bbox[0]))

    ordered: list[PdfTextBlock] = []
    prev_y = -1e9
    for banner in banners:
        band_y = banner.bbox[1]
        ordered.extend(b for b in left_sorted if prev_y <= b.bbox[1] < band_y)
        ordered.extend(b for b in right_sorted if prev_y <= b.bbox[1] < band_y)
        ordered.append(banner)
        prev_y = band_y
    ordered.extend(b for b in left_sorted if b.bbox[1] >= prev_y)
    ordered.extend(b for b in right_sorted if b.bbox[1] >= prev_y)
    return tuple(ordered)


def detect_heading_level(
    text: str,
    *,
    font_size: float | None = None,
    body_font_size: float | None = None,
    is_bold: bool = False,
    unit_kind: str = "",
) -> int:
    """Detect heading level (1..3, or 0 for body text) using real font size + numbering."""
    stripped = " ".join(text.strip().split())
    if not stripped or len(stripped) > 140 or is_toc_line(stripped):
        return 0
    # Sentences ending in terminal prose punctuation are rarely headings.
    if stripped[-1] in {"。", "；", ";", "！", "!", "?"} or (
        stripped.endswith(".") and len(stripped) > 65
    ):
        return 0
    if unit_kind in {"heading", "section_heading", "slide_title", "docx_heading", "html_heading"}:
        if _LEVEL1_HEADING_RE.match(stripped):
            return 1
        if _LEVEL2_HEADING_RE.match(stripped):
            return 2
        return 2

    ratio = (
        font_size / body_font_size
        if (font_size is not None and body_font_size is not None and body_font_size > 0)
        else 1.0
    )
    if ratio >= 1.35 and len(stripped) <= 90:
        return 1
    if _LEVEL1_HEADING_RE.match(stripped) and (ratio >= 1.05 or is_bold or font_size is None):
        return 1
    if ratio >= 1.16 and len(stripped) <= 95:
        return 2
    if _LEVEL2_HEADING_RE.match(stripped) and len(stripped) <= 85 and (is_bold or ratio >= 1.05 or font_size is None):
        return 2
    if is_bold and len(stripped) <= 70 and "\n" not in text.strip():
        return 3 if _LEVEL3_HEADING_RE.match(stripped) else 2
    if _LEVEL3_HEADING_RE.match(stripped) and len(stripped) <= 65:
        return 3
    return 0


def classify_section_role(section_path: Sequence[str], *, fallback: str = "general") -> str:
    """Classify a logical section path into a canonical role (deepest heading wins)."""
    for heading in reversed(section_path):
        for role, pattern in _SECTION_ROLE_RULES:
            if pattern.search(heading):
                return role
    return fallback


def build_section_tree(units: Sequence[NarrativeUnit]) -> tuple[SectionAssignment, ...]:
    """Attach heading level, section path, and canonical section_role to every NarrativeUnit."""
    stack: list[tuple[int, str]] = []
    assignments: list[SectionAssignment] = []

    for unit in units:
        meta = unit.metadata
        # Transcript units already carry explicit section metadata ('prepared_remarks' / 'qa').
        explicit_section = meta.get("section")
        if isinstance(explicit_section, str) and explicit_section in {"prepared_remarks", "qa"}:
            assignments.append(
                SectionAssignment(
                    heading_level=0,
                    section_path=(explicit_section,),
                    section_role=explicit_section,
                )
            )
            continue

        # HTML/DOCX/PPTX normalization units may already provide a section_path tuple/list.
        raw_path = meta.get("section_path")
        if isinstance(raw_path, (list, tuple)) and raw_path:
            path = tuple(str(p).strip() for p in raw_path if str(p).strip())
            level = detect_heading_level(unit.raw_text, unit_kind=unit.unit_kind)
            role = classify_section_role(path)
            assignments.append(SectionAssignment(level, path, role))
            continue

        explicit_level = meta.get("heading_level")
        if isinstance(explicit_level, int) and not isinstance(explicit_level, bool) and explicit_level >= 1:
            level = explicit_level
        else:
            font_size = meta.get("max_font_size")
            body_size = meta.get("body_font_size")
            is_bold = bool(meta.get("is_bold", False))
            level = detect_heading_level(
                unit.raw_text,
                font_size=float(font_size) if isinstance(font_size, (int, float)) else None,
                body_font_size=float(body_size) if isinstance(body_size, (int, float)) else None,
                is_bold=is_bold,
                unit_kind=unit.unit_kind,
            )
        if level > 0:
            heading_text = " ".join(unit.raw_text.strip().split())
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, heading_text))
        path = tuple(title for _, title in stack)
        role = classify_section_role(path)
        assignments.append(SectionAssignment(level, path, role))

    return tuple(assignments)
