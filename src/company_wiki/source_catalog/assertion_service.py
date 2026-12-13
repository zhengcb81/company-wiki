"""Source metadata assertion service — append-only identity enrichment for legacy files.

Contracts:
- Immutable: once written, never updated or deleted.
- Correction: new assertion with ``supersedes_assertion_id``.
- Hash-bound: assertion invalidated if content_sha256 changes.
- Only ``verified`` assertions may be consumed by the resolver.
- ``candidate`` assertions exist only as review hints.
- ``verified`` means source identity/extraction quality passes; NOT investment conclusion.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any

from company_wiki.source_contract.source_version import SourceReadError, SourceRef

from .store import CatalogStore, canonical_json
from .assertion_records import (
    get_verified_assertion as get_verified_assertion,
    get_verified_assertion_by_document as get_verified_assertion_by_document,
)
from .assertion_values import (
    SOURCE_FACT_FIELDS as SOURCE_FACT_FIELDS,
    evidence_payload as evidence_payload,
    source_fact_projection as source_fact_projection,
    validate_source_facts as validate_source_facts,
)
from .assertion_writes import (
    ASSERTION_REQUIRED_FIELDS as ASSERTION_REQUIRED_FIELDS,
    ASSERTION_SCHEMA_VERSION as ASSERTION_SCHEMA_VERSION,
    build_assertion,
    prepare_source_fact_write as prepare_source_fact_write,
    require_capture_entity as require_capture_entity,
    write_source_fact_projection as write_source_fact_projection,
)
from .filing_scope_qualification import (
    SOURCE_SCOPE_METHOD as SOURCE_SCOPE_METHOD,
    SOURCE_COVER_SCOPE_METHOD as SOURCE_COVER_SCOPE_METHOD,
    SOURCE_XML_SCOPE_METHOD as SOURCE_XML_SCOPE_METHOD,
    SourceScopeQualification as SourceScopeQualification,
    observed_sec_scope_fields as observed_sec_scope_fields,
    proved_sec_identity as proved_sec_identity,
    proved_sec_issuer as proved_sec_issuer,
    sec_archive_cik as sec_archive_cik,
    sec_original as sec_original,
    source_issuer_identity as source_issuer_identity,
    source_scope_qualification as source_scope_qualification,
)
from .lock import CatalogOperationLock
from .source_reader import SourceVersionReader
from .local_inventory import (LocalPrepareLimits, LocalReadBudget,
                                  metadata_retirement, observe_document, verify_registered_original)
from .resolver import SourceResolver
from .metadata_observation import observe_metadata
from .source_availability import open_source_evidence, capture_source_evidence
from .normalized_meta import canonical_hash


def record_source_facts(catalog: Any, *, ref: Any, facts: dict[str, Any],
                        evidence: dict[str, Any]) -> dict[str, Any]:
    """Verify bytes; append facts and update their query projection atomically.

    Captures stay unchanged. Explicit unknowns survive later corrections. No
    candidate, review receipt, rollout flag or second task store is introduced.
    """

    if not isinstance(ref, SourceRef):
        raise TypeError("ref must be SourceRef")
    validate_source_facts(facts, evidence)
    with CatalogOperationLock(
        catalog.config.catalog_dir,
        operation="source_facts",
        scope_key=f"source:{ref.source_id}",
    ):
        reader = SourceVersionReader(catalog)
        reader.verify_version(ref, purpose="source_export")
        current = reader.describe_version(ref)
        assertion, projection, assertion_id = prepare_source_fact_write(catalog, ref, current, facts, evidence)
        if assertion is not None:
            with catalog.store.fact_write_transaction() as writer:
                write_source_fact_projection(writer, ref, assertion, projection)
        return {"status": "recorded" if assertion is not None else "unchanged",
                "assertion_id": assertion_id, "document_id": ref.document_id, "source_id": ref.source_id}


def _is_live_as_of(as_of_date: str | None) -> bool:
    """True when as_of_date is an exact ISO date on or after today (UTC)."""
    if not isinstance(as_of_date, str):
        return False
    try:
        cutoff = date.fromisoformat(as_of_date)
    except ValueError:
        return False
    return cutoff.isoformat() == as_of_date and cutoff >= datetime.now(tz=timezone.utc).date()


def restore_document_facts(catalog, *, ref, facts=None, evidence=None, retirement_observation,
                           budget=None, fact_replay=None, capture_entity: str | None = None,
                           as_of_date: str | None = None):
    """Verify inactive bytes, supersede facts and restore only verified locations atomically.

    The observation is an optimistic concurrency pin; it does not authorize an
    arbitrary retirement. There is no intermediate fake-active read. If facts
    and evidence are omitted, fact_replay computes them from the one verified
    original buffer under this lock; (None, None) means proven non-relevance.
    """

    if not isinstance(ref, SourceRef):
        raise TypeError("ref must be SourceRef")
    computed = facts is None and evidence is None and fact_replay is not None
    if not computed:
        validate_source_facts(facts, evidence)
    budget = budget or LocalReadBudget(LocalPrepareLimits())
    with CatalogOperationLock(
        catalog.config.catalog_dir,
        operation="local_source_reconcile",
        scope_key=f"source:{ref.source_id}",
    ):
        budget.check()
        observed = observe_document(catalog, ref.document_id, budget=budget)
        if observed != retirement_observation:
            raise SourceReadError("unavailable", "local_observation_changed")
        status = observed["version"]["source_status"]
        if status not in {"active", "retired"} or (status == "retired" and not metadata_retirement(observed)):
            raise SourceReadError("blocked", "retirement_not_metadata_only")
        original = verify_registered_original(catalog, ref, budget=budget)
        if fact_replay is not None:
            replayed_facts, replayed_evidence = fact_replay(original)
            if computed:
                facts, evidence = replayed_facts, replayed_evidence
                if facts is None and evidence is None:
                    return {"status": "not_relevant", "source_ref": ref}
            elif (replayed_facts,replayed_evidence) != (facts,evidence):
                raise SourceReadError("unavailable", "local_fact_observation_changed")
        validate_source_facts(facts, evidence)
        required = {"entity", "market", "security_id", "document_kind"}
        if any(not facts.get(key) for key in required):
            raise SourceReadError("blocked", "local_metadata_incomplete")
        if facts.get("published_date") is None:
            date_proof = evidence.get("published_date", {})
            captured = date_proof.get("availability_capture")
            has_availability = (
                open_source_evidence(date_proof.get("verified_open"), ref) is not None
                or (isinstance(captured, dict)
                    and capture_source_evidence(canonical_json(captured).encode(), ref) is not None)
            )
            if not has_availability and not _is_live_as_of(as_of_date):
                raise SourceReadError("blocked", "publication_date_unknown")
        row = observed["version"]
        metadata = observe_metadata(row["metadata_json"]).metadata
        current = SourceResolver(catalog).project_source_metadata(
            {"source_id": ref.source_id, "metadata": metadata}
        )
        current.update(document_kind=row["document_kind"],
                       published_date=current.get("published_date",row["published_date"]),
                       display_name=current.get("display_name") or current.get("company_name"))
        if capture_entity is not None:
            require_capture_entity(current.get("display_name"), capture_entity)
        assertion, projection, assertion_id = prepare_source_fact_write(
            catalog, ref, current, facts, evidence, capture_entity=capture_entity,
        )
        audit_id = f"restore-{uuid.uuid4().hex}" if status == "retired" else None
        with catalog.store.fact_write_transaction() as writer:
            if observe_document(catalog, ref.document_id, budget=budget) != observed:
                raise SourceReadError("unavailable", "local_observation_changed")
            budget.check()
            if assertion is not None:
                write_source_fact_projection(writer,ref,assertion,projection)
            if status == "retired":
                assert audit_id is not None
                writer.restore_verified_locations(
                    ref.document_id, ref.source_id, tuple(location.location_id for location in original.locations),
                    audit_id=audit_id, created_at=datetime.now(tz=timezone.utc).isoformat(),
                )
            budget.check()
        return {"status":"restored" if audit_id else ("recorded" if assertion is not None else "unchanged"),
                "source_ref":ref, "assertion_id":assertion_id, "restore_audit_id":audit_id,
                "verified_locations":len(original.locations)}


def preview_assertion(
    store: CatalogStore,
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
    provider: str | None = None,
    provider_document_id: str | None = None,
    source_url: str | None = None,
    filing_date: str | None = None,
    evidence_basis: str,
    evidence_json: dict[str, Any] | None = None,
    created_by: str = "cw-2.28-automation",
) -> dict[str, Any]:
    """Generate and write a candidate assertion to the catalog.

    The candidate is written immediately so that it can be later verified or
    rejected by its assertion_id. Candidates are never consumed by the
    resolver — only verified assertions are.
    """
    a = build_assertion(
        source_id=source_id,
        document_id=document_id,
        content_sha256=content_sha256,
        entity=entity,
        market=market,
        security_id=security_id,
        document_kind=document_kind,
        form_type=form_type,
        fiscal_year=fiscal_year,
        fiscal_period=fiscal_period,
        provider=provider,
        provider_document_id=provider_document_id,
        source_url=source_url,
        filing_date=filing_date,
        evidence_basis=evidence_basis,
        evidence_json=evidence_json,
        decision="candidate",
        created_by=created_by,
    )

    store.append_source_assertion(a)
    return a


def verify_assertion(
    store: CatalogStore,
    *,
    assertion_id: str,
    current_sha256: str,
    confirmed_by: str = "cw-2.28-automation",
) -> dict[str, Any]:
    """Promote a candidate assertion to verified (supersedes previous verified if exists)."""
    existing = store.assertions.find(assertion_id)
    if existing is None:
        raise ValueError(f"Assertion not found: {assertion_id}")
    if existing["decision"] != "candidate":
        raise ValueError(f"Assertion {assertion_id} is not a candidate")
    if existing["content_sha256"] != current_sha256:
        raise ValueError("Current content_sha256 does not match assertion")

    # Phase 18.2: a verified correction supersedes the prior active verified
    # assertion on the same (source, document, content) instead of
    # self-superseding its own candidate, so lookups resolve to the latest
    # (GOOGL -> GOOG correction flow).  With no prior verified, keep pointing
    # at the candidate (existing behavior: a promoted candidate cannot be
    # rejected afterwards).
    prior_rows = store.assertions.verified_for_version(
        existing["source_id"], existing["document_id"], current_sha256,
    )
    superseded_ids = {
        r["supersedes_assertion_id"]
        for r in prior_rows
        if r["supersedes_assertion_id"] is not None
    }
    active_prior = [r for r in prior_rows if r["assertion_id"] not in superseded_ids]
    supersedes = active_prior[0]["assertion_id"] if active_prior else assertion_id

    new = build_assertion(
        source_id=existing["source_id"],
        document_id=existing["document_id"],
        content_sha256=current_sha256,
        entity=existing["entity"],
        market=existing["market"],
        security_id=existing["security_id"],
        document_kind=existing["document_kind"],
        form_type=existing["form_type"],
        fiscal_year=existing["fiscal_year"],
        fiscal_period=existing["fiscal_period"],
        period_end=existing["period_end"] if "period_end" in existing.keys() else None,
        provider=existing["provider"],
        provider_document_id=existing["provider_document_id"],
        source_url=existing["source_url"],
        filing_date=existing["filing_date"],
        evidence_basis=existing["evidence_basis"],
        evidence_json=evidence_payload(existing["evidence_json"], assertion_id),
        decision="verified",
        supersedes_assertion_id=supersedes,
        created_by=confirmed_by,
    )

    store.append_source_assertion(new)
    return new


def reject_assertion(
    store: CatalogStore,
    *,
    assertion_id: str,
    reason: str,
    rejected_by: str = "cw-2.28-automation",
) -> dict[str, Any]:
    """Record that a candidate assertion was rejected."""
    existing = store.assertions.find(assertion_id)
    if existing is None:
        raise ValueError(f"Assertion not found: {assertion_id}")
    if existing["decision"] != "candidate":
        raise ValueError(
            f"Assertion {assertion_id} cannot be rejected (decision={existing['decision']})"
        )
    if store.assertions.decision_exists_for(assertion_id):
        raise ValueError(f"Assertion {assertion_id} has already been superseded")

    rejected = build_assertion(
        source_id=existing["source_id"],
        document_id=existing["document_id"],
        content_sha256=existing["content_sha256"],
        entity=existing["entity"],
        market=existing["market"],
        security_id=existing["security_id"],
        evidence_basis=existing["evidence_basis"],
        evidence_json={"rejection_reason": reason},
        decision="rejected",
        supersedes_assertion_id=assertion_id,
        created_by=rejected_by,
    )

    store.append_source_assertion(rejected)
    return rejected


def upsert_verified_assertion(
    store: CatalogStore,
    *,
    source_id: str,
    document_id: str,
    content_sha256: str,
    adapter_id: str,
    adapter_version: str,
    metadata_hash: str,
    normalized: dict,
    created_by: str = "cw-2.28-automation",
) -> dict[str, Any]:
    """WU-402: idempotent verified-assertion upsert.

    Idempotency key = (source_id, content_sha256, adapter_id, adapter_version,
    metadata_hash).  Same key twice => return the existing assertion (no
    duplicate active rows).  Different metadata hash for the same content =>
    a NEW assertion is appended (conflict coexists; history is never
    overwritten).  All writes happen inside one transaction (TX-01).
    """

    if metadata_hash != canonical_hash(normalized):
        raise ValueError(
            "metadata_hash does not match canonical_hash(normalized) — "
            "idempotency key would diverge from the stored value"
        )
    existing = store.assertions.find_normalized(
        source_id, content_sha256, adapter_id, adapter_version, metadata_hash,
    )
    if existing is not None:
        return existing

    evidence = normalized.get("evidence") or {}
    assertion = build_assertion(
        source_id=source_id,
        document_id=document_id,
        content_sha256=content_sha256,
        entity=normalized.get("display_name"),
        market=normalized.get("market"),
        security_id=normalized.get("security_id"),
        document_kind=normalized.get("document_kind"),
        form_type=normalized.get("regulatory_form"),
        fiscal_year=(
            int(normalized["fiscal_year"])
            if str(normalized.get("fiscal_year", "")).isdigit() else None
        ),
        fiscal_period=normalized.get("period_kind"),
        period_end=normalized.get("period_end"),
        provider=normalized.get("provider"),
        provider_document_id=normalized.get("provider_document_id"),
        source_url=normalized.get("source_url"),
        filing_date=normalized.get("filed_at"),
        evidence_basis="v2-normalized",
        evidence_json=evidence,
        decision="verified",
        created_by=created_by,
    )
    assertion["adapter_id"] = adapter_id
    assertion["adapter_version"] = adapter_version
    assertion["normalized_sha256"] = canonical_hash(normalized)
    assertion["normalization_status"] = "capture_ready"
    assertion["visibility_state"] = "shadow"  # never active until cutover

    store.append_source_assertion(assertion)
    return assertion
