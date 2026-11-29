"""Source-owned scope qualification; scan declarations never prove writer origin."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
from types import SimpleNamespace
from typing import Any

from company_wiki.source_contract.source_version import SourceReadError

from .acquisition_journal import AcquisitionAttempt, AcquisitionJournal, verified_download_attempt
from .assertion_records import get_verified_assertion
from .assertion_values import evidence_payload, validate_source_facts
from .filing_scope_qualification import (
    observed_sec_scope_fields, proved_sec_issuer, proved_sec_identity, sec_original,
)
from .source_request import SourceRequest
from .store import canonical_json


class ScopeRelation(str, Enum):
    MATCH = "match"
    NOT_RELEVANT = "not_relevant"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class SourceScope:
    facts: dict[str, Any]
    evidence: dict[str, Any]
    authority: str

    def identity(self):
        if not all(self.facts.get(key) for key in ("entity", "market", "security_id")):
            return None
        primary = self.evidence.get("entity") or {}
        cik = primary.get("primary_cik")
        return SimpleNamespace(canonical_name=self.facts["entity"], market=self.facts["market"],
            security_id=self.facts["security_id"], ticker=self.facts["security_id"],
            identifiers={"cik": cik} if isinstance(cik, str) and cik.isdigit() else {},
            source_record_id=primary.get("issuer_record_id"))


def _same(left, right):
    return " ".join(str(left).split()).casefold() == " ".join(str(right).split()).casefold()


def scope_relatedness(scope: SourceScope, request: SourceRequest) -> ScopeRelation:
    """A known different period is irrelevant; an unproven identity is not an empty lake."""
    if scope.authority not in {"source-facts", "source-facts-partial", "historical-canonical-request"}:
        return ScopeRelation.UNKNOWN
    facts = scope.facts
    for key in ("entity", "market", "security_id"):
        expected = getattr(request, key)
        actual = facts.get(key)
        if expected is not None and (actual is None or not _same(expected, actual)):
            return ScopeRelation.UNKNOWN
    if not facts.get("document_kind"):
        return ScopeRelation.UNKNOWN
    for key in ("document_kind", "fiscal_year", "fiscal_period", "form_type",
                "provider", "provider_document_id", "language"):
        expected = getattr(request, key)
        actual = facts.get(key)
        from .document_kinds import document_kind_matches
        matches=document_kind_matches(expected,actual) if key == 'document_kind' and expected is not None and actual is not None else _same(expected,actual)
        if expected is not None and actual is not None and not matches:
            return ScopeRelation.NOT_RELEVANT
    if scope.authority == 'source-facts-partial':
        return ScopeRelation.UNKNOWN
    if any(getattr(request, key) is not None and facts.get(key) is None
           for key in ("fiscal_year", "fiscal_period", "form_type", "provider",
                       "provider_document_id", "language")):
        return ScopeRelation.UNKNOWN
    return ScopeRelation.MATCH


def _budgeted_journal_lines(stream, budget):
    """Yield physical lines under the caller's real byte and time limits."""
    line = bytearray()
    while True:
        budget.check()
        chunk = stream.read(min(65536, budget.max_bytes - budget.bytes_read + 1))
        if not chunk:
            break
        stop = budget.charge(len(chunk))
        if stop:
            raise SourceReadError("unavailable", stop)
        parts = chunk.split(b"\n")
        for part in parts[:-1]:
            budget.check()
            line.extend(part)
            yield line
            line = bytearray()
        line.extend(parts[-1])
    if line:
        yield line


class HistoricalCaptureScopes:
    """Read historical proof once within the active local resource budget."""
    def __init__(self, catalog, budget):
        self.catalog, self.budget = catalog, budget
        self._attempts: dict[str, list[AcquisitionAttempt]] | None = None

    def _read(self):
        if self._attempts is not None:
            return self._attempts
        path = AcquisitionJournal(self.catalog.config.catalog_dir).path
        attempts: dict[str, list[AcquisitionAttempt]] = {}
        self.budget.check()
        try:
            with path.open("rb", buffering=0) as stream:
                for raw in _budgeted_journal_lines(stream, self.budget):
                    attempt = verified_download_attempt(raw)
                    if attempt is not None and attempt.content_sha256 is not None:
                        attempts.setdefault(attempt.content_sha256, []).append(attempt)
        except FileNotFoundError:
            pass
        except OSError as original_error:
            raise SourceReadError("unavailable", "local_journal_unreadable") from original_error
        self._attempts = attempts
        return attempts

    def scope(self, ref, document):
        metadata = document.get("metadata") or {}
        capture = metadata.get("acquisition") if isinstance(metadata, dict) else None
        if not isinstance(capture, dict) or not isinstance(capture.get("request"), dict):
            return None
        try:
            request = SourceRequest(**capture["request"])
        except (TypeError, ValueError):
            return None
        candidate = capture.get("candidate")
        receipt = capture.get("receipt")
        if not isinstance(candidate, dict) or not isinstance(receipt, dict):
            return None
        if (capture.get("request_id") != request.request_id
            or capture.get("content_sha256") != ref.content_sha256
            or receipt.get("content_sha256") != ref.content_sha256
            or receipt.get("byte_size") != ref.byte_size
            or receipt.get("mime_type") != ref.mime_type):
            return None
        for item in self._read().get(ref.content_sha256, ()):
            if item.request_id != request.request_id:
                continue
            keys = ("candidate_id", "provider", "provider_document_id", "source_url")
            observed = {key: getattr(item, key) for key in keys}
            if not all(value and value == candidate.get(key) == receipt.get(key) for key, value in observed.items()):
                continue
            facts = {key:value for key,value in request.identity_dict().items()
                     if key in {"entity","market","security_id","document_kind","form_type",
                                "fiscal_year","fiscal_period","provider","provider_document_id","language"}
                     and value is not None}
            return SourceScope(facts, {}, "historical-canonical-request")
        return None


def source_scope_from_verified_assertion(ref, prior, *, market=None) -> SourceScope | None:
    """Project fields of the active exact assertion, excluding scan metadata."""
    if prior and prior["document_id"] == ref.document_id and prior["evidence_basis"] == "source-facts":
        payload = evidence_payload(prior["evidence_json"], prior["assertion_id"])
        facts, evidence = payload.get("source_fact_patch"), payload.get("source_fact_evidence")
        if not isinstance(facts, dict) or not isinstance(evidence, dict):
            raise ValueError("source facts must be a nonempty object of known fields")
        validate_source_facts(facts, evidence)
        if sec_original(ref, facts.get("market") or market, facts.get("document_kind")):
            if proved_sec_issuer(ref, facts, facts, evidence) is None:
                if proved_sec_identity(ref,facts,facts,evidence) is None:
                    return SourceScope({}, {}, "primary-original-required")
                return SourceScope(observed_sec_scope_fields(ref,facts,evidence),evidence,'source-facts-partial')
            from .document_kinds import sec_primary_document_kind
            facts={**facts,'document_kind':sec_primary_document_kind(facts['form_type'])}
        commit = payload.get("canonical_commit")
        if commit is not None:
            valid = isinstance(commit,dict)
            if valid:
                digest = hashlib.sha256(canonical_json(
                    {k:v for k,v in commit.items() if k != "sha256"}).encode()).hexdigest()
                receipt = commit.get("receipt") or {}
                valid = (commit.get("owner") == "CanonicalSourceWriter"
                    and commit.get("schema_version") == "1.0" and commit.get("sha256") == digest
                    and isinstance(receipt,dict)
                    and (receipt.get("content_sha256"),receipt.get("byte_size"),receipt.get("mime_type"))
                        == (ref.content_sha256,ref.byte_size,ref.mime_type)
                    and all(proof.get("commit_sha256") == digest for proof in evidence.values()
                            if proof.get("extraction_method") == "provider-metadata-import/1"))
            if not valid:
                raise SourceReadError("blocked","canonical_capture_binding_conflict")
        return SourceScope(facts, evidence, "source-facts")
    return None


def qualified_source_scope(catalog, ref, document, *, historical=None) -> SourceScope:
    """Only a source-layer verified row or genuine historical commit may qualify scope."""
    metadata = document.get("metadata") or {}
    capture = metadata.get("acquisition") if isinstance(metadata, dict) else {}
    market = capture.get("market") if isinstance(capture, dict) else None
    prior = get_verified_assertion(catalog.reader, ref.source_id, ref.content_sha256, reader="steady")
    observed = source_scope_from_verified_assertion(ref, prior, market=market)
    if observed is not None:
        return observed
    if sec_original(ref, market, document.get("document_kind")):
        return SourceScope({}, {}, "primary-original-required")
    if historical is not None:
        known = historical.scope(ref, document)
        if known is not None:
            return known
    return SourceScope({}, {}, "unverified-declaration")
