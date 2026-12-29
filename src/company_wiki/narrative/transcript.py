"""Transcript and IR Q&A parser with exact replayable locators and Q&A turn pairing."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import re
import unicodedata

from company_wiki.document_model.narrative import DocumentStructure, NarrativeUnit
from company_wiki.source_contract import EvidenceCoordinates, EvidenceSpan

__all__ = [
    "TRANSCRIPT_PARSER_NAME",
    "TRANSCRIPT_PARSER_VERSION",
    "parse_transcript_text",
    "verify_transcript_evidence_spans",
]

TRANSCRIPT_PARSER_NAME = "selective_narrative_parser"
TRANSCRIPT_PARSER_VERSION = "0.4.0"

_TRANSCRIPT_START_RE = re.compile(
    r"^(?:full conference call transcript|prepared remarks|conference call transcript)\s*:?[ \t]*$",
    re.IGNORECASE,
)
_QA_HEADING_RE = re.compile(
    r"^(?:questions?\s*(?:&|and)\s*answers?|q\s*&\s*a(?:\s+session)?|问答环节|互动交流|交流问答)\s*:?[ \t]*$",
    re.IGNORECASE,
)
_TRANSCRIPT_END_RE = re.compile(
    r"^(?:forward-looking statements|disclaimer|copyright(?:\s|$)|about the motley fool)",
    re.IGNORECASE,
)
_SPEAKER_LINE_RE = re.compile(
    r"^(?P<speaker>[^:\n：]{1,64}?)\s*(?:[-—–,，(（]\s*(?P<title>[^:\n：)）]{1,64})[)）]?)?\s*[:：]\s*(?P<body>.+)$"
)
_BARE_QA_PREFIX_RE = re.compile(
    r"^(?P<marker>问\s*\d*|答\s*\d*|Q\s*\d*|A\s*\d*|投资者|分析师|管理层|公司回复|回复)\s*[:：、.]\s*(?P<body>.+)$",
    re.IGNORECASE,
)

_MANAGEMENT_ROLE_RE = re.compile(
    r"(?:^|\b)(?:ceo|cfo|coo|cto|cio|cmo|president|chairman|chairwoman|director|vp|vice\s+president|"
    r"executive|founder|head\s+of|ir|investor\s+relations|treasurer|general\s+manager|"
    r"(?<!asset\s)(?<!wealth\s)(?<!investment\s)(?<!fund\s)management|"
    r"董事长|总经理|总裁|财务总监|董秘|董事会秘书|首席|高管|管理层|公司回复|回复|答)(?:\b|$)",
    re.IGNORECASE,
)
_ANALYST_ROLE_RE = re.compile(
    r"(?:^|\b)(?:analyst|research|investor|capital|securities|partners|asset|fund|morgan|goldman|"
    r"jpmorgan|citigroup|barclays|ubs|bernstein|jefferies|bofa|merrill|credit\s+suisse|hsbc|nomura|"
    r"分析师|研究员|投资者|提问|问|q\d*)(?:\b|$)",
    re.IGNORECASE,
)
_OPERATOR_RE = re.compile(r"^(?:operator|moderator|host|主持人|接线员)$", re.IGNORECASE)


def _unit_id(source_id: str, locator: str, raw_text: str) -> str:
    digest = hashlib.sha256(
        f"{source_id}|{locator}|{raw_text}".encode("utf-8")
    ).hexdigest()
    return f"urn:company-wiki:narrative-unit:sha256:{digest}"


def _classify_speaker_role(speaker: str | None, title: str | None, *, section: str) -> str:
    combined = f"{speaker or ''} {title or ''}".strip()
    if not combined:
        return "management" if section == "prepared_remarks" else "unknown"
    if _OPERATOR_RE.match((speaker or "").strip()):
        return "operator"
    sp = (speaker or "").strip()
    if re.fullmatch(r"(?:问\s*\d*|Q\s*\d*|投资者|分析师)", sp, re.IGNORECASE):
        return "analyst"
    if re.fullmatch(r"(?:答\s*\d*|A\s*\d*|管理层|公司回复|回复)", sp, re.IGNORECASE):
        return "management"
    if _MANAGEMENT_ROLE_RE.search(combined):
        return "management"
    if _ANALYST_ROLE_RE.search(combined):
        return "analyst"
    return "management" if section == "prepared_remarks" else "unknown"


def parse_transcript_text(
    text: str,
    *,
    source_id: str,
    source_sha256: str,
    language: str = "en",
    parser_version: str = TRANSCRIPT_PARSER_VERSION,
) -> DocumentStructure:
    """Parse transcript text into replayable NarrativeUnits with Q&A turn pairing."""
    normalized = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))
    lines = normalized.split("\n")
    line_count = len([ln for ln in lines if ln != ""] if lines and lines[-1] == "" else lines)

    units: list[NarrativeUnit] = []
    section = "prepared_remarks"
    paragraph_index = 0
    current_qa_group: str | None = None
    last_question_unit_id: str | None = None
    qa_pair_seq = 0

    for line_no, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        if _TRANSCRIPT_START_RE.match(stripped):
            continue
        if _QA_HEADING_RE.match(stripped):
            section = "qa"
            continue
        if _TRANSCRIPT_END_RE.match(stripped):
            break

        paragraph_index += 1
        speaker: str | None = None
        speaker_title: str | None = None
        body = stripped

        qa_match = _BARE_QA_PREFIX_RE.match(stripped)
        if qa_match is not None:
            speaker = qa_match.group("marker").strip()
            body = qa_match.group("body").strip()
            section = "qa"
        else:
            sp_match = _SPEAKER_LINE_RE.match(stripped)
            if sp_match is not None:
                cand_speaker = sp_match.group("speaker").strip()
                # Avoid splitting URLs or timestamps (e.g. "http://...", "12:30").
                if not cand_speaker.lower().startswith(("http", "https")) and not cand_speaker.isdigit():
                    speaker = cand_speaker
                    speaker_title = (sp_match.group("title") or "").strip() or None
                    body = sp_match.group("body").strip()

        if not body:
            continue
        role = _classify_speaker_role(speaker, speaker_title, section=section)
        if role == "operator":
            continue

        qa_group_id: str | None = None
        qa_parent_id: str | None = None
        coords = EvidenceCoordinates(
            paragraph_index=paragraph_index,
            char_start=0,
            char_end=len(body),
        )
        uid = _unit_id(source_id, coords.locator(), body)
        if section == "qa":
            if role in {"analyst", "investor_question"}:
                qa_pair_seq += 1
                current_qa_group = f"qa-{qa_pair_seq:03d}"
                qa_group_id = current_qa_group
                last_question_unit_id = uid
            elif role == "management" and current_qa_group is not None:
                qa_group_id = current_qa_group
                qa_parent_id = last_question_unit_id

        units.append(
            NarrativeUnit(
                unit_id=uid,
                source_id=source_id,
                parser_name=TRANSCRIPT_PARSER_NAME,
                parser_version=parser_version,
                coordinates=coords,
                raw_text=body,
                unit_kind="transcript_speaker_block",
                source_role=role,
                language=language,
                metadata={
                    "line_start": line_no,
                    "line_end": line_no,
                    "section": section,
                    "speaker": speaker,
                    "speaker_title": speaker_title,
                    "qa_group_id": qa_group_id,
                    "qa_parent_id": qa_parent_id,
                    "text_char_start": 0,
                    "text_char_end": len(body),
                },
            )
        )

    return DocumentStructure(
        source_id=source_id,
        source_sha256=source_sha256,
        language=language,
        units=tuple(units),
        page_count=0,
        pages_read=0,
        line_count=line_count,
    )


def verify_transcript_evidence_spans(
    text: str,
    *,
    source_id: str,
    source_sha256: str,
    evidence_spans: Sequence[EvidenceSpan],
    language: str = "en",
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Replay transcript text and verify every EvidenceSpan matches exact locator and text."""
    if any(span.source_id != source_id for span in evidence_spans):
        raise ValueError("evidence source_id does not match the requested transcript")
    versions = {span.parser_version for span in evidence_spans}
    if len(versions) > 1:
        raise ValueError("round-trip verification requires one parser version")
    parser_version = next(iter(versions), TRANSCRIPT_PARSER_VERSION)
    parsed = parse_transcript_text(
        text,
        source_id=source_id,
        source_sha256=source_sha256,
        language=language,
        parser_version=parser_version,
    )
    by_locator = {
        unit.coordinates.locator(): (
            unit.raw_text,
            unit.metadata.get("line_start"),
            unit.metadata.get("line_end"),
        )
        for unit in parsed.units
    }
    verified: list[str] = []
    failed: list[str] = []
    for span in evidence_spans:
        actual = by_locator.get(span.locator)
        sv = span.structured_value if isinstance(span.structured_value, Mapping) else {}
        if (
            actual is not None
            and actual[0] == span.raw_text
            and actual[1] == sv.get("line_start")
            and actual[2] == sv.get("line_end")
        ):
            verified.append(span.span_id)
        else:
            failed.append(span.span_id)
    return tuple(verified), tuple(failed)
