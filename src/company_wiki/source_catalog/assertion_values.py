"""Validate and project asserted source facts without the assertion writer."""

from collections.abc import Mapping
from datetime import date
import json
import re
from typing import Any
from urllib.parse import urlsplit

from company_wiki.catalog_storage import canonical_json

from .document_kinds import SOURCE_FACT_KINDS


def evidence_payload(raw: Any, assertion_id: str) -> dict[str, Any]:
    """F-B10R2-MISSINGFILE family, site 2 (owner instruction 2026-09-18).

    `upsert_verified_assertion` copies an existing assertion's evidence forward, and the
    parse used to be bare: a malformed `evidence_json` column escaped as a JSONDecodeError
    from a service whose refusals are named `ValueError`s.  Copying a value we cannot read
    would also be wrong - the new assertion would carry evidence nobody verified - so this
    fails closed by name, and it never raises an unnamed parse error.
    """
    try:
        payload = json.loads(raw or "{}")
    except (json.JSONDecodeError, TypeError, RecursionError, UnicodeDecodeError) as exc:
        raise ValueError(
            f"assertion {assertion_id} has an unreadable evidence_json "
            f"({type(exc).__name__}); refusing to copy unverified evidence forward"
        ) from exc
    if not isinstance(payload, dict):
        raise ValueError(
            f"assertion {assertion_id} evidence_json is not an object; refusing to copy it"
        )
    return payload


SOURCE_FACT_FIELDS = frozenset({
    "entity", "market", "security_id", "document_kind", "published_date",
    "source_url", "provider", "provider_document_id", "filing_date",
    "fiscal_year", "fiscal_period", "period_end", "language", "title", "form_type",
})


_LISTING_FACT_IDENTIFIERS = {
    "market": re.compile(r"(?:[A-Z]{2}|[A-Z0-9]{4})"),
    "security_id": re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,63}"),
}


def source_fact_identifier_matches(field: str, value: Any) -> bool:
    """Check identifier shape without granting provider coverage or identity."""
    return value is None or (
        isinstance(value, str) and _LISTING_FACT_IDENTIFIERS[field].fullmatch(value) is not None
    )


def official_capture_facts(
    metadata: Mapping[str, Any], content_sha256: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Bind the single-subject official declaration to the exact original."""
    facts = {key: metadata[key] for key in SOURCE_FACT_FIELDS if key in metadata}
    facts["provider"] = "official"
    evidence = {
        key: {"locator": "official-import-declaration:/" + key, "value": value,
              "content_sha256": content_sha256}
        for key, value in facts.items()
    }
    return facts, evidence


def validate_source_facts(facts: dict[str, Any], evidence: dict[str, Any]) -> None:
    if not isinstance(facts, dict) or not facts or not set(facts) <= SOURCE_FACT_FIELDS:
        raise ValueError("source facts must be a nonempty object of known fields")
    if not isinstance(evidence, dict) or set(evidence) != set(facts):
        raise ValueError("each changed fact needs matching field evidence")
    for key, value in facts.items():
        if key == "fiscal_year":
            if value is not None and (type(value) is not int or not 1900 <= value <= 9999):
                raise ValueError("fiscal_year must be an integer year or unknown")
        elif value is not None and (not isinstance(value, str) or not value.strip() or value != value.strip() or len(value) > 2048):
            raise ValueError(f"{key} must be trimmed nonempty text or unknown")
        if key in {"published_date", "filing_date", "period_end"} and value is not None:
            if len(value) != 10 or date.fromisoformat(value).isoformat() != value:
                raise ValueError(f"{key} must be an ISO date")
        if key == "document_kind" and value not in SOURCE_FACT_KINDS:
            raise ValueError("unknown document kind")
        if key == "market" and not source_fact_identifier_matches(key, value):
            raise ValueError("unknown market")
        if key == "security_id" and not source_fact_identifier_matches(key, value):
            raise ValueError("security_id must be a code, not a display name or path")
        if key == "source_url" and value is not None:
            parsed = urlsplit(value)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError("source_url must be a public HTTP URL")
        observation = evidence[key]
        if not isinstance(observation, dict) or not isinstance(observation.get("locator"), str) or not observation["locator"].strip():
            raise ValueError(f"{key} has no field locator")
        if "value" not in observation or observation["value"] != value:
            raise ValueError(f"{key} disagrees with its field evidence")
    canonical_json(evidence).encode("utf-8")  # Validate JSON without a second representation quota.


def source_fact_projection(row: Any, *, document_id: str) -> dict[str, Any]:
    """Indexed single-source facts for scan projection; no discovery or raw reads."""
    if row is None or row["evidence_basis"] != "source-facts":
        return {}
    evidence = evidence_payload(row["evidence_json"], document_id)
    patch = evidence.get("source_fact_patch")
    fact_evidence = evidence.get("source_fact_evidence")
    if not isinstance(patch, dict) or not isinstance(fact_evidence, dict):
        return {}
    validate_source_facts(patch, fact_evidence)
    projection: dict[str, Any] = {}
    if "document_kind" in patch:
        projection.update(document_kind=patch["document_kind"], source_type=SOURCE_FACT_KINDS[patch["document_kind"]])
    if "published_date" in patch:
        projection["published_date"] = patch["published_date"]
    if patch.get("title") is not None:
        projection["title"] = patch["title"]
    return projection


__all__ = [
    "SOURCE_FACT_FIELDS",
    "evidence_payload",
    "official_capture_facts",
    "source_fact_identifier_matches",
    "source_fact_projection",
    "validate_source_facts",
]
