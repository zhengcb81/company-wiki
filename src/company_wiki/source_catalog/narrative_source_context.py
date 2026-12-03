"""Source discourse/complement roles, distinct from matrix syntax and facts.

This is a closed grammar of reporting and rhetorical roles, not a vocabulary
of companies, industries or approved business verbs. Unknown content stays
unresolved; it is not evidence of an operation or of a financial-only source.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from collections.abc import Callable
import re

from company_wiki.document_understanding.operating_states.assertion_roles import (
    AssertionRole, STATE_HEAD_PATTERN, abstract_source_argument, generic_source_predicate,
    source_argument_payload, source_argument_purpose,
)
from company_wiki.document_understanding import observe_source_discourse
from company_wiki.resource_budget import WorkBudget
from company_wiki.document_understanding.statement_grammar import StatementObservation

from .narrative_business_meaning import BUSINESS_OBJECT_PATTERN
from .narrative_reporting_rules import arithmetic_presentation


# Conservative upper envelope of regex visits, not a wall-clock multiplier:
# bounded arithmetic/name/meta guards, objective/principle/abstract/courtesy,
# then the cached matrix's nominal complement. Mutually exclusive branches
# return early; no source clause is sent to this preparation twice.
SOURCE_CONTEXT_SCAN_PASSES = 12
# Existing prepared argument strings may overlap. Charge their actual total
# length, not merely one full-clause pass, before relevance scans consume them.
SOURCE_TARGET_SCAN_PASSES = 8
# For a specific action's otherwise unknown argument, charge the separate
# purpose scan and the existing operating head observations.
_SOURCE_ACTION_ARGUMENT_SCAN_PASSES = 6


@dataclass(frozen=True)
class SourceClauseContext:
    status: str = 'candidate'
    reason: str = ''
    objective_operator: bool = False
    objective_end: int | None = None
    complement_observed: bool = False
    relevant: bool = False
    source_scope: bool = False


_PAGE_NAME = re.compile(r'^\s*\d{1,4}\s+[^。.!?;；\n]{1,80}'
                        r'(?:有限公司|有限责任公司|股份公司|控股公司|集团公司)\s*$')
_METATEXT_SUBJECT = re.compile(r'^\s*(?:(?:the|these|those)\s+)?'
    r'(?:words?|terms?|names?|labels?)\b|^\s*[^,，。;!?]{0,30}(?:名称|术语|字词)', re.I)
_METATEXT_PREDICATE = re.compile(r'\b(?:appear\w*|list\w*|mention\w*|refer\w*)\b|列于|列在|载于', re.I)
_METATEXT_OBJECT = re.compile(r'\b(?:glossar\w*|index|lists?|terms?)\b|索引|词汇表|术语表', re.I)
# An effort/commitment operator does not turn its abstract purpose into a
# business action. Concrete unfamiliar complements remain candidates below.
_OBJECTIVE = re.compile(r'\b(?:striv\w*|aspir\w*|aim(?:s|ed|ing)?|committed\s+to|'
                         r'efforts?\s+to)\b|努力|争取|坚持', re.I)
_PRINCIPLE = re.compile(r'^(?P<content>.+?)的(?:原则|理念|愿景)$')
def source_clause_context(value: str, role: AssertionRole, *,
                          work_budget: WorkBudget | None = None) -> SourceClauseContext:
    """Observe a prepared clause's discourse purpose once, before fallbacks.

    Typed independent content retains its own authority. A generic effort is
    not negative by itself: only a closed principle/courtesy envelope can be
    settled without the matrix/complement observation.
    """
    if role.independent_payload is False:
        return SourceClauseContext('context', 'source_generic_objective')
    if work_budget is not None:
        work_budget.charge(len(value))
    objective = _OBJECTIVE.search(value)
    if role.independent_payload is True and not objective:
        return SourceClauseContext()
    if work_budget is not None:
        work_budget.charge((SOURCE_CONTEXT_SCAN_PASSES - 1) * len(value))
    if arithmetic_presentation(value):
        return SourceClauseContext('context', 'source_arithmetic_presentation')
    if _PAGE_NAME.fullmatch(value):
        return SourceClauseContext('context', 'source_page_name')
    subject = _METATEXT_SUBJECT.search(value)
    if subject and (predicate := _METATEXT_PREDICATE.search(value, subject.end())):
        if _METATEXT_OBJECT.search(value, predicate.end()):
            return SourceClauseContext('context', 'source_metatext')
    discourse = observe_source_discourse(value)
    if discourse.courtesy_only:
        return SourceClauseContext('context', 'source_courtesy')
    if objective:
        target = value[objective.end():].strip(' .。!?！?;；')
        principle = _PRINCIPLE.fullmatch(target)
        if principle:
            content = ''.join(re.sub(r'^(?:可|能|会|将)', '', part.strip())
                              for part in re.split('[、,，]', principle['content']))
            if abstract_source_argument(content):
                return SourceClauseContext('context', 'source_generic_principle')
        if (discourse.courtesy_start is not None
                and discourse.courtesy_start < objective.start()):
            # A concrete independently observed operation was handled above;
            # a courtesy followed only by an unproved effort is not its proof.
            return SourceClauseContext('unresolved', 'source_courtesy_objective_unproved')
    return SourceClauseContext(objective_operator=objective is not None,
                               objective_end=objective.end() if objective else None)


def statement_complement_context(value: str, role: AssertionRole,
                                 observation: StatementObservation, *,
                                 prepared: SourceClauseContext,
                                 quantified_argument: Callable[[str], bool] | None = None,
                                 require_bound_content: bool = False,
                                 work_budget: WorkBudget | None = None) -> SourceClauseContext:
    """Consume one charged syntax observation; never run the tagger again."""
    if prepared.complement_observed:
        return prepared
    prepared = replace(prepared, complement_observed=True)
    if role.independent_payload is True and not prepared.objective_operator:
        return prepared
    if (observation.reason == 'statement_grammar_ambiguous'
            and (prepared.objective_operator or role.operating)):
        return replace(prepared, status='unresolved', reason='source_payload_unresolved')
    if not observation.independent:
        return prepared
    # Membership alone describes a relationship, not its economic relevance.
    # A prepared business head/function is a relevance observation even when
    # its unfamiliar members are not independent typed event proof. Otherwise
    # preserve the unresolved original without claiming a summary anchor.
    if observation.weak_relation and not role.operating:
        return replace(prepared, status='unresolved', reason='source_membership_relevance_unproved')
    arguments = observation.argument_scopes
    generic_function = any(scope.attachment != 'application' and generic_source_predicate(scope.predicate)
                           for scope in arguments)
    if prepared.objective_operator or role.operating or generic_function or require_bound_content:
        payloads: dict[str, bool | None] = {}
        specific_actions = set()
        for scope in arguments:
            direct = scope.attachment == 'complement'
            if require_bound_content and not direct:
                continue
            argument = ' '.join((*scope.argument_modifiers, *scope.argument_nominals))
            if argument and argument not in payloads:
                if work_budget is not None:
                    work_budget.charge(SOURCE_TARGET_SCAN_PASSES * len(argument))
                payloads[argument] = source_argument_payload(argument)
            if argument and direct and not generic_source_predicate(scope.predicate):
                specific_actions.add(argument)
        if any(payload is True for payload in payloads.values()):
            return prepared
        if quantified_argument is not None and any(scope.argument_quantifiers
                and quantified_argument(' '.join(scope.argument_nominals)) for scope in arguments):
            return replace(prepared, status='unresolved', reason='source_goal_quantity_unresolved', relevant=True)
        if payloads and all(payload is False for payload in payloads.values()):
            return replace(prepared, status='context', reason='source_abstract_objective')
        # A generic subject or function supplies no relevance to an unknown
        # object. A finite action may retain a named domain argument, but the
        # operating head must belong to that same complement.
        if not prepared.objective_operator and role.operating:
            unknown_actions = [argument for argument in payloads
                               if argument in specific_actions and payloads[argument] is None]
            if work_budget is not None:
                work_budget.charge(_SOURCE_ACTION_ARGUMENT_SCAN_PASSES * sum(map(len, unknown_actions)))
            if any(source_argument_purpose(argument) == 'unknown'
                   and (BUSINESS_OBJECT_PATTERN.search(argument) or STATE_HEAD_PATTERN.search(argument))
                   for argument in unknown_actions):
                return prepared
        return replace(prepared, status='unresolved', reason='source_payload_unresolved')
    return prepared
