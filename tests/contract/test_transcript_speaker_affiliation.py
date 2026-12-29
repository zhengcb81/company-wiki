"""Speaker affiliation, Q&A turn grouping, and deterministic replay contracts."""

from __future__ import annotations

import hashlib

import pytest

from company_wiki.source_catalog.narrative_evidence import (
    parse_transcript_text,
    select_narrative_evidence,
    verify_transcript_evidence_spans,
)
from company_wiki.source_contract import source_id_for_sha256

PEOPLE = (
    ("Alex Rivera", "Westshore Research"),
    ("Priya Shah", "Goldman Securities"),
    ("Jordan Lee", "Independent Research"),
    ("Chris Jones", "Southgate Capital"),
    ("Robin Khan", "Morgan Asset Management"),
    ("Dana Morris", "Longview Partners"),
)


def parse(text: str):
    sha = hashlib.sha256(text.encode()).hexdigest()
    return parse_transcript_text(
        text,
        source_id=source_id_for_sha256(sha),
        source_sha256=sha,
    )


def call(qa: str) -> str:
    return (
        "Full Conference Call Transcript\n"
        "Jane Doe -- CEO: We launched a new sensor and expanded overseas supply.\n"
        "Questions and Answers\n"
        + qa
        + "\nDisclaimer: Forward-looking statements apply."
    )


def containing(parsed, text: str):
    units = [u for u in parsed.units if text in u.raw_text]
    assert len(units) == 1
    return units[0]


@pytest.mark.parametrize("name,affiliation", PEOPLE)
def test_comma_affiliation_question_retains_analyst_and_pairs_with_management(
    name: str, affiliation: str
):
    parsed = parse(
        call(
            f"Operator: Our next question is from {name}.\n"
            f"{name}, {affiliation}: Has the new sensor completed validation?\n"
            "Jane Doe -- CEO: Customer validation is not completed."
        )
    )
    question = containing(parsed, "Has the new sensor completed validation?")
    answer = containing(parsed, "Customer validation is not completed.")
    assert question.source_role == "analyst"
    assert question.metadata["speaker"] == name
    assert question.metadata["speaker_title"] == affiliation
    assert question.metadata["qa_group_id"] is not None
    assert question.metadata["qa_group_id"] == answer.metadata["qa_group_id"]
    assert answer.metadata["qa_parent_id"] == question.unit_id
    assert answer.source_role == "management"


def test_six_questions_keep_six_distinct_qa_groups_and_replay_cleanly():
    rows = []
    for i, (name, firm) in enumerate(PEOPLE):
        rows += [
            f"Operator: The next question is from {name}.",
            f"{name}, {firm}: When will new product {i} complete validation?",
            f"Jane Doe -- CEO: Product {i} validation is planned, not complete.",
        ]
    text = call("\n".join(rows))
    parsed = parse(text)
    groups = []
    for i, (name, _) in enumerate(PEOPLE):
        q = containing(parsed, f"When will new product {i} complete validation?")
        a = containing(parsed, f"Product {i} validation is planned, not complete.")
        assert q.metadata["speaker"] == name and q.source_role == "analyst"
        assert a.source_role == "management"
        assert q.metadata["qa_group_id"] == a.metadata["qa_group_id"]
        groups.append(q.metadata["qa_group_id"])
    assert len(set(groups)) == 6
    assert {
        u.metadata["qa_group_id"]
        for u in parsed.units
        if u.metadata["qa_group_id"] is not None
    } == set(groups)
    selection = select_narrative_evidence(
        parsed, title="New company earnings call", existing_kind="investor_call_transcript"
    )
    assert selection.evidence_spans
    verified, failed = verify_transcript_evidence_spans(
        text,
        source_id=parsed.source_id,
        source_sha256=parsed.source_sha256,
        evidence_spans=selection.evidence_spans,
    )
    assert len(verified) == len(selection.evidence_spans) and not failed


def test_comma_title_starts_prepared_management_turn_and_excludes_operator():
    text = (
        "Full Conference Call Transcript\n"
        "Operator: Welcome to the call.\n"
        "Jane Doe, Chief Executive Officer: We launched a new sensor overseas.\n"
        "Disclaimer: Safe harbor."
    )
    parsed = parse(text)
    assert not parsed.errors
    assert all(u.source_role != "operator" for u in parsed.units)
    unit = containing(parsed, "We launched a new sensor overseas.")
    assert unit.source_role == "management"
    assert unit.metadata["speaker"] == "Jane Doe"
    assert unit.metadata["speaker_title"] == "Chief Executive Officer"
