"""Lightweight stdlib clause-boundary observer (no NLTK/Jieba weights, no 4096-char cap)."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import re
from typing import TYPE_CHECKING

from .predicate_arguments import PredicateArgumentScope

if TYPE_CHECKING:
    from company_wiki.resource_budget import WorkBudget

STATEMENT_GRAMMAR_VERSION = "statement-grammar/5-stdlib"
MAX_STATEMENT_CHARS = 0  # No artificial character truncation gate (R7).
MAX_STATEMENT_TOKENS = 0
STATEMENT_GRAMMAR_WORK_PER_CHAR = 1

_CN = re.compile(r"[\u3400-\u9fff]")
_EN_AUXILIARY = r"(?:am|is|are|was|were|do|does|did|has|have|had|can|could|will|would|shall|should|may|might|must)"
_EN_INTERROGATIVE = re.compile(
    r"\s*(?:" + _EN_AUXILIARY + r"\b|"
    r"(?:what|when|where|why|how|who|whom|which|whose)\b"
    r"(?:\s+(?:many|much|long|often|soon|far))?\s+" + _EN_AUXILIARY + r"\b)",
    re.I,
)
_EN_WH_START = re.compile(r"\s*(?:what|when|where|why|how|who|whom|which|whose|whether)\b", re.I)
_EN_WORD = re.compile(r"[A-Za-z]+(?:[-'][A-Za-z]+)*")
_CN_WEAK_VERBS = ("包括", "包含", "涵盖", "覆盖")
_EN_WEAK_VERBS = re.compile(r"\b(?:includ(?:e|es|ed|ing)|compris(?:e|es|ed|ing)|cover(?:s|ed|ing)?|consist(?:s|ed|ing)?)\b", re.I)


@dataclass(frozen=True)
class StatementObservation:
    status: str
    reason: str
    argument_nominals: tuple[str, ...] = ()
    weak_relation: bool = False
    argument_scopes: tuple[PredicateArgumentScope, ...] = ()

    @property
    def independent(self) -> bool:
        return self.status == "independent"


def english_question_start(text: str) -> bool:
    return _EN_INTERROGATIVE.match(text) is not None


def observe_english_statement_boundary(
    text: str,
    *,
    work_budget: WorkBudget | None = None,
    prepared: StatementObservation | None = None,
) -> StatementObservation | None:
    if english_question_start(text):
        return StatementObservation("fragment", "interrogative_scope")
    if _EN_WH_START.match(text):
        return prepared if prepared is not None else observe_statement(text, work_budget=work_budget)
    return None


def resource_identity() -> str:
    return sha256(STATEMENT_GRAMMAR_VERSION.encode("utf-8")).hexdigest()


def observe_statement(
    text: str,
    *,
    work_budget: WorkBudget | None = None,
    lexical_boundaries: tuple[int, ...] = (),
) -> StatementObservation:
    del lexical_boundaries
    stripped = text.strip()
    if not stripped:
        return StatementObservation("fragment", "empty_clause")
    if ":" in stripped or "：" in stripped:
        return StatementObservation("fragment", "enumeration_scope")
    if stripped.endswith(("?", "？")) or english_question_start(stripped):
        return StatementObservation("fragment", "interrogative_scope")
    if work_budget is not None:
        work_budget.charge(len(stripped) + 1)
    if _CN.search(stripped):
        han_count = len(_CN.findall(stripped))
        if han_count < 4:
            return StatementObservation("fragment", "no_matrix_predicate")
        weak = any(verb in stripped for verb in _CN_WEAK_VERBS)
        return StatementObservation("independent", "subject_predicate", (), weak, ())
    words = _EN_WORD.findall(stripped)
    if len(words) < 3:
        return StatementObservation("fragment", "no_matrix_predicate")
    weak = _EN_WEAK_VERBS.search(stripped) is not None
    return StatementObservation("independent", "subject_predicate", (), weak, ())


__all__ = [
    "StatementObservation",
    "english_question_start",
    "observe_english_statement_boundary",
    "observe_statement",
    "resource_identity",
]
