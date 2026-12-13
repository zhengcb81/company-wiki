"""Pure source-fact assertion builders shared by canonical commits and assertion updates."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
import uuid

from company_wiki.source_contract.source_version import SourceReadError

from .assertion_records import get_verified_assertion
from .assertion_values import (
    SOURCE_FACT_FIELDS,
    evidence_payload,
    validate_source_facts,
)
from .document_kinds import SOURCE_FACT_KINDS
from .store import canonical_json

if TYPE_CHECKING:
    from .assertion_records import FactWriteTransaction


ASSERTION_SCHEMA_VERSION = "1.0.0"
ASSERTION_REQUIRED_FIELDS = frozenset(
    {"source_id", "document_id", "content_sha256", "evidence_basis", "decision"}
)


def require_capture_entity(known: object, declared: str) -> None:
    """Keep a new capture from assigning an existing original to another issuer."""
    if known not in (None, declared):
        raise SourceReadError("blocked", "source_identity_conflict")


def build_assertion(
    *,
    source_id: str,
    document_id: str,
    content_sha256: str,
    entity: str | None = None,
    market: str | None = None,
    security_id: str | None = None,
    document_kind: str | None = None,
    form_type: str | None = None,
    fiscal_year: int | None = None,
    fiscal_period: str | None = None,
    period_end: str | None = None,
    provider: str | None = None,
    provider_document_id: str | None = None,
    source_url: str | None = None,
    filing_date: str | None = None,
    evidence_basis: str,
    evidence_json: dict[str, Any] | None = None,
    decision: str,
    supersedes_assertion_id: str | None = None,
    created_by: str,
) -> dict[str, Any]:
    return {
        "assertion_id": f"sa-{uuid.uuid4().hex}",
        "source_id": source_id,
        "document_id": document_id,
        "entity": entity,
        "market": market,
        "security_id": security_id,
        "document_kind": document_kind,
        "form_type": form_type,
        "fiscal_year": fiscal_year,
        "fiscal_period": fiscal_period,
        "period_end": period_end,
        "provider": provider,
        "provider_document_id": provider_document_id,
        "source_url": source_url,
        "filing_date": filing_date,
        "content_sha256": content_sha256,
        "evidence_basis": evidence_basis,
        "evidence_json": canonical_json(evidence_json or {}),
        "decision": decision,
        "supersedes_assertion_id": supersedes_assertion_id,
        "created_at": datetime.now(tz=timezone.utc).isoformat(),
        "created_by": created_by,
        "schema_version": ASSERTION_SCHEMA_VERSION,
    }


def prepare_source_fact_write(
    catalog: Any,
    ref: Any,
    current: Any,
    facts: Any,
    evidence: Any,
    *,
    assertion_store: Any = None,
    capture_evidence: Any = None,
    capture_entity: str | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any], str]:
    """One semantic correction builder shared by active updates and atomic restoration."""
    prior = get_verified_assertion(
        assertion_store or catalog.reader,
        ref.source_id,
        ref.content_sha256,
        reader="steady",
    )
    if capture_entity is not None and prior is not None:
        require_capture_entity(prior["entity"], capture_entity)
    previous_evidence = (
        evidence_payload(prior["evidence_json"], prior["assertion_id"]) if prior else {}
    )
    patch = dict(previous_evidence.get("source_fact_patch") or {})
    field_evidence = dict(previous_evidence.get("source_fact_evidence") or {})
    patch.update(facts)
    field_evidence.update(evidence)
    validate_source_facts(patch, field_evidence)
    assembled_evidence = {
        **previous_evidence,
        "source_fact_patch": patch,
        "source_fact_evidence": field_evidence,
    }
    if capture_evidence is not None:
        prior_commit = previous_evidence.get("canonical_commit")
        if prior_commit is not None and prior_commit != capture_evidence:
            prior_history = previous_evidence.get("canonical_commit_history")
            if prior_history is not None and not isinstance(prior_history, list):
                raise ValueError("canonical_commit_history must be a list")
            history = list(prior_history) if prior_history else []
            if prior_commit not in history:
                history.append(prior_commit)
            assembled_evidence["canonical_commit_history"] = history
        assembled_evidence["canonical_commit"] = capture_evidence

    def semantic_evidence(value: dict[str, Any]) -> dict[str, Any]:
        fields = value.get("source_fact_evidence") or {}
        return {
            "source_fact_patch": value.get("source_fact_patch"),
            "source_fact_evidence": {
                key: {k: v for k, v in proof.items() if k != "observed_at"}
                for key, proof in fields.items()
            },
        }

    if (
        prior
        and prior["evidence_basis"] == "source-facts"
        and semantic_evidence(previous_evidence) == semantic_evidence(assembled_evidence)
    ):
        return None, {}, prior["assertion_id"]
    values = {key: current.get(key) for key in SOURCE_FACT_FIELDS}
    values["entity"] = current.get("display_name")
    if prior:
        for key in SOURCE_FACT_FIELDS - {"published_date"}:
            if values.get(key) is None and key in prior:
                values[key] = prior[key]
    values.update(patch)
    assertion = build_assertion(
        source_id=ref.source_id,
        document_id=ref.document_id,
        content_sha256=ref.content_sha256,
        **{
            key: value
            for key, value in values.items()
            if key not in {"published_date", "language", "title"}
        },
        evidence_basis="source-facts",
        evidence_json=assembled_evidence,
        decision="verified",
        supersedes_assertion_id=prior["assertion_id"] if prior else None,
        created_by="automated-source-facts",
    )
    assertion.update(published_at=values["published_date"], language=values["language"])
    projection: dict[str, Any] = {}
    if "document_kind" in facts:
        projection.update(
            document_kind=facts["document_kind"],
            source_type=SOURCE_FACT_KINDS[facts["document_kind"]],
        )
    if "published_date" in facts:
        projection["published_date"] = facts["published_date"]
    if facts.get("title") is not None:
        projection["title"] = facts["title"]
    return assertion, projection, assertion["assertion_id"]


def write_source_fact_projection(
    writer: FactWriteTransaction, ref: Any, assertion: dict[str, Any], projection: dict[str, Any]
) -> None:
    """Persist the validated facts through a capability bound to this transaction."""
    writer.append_projection(ref.document_id, assertion, projection)


__all__ = [
    "ASSERTION_REQUIRED_FIELDS",
    "ASSERTION_SCHEMA_VERSION",
    "build_assertion",
    "prepare_source_fact_write",
    "require_capture_entity",
    "write_source_fact_projection",
]
