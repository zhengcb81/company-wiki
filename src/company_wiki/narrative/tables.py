"""Table header / unit / footnote binding and financial-statement vs operating-table detection (T4)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import re

from company_wiki.document_model.narrative import NarrativeUnit

__all__ = [
    "TableContext",
    "bind_table_contexts",
    "is_operating_note_table",
    "is_pure_financial_statement_table",
    "parse_unit_scale",
]

_UNIT_SCALE_RE = re.compile(
    r"(?:单位[：:]\s*([^\n。；;]{1,36})|"
    r"(?:in\s+(?:thousands|millions|billions)|"
    r"(?:USD|US\$|HK\$|RMB|CNY|EUR|GBP)\s*(?:in\s+)?(?:thousands|millions|billions|'000|mn|bn)|"
    r"人民币(?:千元|万元|亿元|百万元|元)|(?:千元|万元|亿元|百万元)))",
    re.IGNORECASE,
)

_FOOTNOTE_RE = re.compile(
    r"^(?:注\s*\d*[：:、.]|说明[：:]|\(\d+\)\s|Notes?:\s|\*\s|来源[：:]|Source[：:])",
    re.IGNORECASE,
)

# Standalone top-level financial statement tables (summary totals only, not segment/operating breakdowns)
_PURE_FIN_STMT_RE = re.compile(
    r"(?:合并资产负债表|母公司资产负债表|合并利润表|母公司利润表|合并现金流量表|母公司现金流量表|"
    r"合并所有者权益变动表|资产总计.*负债合计|流动资产合计.*非流动资产合计|经营活动产生的现金流量净额|"
    r"consolidated\s+balance\s+sheets?|consolidated\s+statements?\s+of\s+(?:operations|income|cash\s+flows|stockholders'?\s+equity)|"
    r"total\s+current\s+assets.*total\s+assets|net\s+cash\s+(?:provided\s+by|used\s+in)\s+operating\s+activities)",
    re.IGNORECASE | re.DOTALL,
)

# Operating / business breakdown tables (T4: preserve even inside financial notes!)
_OPERATING_TABLE_RE = re.compile(
    r"(?:分行业|分产品|分地区|分销售模式|分业务|分部|产销量|产能|产能利用率|在建工程|募投项目|募集资金|"
    r"研发项目|研发投入|前五名客户|前五大客户|主要供应商|毛利率|营业收入构成|合同负债|在手订单|"
    r"by\s+(?:segment|product|geography|region|channel|end\s+market)|disaggregation\s+of\s+revenue|"
    r"segment\s+(?:revenue|operating|results|assets)|capacity|utilization|volume|shipments?|backlog|store\s+count|"
    r"subscribers?|active\s+users?|arpu|gmv|bookings|r&d\s+projects?)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class TableContext:
    """Bound context surrounding a table unit."""

    table_unit_index: int
    title_text: str | None
    unit_scale: str | None
    context_indices: tuple[int, ...]
    is_pure_financial_statement: bool
    is_operating_table: bool


def parse_unit_scale(text: str) -> str | None:
    match = _UNIT_SCALE_RE.search(text)
    if match is None:
        return None
    raw = match.group(1) or match.group(0)
    return " ".join(raw.strip().split())


def is_operating_note_table(text: str, *, surrounding_text: str = "") -> bool:
    """True when a table discloses business/segment/product/capacity/project metrics (T4)."""
    combined = f"{surrounding_text}\n{text}"
    return bool(_OPERATING_TABLE_RE.search(combined))


def is_pure_financial_statement_table(
    text: str,
    *,
    section_role: str = "general",
    surrounding_text: str = "",
) -> bool:
    """True ONLY for standalone top-level financial statements (never drops operating/note breakdowns)."""
    if is_operating_note_table(text, surrounding_text=surrounding_text):
        return False
    combined = f"{surrounding_text}\n{text}"
    if _PURE_FIN_STMT_RE.search(combined):
        return True
    if section_role == "financial_statements":
        # Inside top-level financial statements, dense accounting line items without operating breakdowns.
        accounting_hits = len(
            re.findall(
                r"(?:应收账款|应付账款|未分配利润|资本公积|少数股东权益|递延所得税|流动负债合计|股东权益合计|"
                r"accounts\s+receivable|accounts\s+payable|retained\s+earnings|deferred\s+tax|total\s+liabilities|stockholders'?\s+equity)",
                combined,
                re.IGNORECASE,
            )
        )
        return accounting_hits >= 2
    return False


def _is_table_unit(unit: NarrativeUnit) -> bool:
    return "table" in unit.unit_kind.lower() or unit.coordinates.table_index is not None


def bind_table_contexts(
    units: Sequence[NarrativeUnit],
    section_roles: Sequence[str],
) -> dict[int, TableContext]:
    """Bind nearby title, unit declaration, and footnotes to every table unit."""
    contexts: dict[int, TableContext] = {}
    n = len(units)
    for idx, unit in enumerate(units):
        if not _is_table_unit(unit):
            continue
        ctx_indices: list[int] = []
        title_text: str | None = None
        unit_scale = parse_unit_scale(unit.raw_text)

        # Look back up to 2 short preceding units on the same/adjacent page for table title & unit scale.
        for back in range(1, 3):
            prev_idx = idx - back
            if prev_idx < 0:
                break
            prev = units[prev_idx]
            if _is_table_unit(prev):
                break
            if (
                unit.coordinates.page_number is not None
                and prev.coordinates.page_number is not None
                and unit.coordinates.page_number - prev.coordinates.page_number > 1
            ):
                break
            prev_text = prev.raw_text.strip()
            if len(prev_text) > 180:
                break
            found_scale = parse_unit_scale(prev_text)
            if found_scale and unit_scale is None:
                unit_scale = found_scale
                ctx_indices.append(prev_idx)
            elif len(prev_text) <= 120 and title_text is None:
                title_text = prev_text
                ctx_indices.append(prev_idx)

        # Look forward up to 2 short following units for table footnotes/notes.
        for fwd in range(1, 3):
            next_idx = idx + fwd
            if next_idx >= n:
                break
            nxt = units[next_idx]
            if _is_table_unit(nxt):
                break
            if (
                unit.coordinates.page_number is not None
                and nxt.coordinates.page_number is not None
                and nxt.coordinates.page_number - unit.coordinates.page_number > 1
            ):
                break
            if len(nxt.raw_text) <= 320 and _FOOTNOTE_RE.match(nxt.raw_text.strip()):
                ctx_indices.append(next_idx)
            else:
                break

        surrounding = "\n".join(units[i].raw_text for i in sorted(set(ctx_indices)))
        role = section_roles[idx] if idx < len(section_roles) else "general"
        is_op = is_operating_note_table(unit.raw_text, surrounding_text=surrounding)
        is_fin = is_pure_financial_statement_table(
            unit.raw_text, section_role=role, surrounding_text=surrounding
        )
        contexts[idx] = TableContext(
            table_unit_index=idx,
            title_text=title_text,
            unit_scale=unit_scale,
            context_indices=tuple(sorted(set(ctx_indices))),
            is_pure_financial_statement=is_fin,
            is_operating_table=is_op,
        )
    return contexts
