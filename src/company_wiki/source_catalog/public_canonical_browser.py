"""Public, pathless, read-only canonical issuer → document bridge.

G-CWP-CANONICAL-01 (Dashboard unified harness): the plain
``public_document_browser`` matches captured entity keys and never verifies
an external issuer proof.  This module is the issuer-scoped cabinet on top of
the same zero-write read model:

- the request names ONE canonical entity (``ENT_…``), an explicit UTC
  ``as_of``, and optionally the selected listing; the caller (Dashboard /
  StockWiki) supplies an already-verified ``verified_issuer_proof``
  (``cik`` / ``uscc`` / ``hk_code`` + ``source_urns``) explicitly through the
  facade or the CLI request — this owner never starts a StockWiki or any
  other owner subprocess;
- the verified proof is validated structurally (exact fields, schema, query
  echo, revision and receipt pins) and its stated issuer keys are then
  independently checked against CWP's own hash-bound verified source facts;
  a caller-supplied key is never accepted as proof without a CWP source fact;
- CWP issuer attribution uses hash-bound verified source facts. US sources
  use the existing ``sec-primary-dei/1`` verifier and cache-only security
  master. Incomplete cached SEC facts can be verified on the exact local
  HTML using the same source read budget. The D00 E13 addendum also defines a CN
  route: an exact, already-indexed PDF SourceRef may be read locally and
  parsed by ``cn-primary-uscc/1`` after source facts and official cache checks
  (per-file PDF/page/text limits). Aggregate original-byte reads share the
  source catalog's single request budget for this browse; there is no separate
  issuer-proof corpus cap. This route does not download, OCR, call a model, or
  write catalog state. Every returned item still requires its own exact issuer
  proof;
- caller-supplied ``source_urns`` are exact CWP source URNs whose current
  verified source facts are re-checked here and must agree with the supplied
  issuer keys. HKEX listings use the verified issuer name/code and official
  original facts. US/CN proofs additionally require CWP's own matching
  primary CIK / USCC on the exact original. Caller binding metadata describes
  provenance; it is not the document's identity. Unresolvable sources remain
  unknown;
- binding states are honest: ``verified`` / ``ambiguous`` / ``unknown`` /
  ``conflict`` / ``stale`` / ``unavailable`` / ``incompatible``.  Without a
  verified binding no item is returned, ``total`` is ``unknown`` (never a
  fake exact zero), and pathless unverified diagnostic candidates are listed
  separately, never mixed into ``items``;
- pagination pins a ``proof_snapshot_id`` to the exact query, the caller-
  supplied verified issuer proof pins and the content-addressed candidate
  revision; any change is ``stale`` and never silently mixes revisions;
- association scope is ``issuer_only``: a selected listing only proves the
  security belongs to the proven issuer; documents are never claimed to be
  partitioned by listing, and analysis subjects are unsupported unless a
  separate owner proof exists;
- read-only throughout: no download, refresh, OCR, model call, registration
  or backfill. Original verification reads exact local versions under the
  common request budget and format-specific limits. No physical path, root or catalog
  layout detail is emitted.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import re

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from ..source_contract.source_version import SourceReadError
from .filing_scope_qualification import source_scope_qualification
from .document_browse_projection import (
    document_version_id,
    version_item,
    version_revision_member,
    version_sort_key,
)
from .issuer_identity import (
    ISSUER_NAMESPACE_HK_LISTING,
    ISSUER_NAMESPACE_SEC_CIK,
    ISSUER_VERIFIER_HK_SOURCE_FACTS,
    ISSUER_VERIFIER_SEC_DEI,
    IssuerKey,
    hk_issuer_key,
    official_hk_source_issuer,
)
from .models import CatalogBrowseVersion
from .read_budget import ReadBudget
from .service import SourceCatalog
import company_wiki.source_catalog.cn_primary_issuer as cn_primary_issuer
import company_wiki.source_catalog.source_reader as source_reader
from .cn_primary_issuer import (
    MAX_BYTES as CN_MAX_BYTES,
    PrimaryIssuerUnavailable,
    SUPPORTED_CN_FILING_KINDS,
)

__all__ = [
    "ASSOCIATION_SCOPE",
    "CanonicalBrowseError",
    "ISSUER_NAMESPACE_CN_USCC",
    "ISSUER_VERIFIER_CN_PRIMARY",
    "PublicCanonicalBrowser",
    "REQUEST_SCHEMA",
    "RESPONSE_SCHEMA",
    "VERIFIED_ISSUER_PROOF_LIBRARY_REVISION",
    "VERIFIED_ISSUER_PROOF_SCHEMA",
]

_logger = logging.getLogger(__name__)


REQUEST_SCHEMA = "company-wiki-canonical-document-browse-request/1"
RESPONSE_SCHEMA = "company-wiki-canonical-document-browse/1"

#: Caller-supplied, already-verified issuer proof (Dashboard / StockWiki).
VERIFIED_ISSUER_PROOF_SCHEMA = "company-wiki-verified-issuer-proof/1"
VERIFIED_ISSUER_PROOF_LIBRARY_REVISION = "not_provided_no_global_revision"

ASSOCIATION_SCOPE = "issuer_only"

#: CWP issuer namespace proven by the existing original-DEI verifier.
ISSUER_NAMESPACE_CN_USCC = "cn.uscc"
ISSUER_VERIFIER_CN_PRIMARY = "cn-primary-uscc/1"

_SOURCE_URN_RE = re.compile(
    r"urn:company-wiki:source:sha256:[0-9a-f]{64}\Z")
_ENT_ID_RE = re.compile(
    r"ENT_[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\Z")
_LST_ID_RE = re.compile(
    r"LST_[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\Z")
_AS_OF_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)\Z")
_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]+\Z")
_REASON_RE = re.compile(r"[a-z0-9_]{1,100}\Z")

_MAX_LIMIT = 500
_DEFAULT_LIMIT = 50
_MAX_TOKEN_LENGTH = 8192

#: Caller-supplied verified issuer proof shape (never a transport).
_PROOF_REQUIRED_FIELDS = frozenset({
    "schema_version", "entity_id", "selected_listing_id", "as_of",
    "identity_revision", "receipt_sha256", "library_revision", "source_urns",
})
_PROOF_OPTIONAL_FIELDS = frozenset({"cik", "uscc", "hk_code", "hk_name"})
_MAX_PROOF_SOURCE_URNS = 4096
_MAX_PROOF_HK_NAME = 300

#: Bounded verified-fact scan per query.  Beyond this the bridge refuses by
#: name instead of silently truncating the proven set.
_MAX_ASSERTION_SCAN = 20_000
_MAX_DOCUMENT_VERSION_SCAN = 20_000
_MAX_UNVERIFIED_CANDIDATES = 32
_MAX_UNVERIFIED_CANDIDATE_SCAN = 2_048

_REQUEST_FIELDS = frozenset({
    "schema_version", "canonical_entity_id", "listing_id",
    "analysis_subject_id", "as_of", "document_kinds", "fiscal_years",
    "language", "limit", "cursor", "proof_snapshot_id",
})
_REQUIRED_REQUEST_FIELDS = frozenset({"schema_version", "canonical_entity_id", "as_of"})
_FILTER_KEYS = ("document_kinds", "fiscal_years", "language")
_SNAPSHOT_VERSION = 1


class CanonicalBrowseError(RuntimeError):
    """A named, in-band refusal (invalid request)."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def _encode_token(payload: dict[str, Any]) -> str:
    raw = json.dumps(
        payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_token(token: Any, field: str) -> dict[str, Any]:
    if not isinstance(token, str) or not _TOKEN_RE.fullmatch(token) \
            or len(token) > _MAX_TOKEN_LENGTH:
        raise CanonicalBrowseError(f"invalid_{field}")
    try:
        padded = token + "=" * (-len(token) % 4)
        payload = json.loads(
            base64.urlsafe_b64decode(padded.encode("ascii")),
            object_pairs_hook=_unique_pairs, parse_constant=_reject_constant,
        )
    except (binascii.Error, UnicodeError, ValueError, RecursionError) as original_error:
        raise CanonicalBrowseError(f"invalid_{field}") from original_error
    if not isinstance(payload, dict) or payload.get("v") != _SNAPSHOT_VERSION:
        raise CanonicalBrowseError(f"unsupported_{field}")
    return payload


def _required_text(value: Any, field: str, *, max_length: int = 300) -> str:
    if not isinstance(value, str) or not value.strip() \
            or len(value) > max_length:
        raise CanonicalBrowseError(f"invalid_{field}")
    return value.strip()


def _optional_text_list(value: Any, field: str) -> tuple[str, ...] | None:
    if value is None or value == []:
        return None
    if not isinstance(value, list) or not value \
            or any(not isinstance(item, str) or not _TOKEN_RE.fullmatch(item)
                   for item in value):
        raise CanonicalBrowseError(f"invalid_{field}")
    return tuple(sorted(dict.fromkeys(value)))


def _optional_int_list(value: Any, field: str) -> tuple[int, ...] | None:
    if value is None or value == []:
        return None
    if not isinstance(value, list) or not value \
            or any(isinstance(item, bool) or not isinstance(item, int)
                   or not 1900 <= item <= 2200 for item in value):
        raise CanonicalBrowseError(f"invalid_{field}")
    return tuple(sorted(dict.fromkeys(value)))


# --- verified issuer proof ---------------------------------------------------


def _reject_constant(name: str) -> Any:
    raise ValueError(f"nonfinite JSON constant: {name}")


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


# --- issuer binding -----------------------------------------------------------


@dataclass(frozen=True)
class ResolvedIssuer:
    key: IssuerKey
    verifier: str
    assertion_id: str
    source_id: str
    content_sha256: str

    def pin(self) -> dict[str, Any]:
        return {
            "namespace": self.key.namespace, "value": self.key.value,
            "verifier": self.verifier, "assertion_id": self.assertion_id,
            "source_id": self.source_id,
            "content_sha256": self.content_sha256,
        }


@dataclass(frozen=True)
class Binding:
    """The cross-owner issuer binding result for one query."""

    status: str
    reason_codes: list[str]
    issuer_pin: dict[str, Any] | None = None
    verified_issuer_proof: dict[str, Any] | None = None
    resolved_source: dict[str, Any] | None = None

    def with_reasons(self, *codes: str) -> "Binding":
        return Binding(
            status=self.status,
            reason_codes=list(dict.fromkeys([*self.reason_codes, *codes])),
            issuer_pin=self.issuer_pin,
            verified_issuer_proof=self.verified_issuer_proof,
            resolved_source=self.resolved_source,
        )


def _reasons(*codes: str) -> list[str]:
    return list(dict.fromkeys(codes))


def _parse_verified_issuer_proof(
    proof: Any, *, entity: str, listing: str | None, as_of: str,
) -> tuple[dict[str, Any] | None, str | None]:
    """Validate the caller-supplied, already-verified issuer proof shape."""
    if not isinstance(proof, dict):
        return None, "verified_issuer_proof_invalid"
    keys = set(proof)
    if not _PROOF_REQUIRED_FIELDS <= keys \
            or keys - (_PROOF_REQUIRED_FIELDS | _PROOF_OPTIONAL_FIELDS):
        return None, "verified_issuer_proof_fields_invalid"
    if proof["schema_version"] != VERIFIED_ISSUER_PROOF_SCHEMA:
        return None, "verified_issuer_proof_version_unsupported"
    if proof["entity_id"] != entity or proof["as_of"] != as_of:
        return None, "verified_issuer_proof_query_mismatch"
    selected = proof["selected_listing_id"]
    if selected is not None and (
        not isinstance(selected, str) or not _LST_ID_RE.fullmatch(selected)
    ):
        return None, "verified_issuer_proof_invalid"
    if listing is not None and selected != listing:
        return None, "verified_issuer_proof_selected_listing_mismatch"
    revision = proof["identity_revision"]
    if isinstance(revision, bool) or not isinstance(revision, int) \
            or revision < 1:
        return None, "verified_issuer_proof_invalid"
    receipt = proof["receipt_sha256"]
    if not isinstance(receipt, str) \
            or re.fullmatch(r"[0-9a-f]{64}", receipt) is None:
        return None, "verified_issuer_proof_invalid"
    if proof["library_revision"] != VERIFIED_ISSUER_PROOF_LIBRARY_REVISION:
        return None, "verified_issuer_proof_version_unsupported"

    cik = proof.get("cik")
    if cik is not None:
        if not isinstance(cik, str) or re.fullmatch(r"[0-9]{1,32}", cik) is None \
                or int(cik) < 1:
            return None, "verified_issuer_proof_invalid"
        cik = str(int(cik))
    uscc = proof.get("uscc")
    if uscc is not None:
        if not isinstance(uscc, str) \
                or re.fullmatch(r"[0-9A-HJ-NPQRTUWXY]{18}", uscc) is None:
            return None, "verified_issuer_proof_invalid"
    hk_code = proof.get("hk_code")
    hk_name = proof.get("hk_name")
    if hk_code is None:
        if hk_name is not None:
            return None, "verified_issuer_proof_invalid"
    else:
        if not isinstance(hk_code, str) \
                or re.fullmatch(r"[0-9]{1,5}", hk_code) is None \
                or int(hk_code) < 1:
            return None, "verified_issuer_proof_invalid"
        hk_code = hk_code.zfill(5)
        if not isinstance(hk_name, str) or not hk_name.strip() \
                or len(hk_name) > _MAX_PROOF_HK_NAME \
                or any(ord(character) < 32 for character in hk_name):
            return None, "verified_issuer_proof_invalid"
        hk_name = hk_name.strip()
    urns = proof["source_urns"]
    if not isinstance(urns, list) or len(urns) > _MAX_PROOF_SOURCE_URNS \
            or any(not isinstance(urn, str)
                   or not _SOURCE_URN_RE.fullmatch(urn) for urn in urns) \
            or len(set(urns)) != len(urns):
        return None, "verified_issuer_proof_invalid"
    if cik is None and uscc is None and hk_code is None and not urns:
        return None, "verified_issuer_proof_no_issuer_evidence"
    return {
        "entity_id": entity,
        "selected_listing_id": selected,
        "as_of": as_of,
        "identity_revision": revision,
        "receipt_sha256": receipt,
        "library_revision": proof["library_revision"],
        "cik": cik,
        "uscc": uscc,
        "hk_code": hk_code,
        "hk_name": hk_name,
        "source_urns": list(urns),
    }, None


def _verified_proof_view(proof: dict[str, Any]) -> dict[str, Any]:
    """Pathless echo of the caller-supplied proof pins for the response."""
    return {
        "entity_id": proof["entity_id"],
        "selected_listing_id": proof["selected_listing_id"],
        "identity_revision": proof["identity_revision"],
        "receipt_sha256": proof["receipt_sha256"],
        "library_revision": proof["library_revision"],
        "envelope_state": "available",
        "cik": proof["cik"],
        "uscc": proof["uscc"],
        "hk_code": proof["hk_code"],
        "source_urn_count": len(proof["source_urns"]),
    }


class _Snapshot:
    """The pinned proof identity: query, proof pins and candidate revision."""

    def __init__(self, entity: str, listing: str | None, as_of: str,
                 filters: dict[str, Any], verified_issuer_proof: dict[str, Any] | None,
                 issuer_pin: dict[str, Any] | None, revision: str,
                 token_text: str | None = None):
        self.entity = entity
        self.listing = listing
        self.as_of = as_of
        self.filters = filters
        self.verified_issuer_proof = verified_issuer_proof
        self.issuer_pin = issuer_pin
        self.revision = revision
        self._token_text = token_text

    def pin_payload(self) -> dict[str, Any]:
        return {
            "v": _SNAPSHOT_VERSION,
            "query": {"entity": self.entity, "listing": self.listing,
                      "as_of": self.as_of},
            "filters": {key: (list(value) if value else None)
                        for key, value in self.filters.items()},
            "verified_issuer_proof": {
                "identity_revision": (self.verified_issuer_proof or {}).get(
                    "identity_revision"),
                "receipt_sha256": (self.verified_issuer_proof or {}).get(
                    "receipt_sha256"),
            },
            "issuer": self.issuer_pin,
            "revision": self.revision,
        }

    def token(self) -> str:
        if self._token_text is None:
            self._token_text = _encode_token(self.pin_payload())
        return self._token_text


class PublicCanonicalBrowser:
    """Read-only canonical issuer browse with a fresh context for each call.

    ``verified_issuer_proof`` is supplied explicitly by the trusted caller
    (Dashboard/StockWiki).  This owner never fetches it from another process.
    """

    __slots__ = ("__catalog", "__verified_issuer_proof")

    def __init__(self, catalog: SourceCatalog,
                 verified_issuer_proof: dict[str, Any] | None = None):
        if not isinstance(catalog, SourceCatalog):
            raise TypeError("catalog must be SourceCatalog")
        self.__catalog = catalog
        self.__verified_issuer_proof = verified_issuer_proof

    def browse(self, request: dict[str, Any]) -> dict[str, Any]:
        proof = self.__verified_issuer_proof
        if proof is None and isinstance(request, dict):
            proof = request.get("verified_issuer_proof")
        return _CanonicalBrowse(self.__catalog, proof).run(request)


class _CanonicalBrowse:
    """One browse's proof observations, accounting, and projection."""

    def __init__(self, catalog: SourceCatalog,
                 verified_issuer_proof: dict[str, Any] | None):
        self.catalog = catalog
        self.verified_issuer_proof = verified_issuer_proof
        self._original_verified: dict[str, tuple[ResolvedIssuer, dict[str, Any]]] = {}
        self._cn_source_securities: dict[str, str] = {}
        self._cn_target_security: str | None = None
        self._sec_target_cik: str | None = None
        self._original_read_budget = ReadBudget()
        self._proof_budget_failure: str | None = None
        self._conflicted_documents: list[str] = []
        self._version_issuer_pins: dict[str, dict[str, Any]] = {}
        self._candidate_scan_limited = False
        self._listing_pairs: tuple[tuple[str, str], ...] | None = None

    def run(self, request: dict[str, Any]) -> dict[str, Any]:
        if (not isinstance(request, dict)
                or not _REQUIRED_REQUEST_FIELDS <= request.keys()):
            raise CanonicalBrowseError("request_fields_not_exact")
        if request["schema_version"] != REQUEST_SCHEMA:
            raise CanonicalBrowseError("unsupported_request_version")
        entity = _required_text(request["canonical_entity_id"],
                                "canonical_entity_id")
        if not _ENT_ID_RE.fullmatch(entity):
            raise CanonicalBrowseError("invalid_canonical_entity_id")
        listing = request.get("listing_id")
        if listing is not None:
            listing = _required_text(listing, "listing_id")
            if not _LST_ID_RE.fullmatch(listing):
                raise CanonicalBrowseError("invalid_listing_id")
        if request.get("analysis_subject_id") is not None:
            _required_text(request.get("analysis_subject_id"),
                           "analysis_subject_id", max_length=200)
            return self._unsupported_subject(entity, listing)
        as_of = _required_text(request["as_of"], "as_of", max_length=40)
        if not _AS_OF_RE.fullmatch(as_of):
            raise CanonicalBrowseError("invalid_as_of")
        try:
            datetime.fromisoformat(as_of.replace("Z", "+00:00"))
        except ValueError as exc:
            raise CanonicalBrowseError("invalid_as_of") from exc
        limit = request.get("limit")
        if limit is None:
            limit = _DEFAULT_LIMIT
        elif isinstance(limit, bool) or not isinstance(limit, int) \
                or not 1 <= limit <= _MAX_LIMIT:
            raise CanonicalBrowseError("invalid_limit")
        filters = {
            "document_kinds": _optional_text_list(
                request.get("document_kinds"), "document_kinds"),
            "fiscal_years": _optional_int_list(
                request.get("fiscal_years"), "fiscal_years"),
            "language": _optional_text_list(request.get("language"), "language"),
        }
        cursor_token = _optional_token(request.get("cursor"), "cursor")
        snapshot_token = _optional_token(request.get("proof_snapshot_id"),
                                         "proof_snapshot_id")

        binding = self._resolve_binding(entity, listing, as_of)
        if binding.status != "verified":
            return self._envelope(
                state="empty", reason_codes=binding.reason_codes,
                entity=entity, listing=listing, as_of=as_of, binding=binding,
                items=(), snapshot=None, next_cursor=None, total=None,
                candidates=[], catalog_revision=None,
            )

        versions = self._proven_versions(binding)
        if self._conflicted_documents:
            binding = binding.with_reasons("document_issuer_conflict")
        revision = self._revision(versions, binding, self._version_issuer_pins)
        snapshot = _Snapshot(entity, listing, as_of, filters,
                             binding.verified_issuer_proof, binding.issuer_pin, revision)

        pinned = self._pinned_snapshot(entity, listing, as_of, filters,
                                       cursor_token, snapshot_token)
        if pinned is not None \
                and pinned.pin_payload() != snapshot.pin_payload():
            fresh = _Snapshot(entity, pinned.listing, pinned.as_of,
                              pinned.filters, binding.verified_issuer_proof,
                              binding.issuer_pin, revision)
            return self._envelope(
                state="stale",
                reason_codes=_reasons("proof_snapshot_stale"),
                entity=entity, listing=listing, as_of=as_of, binding=binding,
                items=(), snapshot=fresh, next_cursor=None, total=None,
                candidates=[], catalog_revision=revision,
            )

        if pinned is not None:
            snapshot = pinned
        offset = 0
        if cursor_token is not None:
            cursor_payload = _decode_token(cursor_token, "cursor")
            if cursor_payload.get("snapshot") != snapshot.token():
                raise CanonicalBrowseError("cursor_snapshot_mismatch")
            next_offset = cursor_payload.get("offset")
            if isinstance(next_offset, bool) or not isinstance(next_offset, int) \
                    or next_offset < 0:
                raise CanonicalBrowseError("invalid_cursor")
            offset = next_offset

        return self._serve(entity, versions, snapshot, offset, limit, binding)

    # -- binding ----------------------------------------------------------------

    def _unsupported_subject(self, entity: str, listing: str | None) -> dict:
        binding = Binding(
            status="unavailable",
            reason_codes=_reasons("analysis_subject_unsupported"),
        )
        return self._envelope(
            state="unsupported",
            reason_codes=_reasons("analysis_subject_unsupported"),
            entity=entity, listing=listing, as_of=None, binding=binding,
            items=(), snapshot=None, next_cursor=None, total=None,
            candidates=[], catalog_revision=None,
        )

    def _resolve_binding(self, entity: str, listing: str | None,
                         as_of: str) -> Binding:
        """Bind the caller-supplied verified proof to CWP verified facts.

        No subprocess and no owner data from another repository is read here.
        The caller (Dashboard/StockWiki) has already verified the issuer; this
        owner re-checks every claimed issuer key against its own hash-bound
        verified source facts and then serves only versions whose exact
        sources independently prove the same issuer key.
        """
        if self.verified_issuer_proof is None:
            return Binding(
                status="unavailable",
                reason_codes=_reasons("verified_issuer_proof_missing"),
            )
        proof, invalid = _parse_verified_issuer_proof(
            self.verified_issuer_proof, entity=entity, listing=listing,
            as_of=as_of,
        )
        if invalid is not None:
            return Binding(status="incompatible", reason_codes=_reasons(invalid))
        assert proof is not None
        proof_view = _verified_proof_view(proof)
        if proof["cik"] is not None:
            self._sec_target_cik = proof["cik"]
        expected_hk = None
        if proof["hk_code"] is not None:
            expected_hk = hk_issuer_key(proof["hk_code"], proof["hk_name"])
            if expected_hk is None:
                return Binding(status="incompatible",
                               reason_codes=_reasons("issuer_key_unresolved"))
        explicit_keys: set[IssuerKey] = set()
        target_namespaces: set[str] = set()
        if proof["cik"] is not None:
            explicit_keys.add(IssuerKey(ISSUER_NAMESPACE_SEC_CIK, proof["cik"]))
            target_namespaces.add(ISSUER_NAMESPACE_SEC_CIK)
        if proof["uscc"] is not None:
            explicit_keys.add(IssuerKey(ISSUER_NAMESPACE_CN_USCC, proof["uscc"]))
            target_namespaces.add(ISSUER_NAMESPACE_CN_USCC)
        if expected_hk is not None:
            explicit_keys.add(expected_hk)
            target_namespaces.add(ISSUER_NAMESPACE_HK_LISTING)

        def matches(key: IssuerKey) -> bool:
            return key in explicit_keys

        # 1) Source URNs explicitly supplied by the caller (already tied to the
        # verified issuer in StockWiki/Dashboard).  Re-check them against CWP's
        # own current verified source facts.
        resolved: list[tuple[ResolvedIssuer, dict[str, Any]]] = []
        for urn in proof["source_urns"]:
            outcome = self._resolve_source_facts(urn, issuer_anchor=True)
            if isinstance(outcome, Binding):
                return Binding(
                    status=outcome.status, reason_codes=outcome.reason_codes,
                    verified_issuer_proof=proof_view,
                    resolved_source=outcome.resolved_source,
                )
            issuer, pin = outcome
            if explicit_keys and not matches(issuer.key):
                return Binding(
                    status="conflict",
                    reason_codes=_reasons("verified_issuer_proof_source_conflict"),
                    verified_issuer_proof=proof_view,
                )
            resolved.append((issuer, pin))
        resolved_keys = {issuer.key for issuer, _ in resolved}
        if len(resolved_keys) > 1:
            return Binding(
                status="conflict",
                reason_codes=_reasons("verified_issuer_proof_issuer_conflict"),
                verified_issuer_proof=proof_view,
            )
        if resolved:
            issuer, pin = resolved[0]
            if explicit_keys and issuer.key not in explicit_keys:
                return Binding(
                    status="conflict",
                    reason_codes=_reasons("verified_issuer_proof_source_conflict"),
                    verified_issuer_proof=proof_view,
                )
            if issuer.key.namespace == ISSUER_NAMESPACE_CN_USCC:
                self._cn_target_security = self._cn_source_securities.get(
                    issuer.source_id,
                )
            else:
                self._cn_target_security = "cn_not_requested"
            return Binding(
                status="verified", reason_codes=_reasons("same_issuer_proven"),
                issuer_pin=issuer.pin(), verified_issuer_proof=proof_view,
                resolved_source=pin,
            )

        # 2) No supplied source URN resolved: scan CWP's own verified source
        # facts for one that proves an explicitly supplied issuer key.
        if not explicit_keys:
            return Binding(
                status="unknown",
                reason_codes=_reasons("verified_issuer_proof_unresolved"),
                verified_issuer_proof=proof_view,
            )
        if ISSUER_NAMESPACE_CN_USCC not in target_namespaces:
            self._cn_target_security = "cn_not_requested"
        pairs = self.catalog.browse_verified_source_pairs(limit=_MAX_ASSERTION_SCAN)
        conflicting = False
        for _, source_id in sorted(pairs):
            outcome = self._resolve_source_facts(source_id)
            if isinstance(outcome, Binding):
                if outcome.status == "conflict":
                    conflicting = True
                if self._proof_budget_failure is not None:
                    return Binding(
                        status="unavailable",
                        reason_codes=_reasons(self._proof_budget_failure),
                        verified_issuer_proof=proof_view,
                    )
                continue
            issuer, pin = outcome
            if matches(issuer.key):
                if self._proof_budget_failure is not None:
                    return Binding(
                        status="unavailable",
                        reason_codes=_reasons(self._proof_budget_failure),
                        verified_issuer_proof=proof_view,
                    )
                if issuer.key.namespace == ISSUER_NAMESPACE_CN_USCC:
                    self._cn_target_security = self._cn_source_securities.get(
                        issuer.source_id,
                    )
                else:
                    self._cn_target_security = "cn_not_requested"
                return Binding(
                    status="verified", reason_codes=_reasons("same_issuer_proven"),
                    issuer_pin=issuer.pin(), verified_issuer_proof=proof_view,
                    resolved_source=pin,
                )
        if self._proof_budget_failure is not None:
            return Binding(
                status="unavailable",
                reason_codes=_reasons(self._proof_budget_failure),
                verified_issuer_proof=proof_view,
            )
        if conflicting:
            return Binding(
                status="conflict",
                reason_codes=_reasons("verified_issuer_proof_source_conflict"),
                verified_issuer_proof=proof_view,
            )
        return Binding(
            status="unknown",
            reason_codes=_reasons("verified_issuer_proof_unverified"),
            verified_issuer_proof=proof_view,
        )

    def _resolve_source_facts(self, source_id: str, *, issuer_anchor: bool = False) -> tuple[ResolvedIssuer, dict] \
            | Binding:
        """Resolve one CWP source URN to its proven issuer key.

        The active verified assertion is hash-bound. US primary-DEI
        verification uses the cache-only security master; the explicitly
        enabled CN primary-USCC verifier reads only the exact bounded PDF
        SourceRef under its byte/page/text limits. It never downloads, OCRs,
        or uses a model. Incomplete proofs stay unknown by name.
        """

        cached = self._original_verified.get(source_id)
        if cached is not None:
            return cached
        facts = self.catalog.browse_source_facts(source_id)
        if facts is None:
            return Binding(status="unknown",
                           reason_codes=_reasons("resolved_source_not_indexed"))
        content_sha256 = facts.content_sha256
        ref, assertion_id = facts.verified_ref, facts.assertion_id
        if ref is None or assertion_id is None:
            return Binding(
                status="unknown",
                reason_codes=_reasons("resolved_source_unverified_facts"),
                resolved_source={"source_id": source_id,
                                 "content_sha256": content_sha256},
            )
        cwp_pin = {
            "source_id": source_id, "content_sha256": content_sha256,
            "assertion_id": assertion_id,
        }
        version_reader = source_reader.SourceVersionReader(self.catalog)
        original_verifier = "cn"
        try:
            hk_issuer = official_hk_source_issuer(facts.issuer_facts)
            if hk_issuer is not None:
                if version_reader.query_exact_pair_ref(ref.document_id, ref.source_id, ref.content_sha256) != ref:
                    return Binding(status="unknown", reason_codes=_reasons("source_ref_changed"),
                                   resolved_source=cwp_pin)
                observed_hk = ResolvedIssuer(hk_issuer, ISSUER_VERIFIER_HK_SOURCE_FACTS,
                                             assertion_id, source_id, content_sha256), cwp_pin
                self._original_verified[source_id] = observed_hk
                return observed_hk
            manifest = version_reader.describe_version(ref)
            if manifest.get("market") == "HK":
                return Binding(status="unknown", reason_codes=_reasons("official_listing_source_unverified"),
                               resolved_source=cwp_pin)
            if ref.mime_type == "application/pdf" and manifest.get("market") == "CN":
                target = self._cn_target_security
                if (
                    not issuer_anchor
                    and target is not None
                    and manifest.get("security_id") != target
                ):
                    return Binding(status="unknown", reason_codes=_reasons("cn_unrelated_security_hint"),
                                   resolved_source=cwp_pin)
                if manifest.get("document_kind") not in SUPPORTED_CN_FILING_KINDS:
                    return Binding(
                        status="unknown",
                        reason_codes=_reasons("cn_primary_filing_scope_missing"),
                        resolved_source=cwp_pin,
                    )
                # Prefer persisted ingest-time CN USCC assertion / security master over live PDF parsing.
                persisted_uscc = None
                if facts.issuer_facts is not None and facts.issuer_facts.market == "CN":
                    raw_sid = facts.issuer_facts.security_id or manifest.get("security_id")
                    if isinstance(raw_sid, str) and raw_sid.strip():
                        from .security_identity import SecurityMasterStore
                        try:
                            master = SecurityMasterStore(
                                self.catalog.config.catalog_dir / "security_master"
                            ).load()
                            records = master.find_by_code(raw_sid.strip(), market="CN")
                            usccs = {
                                str(rec.identifiers.get("uscc")).strip()
                                for rec in records
                                if isinstance(rec.identifiers.get("uscc"), str)
                                and str(rec.identifiers.get("uscc")).strip()
                            }
                            if len(usccs) == 1:
                                persisted_uscc = next(iter(usccs))
                        except Exception:
                            persisted_uscc = None
                if persisted_uscc is not None:
                    issuer = ResolvedIssuer(
                        key=IssuerKey(ISSUER_NAMESPACE_CN_USCC, persisted_uscc),
                        verifier=ISSUER_VERIFIER_CN_PRIMARY,
                        assertion_id=assertion_id,
                        source_id=source_id,
                        content_sha256=content_sha256,
                    )
                    self._original_verified[source_id] = (issuer, cwp_pin)
                    raw_sid = manifest.get("security_id")
                    if isinstance(raw_sid, str) and raw_sid:
                        self._cn_source_securities[source_id] = raw_sid
                    return issuer, cwp_pin
                if ref.byte_size > CN_MAX_BYTES:
                    return Binding(
                        status="unavailable",
                        reason_codes=_reasons("cn_primary_pdf_byte_limit"),
                        resolved_source=cwp_pin,
                    )
                try:
                    opened, metadata = version_reader.open_described_version(
                        ref, purpose="source_export", budget=self._original_read_budget,
                    )
                    proof = cn_primary_issuer.extract_cn_issuer(
                        self.catalog,
                        ref,
                        pages=cn_primary_issuer.pdf_text_pages(opened.data),
                        metadata=metadata,
                    )
                except PrimaryIssuerUnavailable as exc:
                    return Binding(status="unknown", reason_codes=_reasons(exc.reason), resolved_source=cwp_pin)
                issuer = ResolvedIssuer(key=IssuerKey(ISSUER_NAMESPACE_CN_USCC, proof["key"]["value"]),
                                        verifier=ISSUER_VERIFIER_CN_PRIMARY,
                                        assertion_id=assertion_id,
                                        source_id=source_id, content_sha256=content_sha256)
                self._original_verified[source_id] = (issuer, cwp_pin)
                security_id = proof["security"]["security_id"]
                if isinstance(security_id, str) and security_id:
                    self._cn_source_securities[source_id] = security_id
                return issuer, cwp_pin
            original_verifier = "sec"
            qualification = source_scope_qualification(self.catalog, ref, metadata=manifest, issuer_only=True)
            if qualification is None:
                return Binding(status="unknown",
                               reason_codes=_reasons("issuer_namespace_unsupported_for_document"),
                               resolved_source=cwp_pin)
            cik = qualification.identity.identifiers.get("cik")
            if not isinstance(cik, str) or not cik.isdigit():
                return Binding(status="unknown", reason_codes=_reasons("issuer_key_unresolved"),
                               resolved_source=cwp_pin)
            cik = str(int(cik))
            if qualification.needs_original:
                if facts.evidence_basis != "source-facts":
                    return Binding(status="unknown", reason_codes=_reasons("resolved_source_unverified_facts"),
                                   resolved_source=cwp_pin)
                if not issuer_anchor and cik != self._sec_target_cik:
                    return Binding(status="unknown", reason_codes=_reasons("sec_unrelated_issuer_hint"),
                                   resolved_source=cwp_pin)
                opened, _ = version_reader.open_described_version(
                    ref, purpose="source_export", budget=self._original_read_budget,
                )
                qualification.verify_primary_scope(opened.data, budget=self._original_read_budget)
        except SourceReadError as exc:
            if exc.reason == "budget_exceeded":
                self._proof_budget_failure = f"{original_verifier}_primary_proof_budget_exceeded"
                return Binding(
                    status="unavailable",
                    reason_codes=_reasons(self._proof_budget_failure),
                    resolved_source=cwp_pin,
                )
            status = "conflict" if exc.reason == "primary_issuer_conflict" \
                else "unknown"
            return Binding(
                status=status,
                reason_codes=_reasons(f"source_facts_{exc.status}", exc.reason),
                resolved_source=cwp_pin,
            )
        issuer = ResolvedIssuer(
            key=IssuerKey(ISSUER_NAMESPACE_SEC_CIK, cik),
            verifier=ISSUER_VERIFIER_SEC_DEI,
            assertion_id=assertion_id,
            source_id=source_id, content_sha256=content_sha256,
        )
        if qualification.needs_original:
            self._original_verified[source_id] = (issuer, cwp_pin)
        return issuer, cwp_pin

    # -- proven document set ------------------------------------------------------

    def _issuer_for_source(self, source_id: str,
                           memo: dict[str, ResolvedIssuer | None]) -> ResolvedIssuer | None:
        if source_id in memo:
            return memo[source_id]
        # Fail closed per source: one unreadable fact row must not sink the
        # whole bounded scan; the conservative outcome is "not proven".
        try:
            resolution = self._resolve_source_facts(source_id)
        except Exception:
            _logger.debug("source facts resolution failed for %s", source_id, exc_info=True)
            resolution = None
        issuer = resolution[0] if isinstance(resolution, tuple) else None
        memo[source_id] = issuer
        return issuer

    def _proven_versions(self, binding: Binding) -> list[CatalogBrowseVersion]:
        """Return only exact versions independently proven to the issuer."""
        assert binding.issuer_pin is not None  # verified binding precondition
        if binding.issuer_pin["namespace"] != ISSUER_NAMESPACE_CN_USCC:
            self._cn_target_security = "cn_not_requested"
        if binding.issuer_pin["namespace"] == ISSUER_NAMESPACE_SEC_CIK:
            self._sec_target_cik = str(binding.issuer_pin["value"])
        wanted = IssuerKey(str(binding.issuer_pin["namespace"]),
                           str(binding.issuer_pin["value"])).qualified()
        memo: dict[str, ResolvedIssuer | None] = {}
        by_document: dict[str, set[str]] = {}
        pairs = self._listing_pairs
        if pairs is None:
            pairs = self.catalog.browse_verified_source_pairs(limit=_MAX_ASSERTION_SCAN)
        for document_id, source_id in pairs:
            issuer = self._issuer_for_source(source_id, memo)
            if issuer is None:
                continue
            by_document.setdefault(document_id, set()).add(issuer.key.qualified())
        if self._proof_budget_failure is not None:
            raise SourceReadError("unavailable", self._proof_budget_failure)
        versions: list[CatalogBrowseVersion] = []
        scanned_rows = 0
        for document_id, keys in sorted(by_document.items()):
            if wanted not in keys:
                continue
            if len(keys) > 1:
                # One document whose own sources prove conflicting issuers is
                # never served; it stays out of items and is named in reasons.
                self._conflicted_documents.append(document_id)
                continue
            remaining = _MAX_DOCUMENT_VERSION_SCAN - scanned_rows
            document_versions = self.catalog.browse_document_records(document_id, limit=remaining + 1)
            scanned_rows += len(document_versions)
            if scanned_rows > _MAX_DOCUMENT_VERSION_SCAN:
                raise SourceReadError(
                    "unavailable", "issuer_version_scan_budget_exceeded")
            for version in document_versions:
                version_issuer = self._issuer_for_source(
                    str(version.source_id), memo)
                if version_issuer is not None \
                        and version_issuer.key.qualified() == wanted:
                    versions.append(version)
                    self._version_issuer_pins[str(version.source_id)] = \
                        version_issuer.pin()
        if self._proof_budget_failure is not None:
            raise SourceReadError("unavailable", self._proof_budget_failure)
        versions.sort(key=version_sort_key)
        return versions

    def _unverified_candidates(self, versions: list[CatalogBrowseVersion],
                               binding: Binding) -> list[dict[str, Any]]:
        """Pathless diagnostics: same CWP entity keys, unproven or differing."""
        if binding.issuer_pin is None or not versions:
            return []
        item_documents = {version.document_id for version in versions}
        entity_keys: set[str] = {
            str(version.canonical_entity_id) for version in versions
            if version.canonical_entity_id
        }
        remaining = _MAX_UNVERIFIED_CANDIDATE_SCAN
        for document_id in sorted(item_documents):
            if remaining <= 0:
                self._candidate_scan_limited = True
                break
            keys = self.catalog.browse_document_entity_ids(document_id, limit=remaining + 1)
            if len(keys) > remaining:
                self._candidate_scan_limited = True
            entity_keys.update(keys[:remaining])
            remaining = max(0, remaining - len(keys))
        wanted = IssuerKey(str(binding.issuer_pin["namespace"]),
                           str(binding.issuer_pin["value"])).qualified()
        memo: dict[str, ResolvedIssuer | None] = {}
        candidates: list[dict[str, Any]] = []
        seen: set[str] = set()
        stop = False
        for entity in sorted(entity_keys):
            if remaining <= 0:
                self._candidate_scan_limited = True
                break
            document_ids = self.catalog.browse_entity_document_ids(entity, limit=remaining + 1)
            if len(document_ids) > remaining:
                self._candidate_scan_limited = True
            documents = document_ids[:remaining]
            remaining = max(0, remaining - len(document_ids))
            for document_id in documents:
                if document_id in item_documents or document_id in seen:
                    continue
                seen.add(document_id)
                if remaining <= 0:
                    self._candidate_scan_limited = True
                    stop = True
                    break
                document_versions = self.catalog.browse_document_records(document_id, limit=remaining + 1)
                if len(document_versions) > remaining:
                    self._candidate_scan_limited = True
                candidates_for_document = document_versions[:remaining]
                remaining = max(0, remaining - len(document_versions))
                for version in candidates_for_document:
                    issuer = self._issuer_for_source(
                        str(version.source_id), memo)
                    if issuer is None:
                        reason = "issuer_proof_missing"
                    elif issuer.key.qualified() == wanted:
                        reason = "superseded_version"
                    else:
                        reason = "issuer_differs"
                    candidates.append({
                        "document_version_id": document_version_id(
                            version.document_id, version.source_id,
                            version.content_sha256),
                        "document_id": version.document_id,
                        "title": version.title,
                        "document_kind": version.document_kind,
                        "reason_code": reason,
                    })
                    if len(candidates) >= _MAX_UNVERIFIED_CANDIDATES:
                        self._candidate_scan_limited = True
                        stop = True
                        break
                if stop:
                    break
            if stop:
                break
        candidates.sort(key=lambda item: (
            item["reason_code"], item["document_id"],
            item["document_version_id"]))
        return candidates

    # -- snapshot / paging --------------------------------------------------------

    @staticmethod
    def _revision(versions: list[CatalogBrowseVersion], binding: Binding,
                  version_issuer_pins: dict[str, dict[str, Any]]) -> str:
        payload = json.dumps(
            {
                "issuer": binding.issuer_pin,
                "rows": [
                    {
                        "version": version_revision_member(version),
                        "issuer_proof": version_issuer_pins.get(version.source_id),
                    }
                    for version in versions
                ],
            },
            ensure_ascii=True, sort_keys=True, separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _pinned_snapshot(self, entity: str, listing: str | None, as_of: str,
                         filters: dict[str, Any], cursor_token: str | None,
                         snapshot_token: str | None) -> _Snapshot | None:
        """Rebuild the pinned snapshot from a cursor or explicit snapshot."""
        pinned_payload: dict[str, Any] | None = None
        if snapshot_token is not None:
            pinned_payload = _decode_token(snapshot_token, "proof_snapshot_id")
        if cursor_token is not None:
            cursor_payload = _decode_token(cursor_token, "cursor")
            embedded = cursor_payload.get("snapshot")
            if not isinstance(embedded, str):
                raise CanonicalBrowseError("invalid_cursor")
            cursor_snapshot = _decode_token(embedded, "proof_snapshot_id")
            if pinned_payload is None:
                pinned_payload = cursor_snapshot
            elif _encode_token(pinned_payload) != embedded:
                raise CanonicalBrowseError("cursor_snapshot_mismatch")
        if pinned_payload is None:
            return None
        query = pinned_payload.get("query")
        if not isinstance(query, dict) or query.get("entity") != entity:
            raise CanonicalBrowseError("snapshot_entity_mismatch")
        if query.get("listing") != listing or query.get("as_of") != as_of:
            raise CanonicalBrowseError("snapshot_query_mismatch")
        pinned_filters = pinned_payload.get("filters")
        if not isinstance(pinned_filters, dict) \
                or set(pinned_filters) != set(_FILTER_KEYS):
            raise CanonicalBrowseError("invalid_proof_snapshot_id")
        for key in _FILTER_KEYS:
            requested = filters.get(key)
            pinned = pinned_filters.get(key)
            if requested is not None and requested != [] \
                    and (pinned is None or pinned == []
                         or list(requested) != list(pinned)):
                raise CanonicalBrowseError("snapshot_filter_conflict")
        revision = pinned_payload.get("revision")
        if not isinstance(revision, str) or not _TOKEN_RE.fullmatch(revision):
            raise CanonicalBrowseError("invalid_proof_snapshot_id")
        proof = pinned_payload.get("verified_issuer_proof")
        return _Snapshot(
            entity, listing, as_of, pinned_filters,
            proof if isinstance(proof, dict) else None,
            pinned_payload.get("issuer"), revision,
            token_text=_encode_token(pinned_payload),
        )

    def _serve(self, entity: str, versions: list[CatalogBrowseVersion], snapshot: _Snapshot,
               offset: int, limit: int, binding: Binding) -> dict[str, Any]:
        filtered = [
            version for version in versions
            if self._matches(snapshot.filters, version)
        ]
        total = len(filtered)
        page_items = filtered[offset:offset + limit]
        next_cursor = None
        if offset + limit < total:
            next_cursor = _encode_token({
                "v": _SNAPSHOT_VERSION, "snapshot": snapshot.token(),
                "offset": offset + limit,
            })
        state = "available" if total else "empty"
        reason_codes: list[str] = []
        if not versions:
            reason_codes.append("no_documents_proven_same_issuer")
        elif not total:
            reason_codes.append("no_documents_match_filters")
        elif offset >= total:
            # A cursor past the end of the pinned snapshot (forged, or the
            # snapshot shrank behind the stale check) is an honestly empty
            # page, never zero proven items.
            state = "empty"
            reason_codes.append("page_offset_beyond_total")
        if any(not version.resolvable for version in page_items):
            state = "partial"
            reason_codes.append("some_versions_not_resolvable")
        candidates = self._unverified_candidates(versions, binding)
        if self._candidate_scan_limited:
            reason_codes.append("unverified_candidate_scan_truncated")
        return self._envelope(
            state=state, reason_codes=reason_codes, entity=entity,
            listing=snapshot.listing, as_of=snapshot.as_of, binding=binding,
            items=page_items, snapshot=snapshot, next_cursor=next_cursor,
            total=total, candidates=candidates,
            catalog_revision=snapshot.revision,
        )

    @staticmethod
    def _matches(filters: dict[str, Any], version: CatalogBrowseVersion) -> bool:
        if filters.get("document_kinds") is not None \
                and version.document_kind not in filters["document_kinds"]:
            return False
        if filters.get("fiscal_years") is not None \
                and version.fiscal_year not in filters["fiscal_years"]:
            return False
        if filters.get("language") is not None \
                and version.language not in filters["language"]:
            return False
        return True

    # -- response -----------------------------------------------------------------

    def _envelope(self, *, state: str, reason_codes: list[str], entity: str,
                  listing: str | None, as_of: str | None, binding: Binding,
                  items: tuple[CatalogBrowseVersion, ...] | list[CatalogBrowseVersion],
                  snapshot: _Snapshot | None, next_cursor: str | None,
                  total: int | None, candidates: list[dict[str, Any]],
                  catalog_revision: str | None) -> dict[str, Any]:
        verified = binding.status == "verified"
        page: dict[str, Any] = {
            "next_cursor": next_cursor if verified else None,
            "proof_snapshot_id": snapshot.token() if snapshot is not None
            else None,
            "total": total if verified and total is not None else None,
            "total_status": "exact" if verified and total is not None
            else "unknown",
        }
        return {
            "schema_version": RESPONSE_SCHEMA,
            "state": state,
            "reason_codes": reason_codes,
            "canonical_context": {
                "requested": {
                    "canonical_entity_id": entity,
                    "listing_id": listing,
                    "as_of": as_of,
                },
            },
            "binding": {
                "status": binding.status,
                "reason_codes": binding.reason_codes,
                "association_scope": ASSOCIATION_SCOPE,
                "issuer": binding.issuer_pin,
                "verified_issuer_proof": binding.verified_issuer_proof,
                "cwp_resolved_source": binding.resolved_source,
            },
            "items": [version_item(version) for version in items] if verified
            else [],
            "unverified_candidates": list(candidates) if verified else [],
            "page": page,
            "catalog_revision": catalog_revision,
        }


def _optional_token(value: Any, field: str) -> str | None:
    if value is None:
        return None
    token = _required_text(value, field, max_length=_MAX_TOKEN_LENGTH)
    if not _TOKEN_RE.fullmatch(token):
        raise CanonicalBrowseError(f"invalid_{field}")
    return token
