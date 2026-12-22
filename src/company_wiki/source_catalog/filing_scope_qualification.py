"""Qualify the issuer and fiscal scope of an already registered filing."""

from __future__ import annotations

from dataclasses import dataclass
import re
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

from company_wiki.source_contract import SourceReadError

from .assertion_records import get_verified_assertion
from .assertion_values import evidence_payload
import company_wiki.source_catalog.dayu_fiscal_metadata as dayu_fiscal_metadata
from .document_kinds import (
    SEC_ANNUAL_FORMS,
    SEC_FISCAL_FORMS,
    SEC_QUARTERLY_FORMS,
    sec_primary_document_kind,
)
from .security_identity import (
    IdentityStatus, SecurityIdentityError, SecurityIdentityResolver, SecurityMasterStore,
)


def source_issuer_identity(catalog, request, cache_dir):
    master = SecurityMasterStore(
        cache_dir or catalog.config.catalog_dir / "security_master"
    ).load(markets=(request.market,) if request.market else None)
    resolver = SecurityIdentityResolver(master)
    if request.market == "US":
        try:
            historical = resolver.sec_issuer_for_source(request.entity, security_id=request.security_id)
        except SecurityIdentityError as exc:
            raise SourceReadError("blocked", "requested_issuer_conflict") from exc
        if historical is not None:
            return historical

    result = resolver.identify(request.security_id or request.entity, market=request.market)

    def issuer_key(candidate):
        cik = candidate.identifiers.get("cik")
        if candidate.market == "US" and isinstance(cik, str) and re.fullmatch(r"[0-9]+", cik):
            return candidate.market, str(int(cik))
        return candidate.market, candidate.security_id

    def exact_candidates(observation):
        if observation.status not in {IdentityStatus.RESOLVED, IdentityStatus.AMBIGUOUS}:
            return ()
        return tuple(item for item in observation.candidates
                     if item.verified and item.match_basis in
                     {"ticker_exact", "official_name_exact", "alias_exact"})

    identity = result.resolved
    if identity is None:
        candidates = exact_candidates(result)
        # Several share classes can be one issuer. Original filing identity is
        # the issuer CIK, not a requirement to select one of its share classes.
        if candidates and len({issuer_key(item) for item in candidates}) == 1:
            identity = candidates[0]
    if identity is None or not identity.verified:
        raise SourceReadError("blocked", "verified_issuer_unavailable")
    entity_result = resolver.identify(request.entity, market=request.market)
    if entity_result.resolved is not None:
        entity_candidates = (entity_result.resolved,)
    else:
        entity_candidates = exact_candidates(entity_result)
    if not entity_candidates or any(issuer_key(item) != issuer_key(identity)
                                    for item in entity_candidates):
        raise SourceReadError("blocked", "requested_issuer_conflict")
    return identity


SOURCE_SCOPE_METHOD = "sec-primary-dei/1"
SOURCE_COVER_SCOPE_METHOD = "sec-primary-cover/1"
SOURCE_XML_SCOPE_METHOD = "sec-primary-xml/1"
_SEC_XML_MIMES = frozenset({"application/xml", "text/xml"})


def sec_original(ref, market, document_kind):
    return (
        market == "US"
        and ref.mime_type in {"text/html", "application/xhtml+xml", *_SEC_XML_MIMES}
        and document_kind in {"regulatory_filing", "annual_report", "quarterly_report"}
    )


def _reusable_sec_scope(ref, identity, patch, proof):
    """Reuse original DEI evidence, never canonical import labels alone.

    The existing append-only assertion carries the extractor's observed primary
    CIK, as well as hash/value/field locator. A locator naming CIK while containing
    only the imported company name is not an original-issuer observation.
    """
    cik = identity.identifiers.get("cik")
    if not cik or not cik.isdigit():
        return None
    cik = str(int(cik))
    issuers = {"entity": identity.canonical_name, "market": identity.market,
               "security_id": identity.security_id}
    fields = {"fiscal_year": "DocumentFiscalYearFocus",
              "fiscal_period": "DocumentFiscalPeriodFocus",
              "form_type": "DocumentType", "period_end": "DocumentPeriodEndDate"}
    for key, locator in {**dict.fromkeys(issuers, "EntityCentralIndexKey"), **fields}.items():
        observation = proof.get(key)
        if (not isinstance(observation, dict) or patch.get(key) is None
                or observation.get("value") != patch[key]
                or observation.get("content_sha256") != ref.content_sha256
                or observation.get("locator") != "primary-dei:/" + locator
                or observation.get("extraction_method") != SOURCE_SCOPE_METHOD):
            return None
        if key in issuers and (patch[key] != issuers[key]
                or observation.get("issuer_record_id") != identity.source_record_id
                or observation.get("primary_cik") != cik):
            return None
    title = proof.get("title")
    if (not isinstance(title, dict) or title.get("content_sha256") != ref.content_sha256
            or title.get("value") != patch.get("title")
            or title.get("locator") != "html:/html/head/title"
            or title.get("extraction_method") != SOURCE_SCOPE_METHOD):
        return None
    return {"cik": cik, "fiscal_year": patch["fiscal_year"],
            "fiscal_period": patch["fiscal_period"], "form_type": patch["form_type"],
            "report_date": patch["period_end"], "title": patch.get("title")}



@dataclass(frozen=True)
class SourceScopeQualification:
    """Original filing facts, shared by candidate selection and verified read.

    This checks the current SourceRecord's issuer/period declarations, and any
    given source request. It adds no research assumptions, approval or storage.
    """
    ref: Any
    identity: Any
    expected: dict[str, Any]
    document_kind: str
    primary: dict[str, Any] | None
    registered_archive_cik: str | None = None

    @property
    def diagnostics(self) -> tuple[dict[str, str], ...]:
        """Diagnostic observations (e.g. inactive/delisted issuer) without blocking verified reads."""
        if getattr(self.identity, "active", None) is False:
            return ({"reason": "inactive_issuer"},)
        return ()

    @property
    def requires_fiscal_scope(self) -> bool:
        form = self.expected.get("form_type")
        return (
            self.document_kind in {"annual_report", "quarterly_report"}
            or any(self.expected.get(key) is not None for key in ("fiscal_year", "fiscal_period", "period_end"))
            or (isinstance(form, str) and form.removesuffix("/A") in SEC_FISCAL_FORMS - {"40-F"})
        )

    @property
    def needs_original(self) -> bool:
        return self.primary is None

    def scope(self, data, *, budget=None, extractor=None):

        if budget is not None and callable(getattr(budget, "check", None)):
            budget.check()
        try:
            primary = self.primary
            if primary is None:
                if data is None:
                    raise SourceReadError("unavailable", "scope_buffer_missing")
                if self.ref.mime_type in _SEC_XML_MIMES:
                    primary = dayu_fiscal_metadata.extract_sec_xml_submission_identity(data)
                elif self.requires_fiscal_scope:
                    try:
                        primary = (extractor or dayu_fiscal_metadata.extract_sec_scope)(data)
                    except dayu_fiscal_metadata.FiscalMetadataError:
                        fallback = dayu_fiscal_metadata.extract_sec_filing_identity(
                            data,
                            verified_issuer_name=self.identity.canonical_name,
                            registered_archive_cik=self.registered_archive_cik,
                        )
                        if (
                            not dayu_fiscal_metadata.looks_periodic_sec_form(
                                fallback["form_type"], fallback.get("title"),
                            )
                            and fallback["form_type"].removesuffix("/A") not in SEC_FISCAL_FORMS
                        ):
                            primary = fallback
                        elif (
                            extractor is None
                            and self.registered_archive_cik is not None
                            and fallback.get("issuer_from_cover")
                            and fallback.get("fiscal_year") is not None
                            and fallback.get("fiscal_period") is not None
                        ):
                            primary = fallback
                        else:
                            raise
                else:
                    primary = dayu_fiscal_metadata.extract_sec_filing_identity(
                        data, verified_issuer_name=self.identity.canonical_name,
                        registered_archive_cik=self.registered_archive_cik,
                    )
        except dayu_fiscal_metadata.FiscalMetadataError as exc:
            raise SourceReadError("blocked", exc.error_code) from exc
        cik = self.identity.identifiers.get("cik")
        if not cik or not cik.isdigit() or str(int(cik)) != primary["cik"]:
            raise SourceReadError("blocked", "primary_issuer_conflict")
        if budget is not None and callable(getattr(budget, "check", None)):
            budget.check()
        return primary

    def verify_primary_scope(self, data, *, budget=None):
        """Verify issuer, form and fiscal scope from primary DEI."""
        primary = self.scope(data, budget=budget)
        if (any(value is not None and value != primary.get(key)
                for key, value in self.expected.items() if key != "period_end")
                or (self.document_kind == "annual_report"
                    and primary["form_type"].removesuffix("/A") not in SEC_ANNUAL_FORMS)
                or (self.document_kind == "quarterly_report"
                    and primary["form_type"].removesuffix("/A") not in SEC_QUARTERLY_FORMS)):
            raise SourceReadError("blocked", "primary_scope_conflict")
        return primary

    def verify(self, data, *, budget=None):
        primary = self.verify_primary_scope(data, budget=budget)
        if self.primary is None and (self.requires_fiscal_scope or self.expected.get("period_end") is not None):
            try:
                primary = dayu_fiscal_metadata.complete_sec_primary(primary)
            except dayu_fiscal_metadata.FiscalMetadataError as exc:
                raise SourceReadError("blocked", exc.error_code) from exc
        if self.expected.get("period_end") is not None and self.expected["period_end"] != primary["report_date"]:
            raise SourceReadError("blocked", "primary_scope_conflict")
        if budget is not None and callable(getattr(budget, "check", None)):
            budget.check()
        return primary


def sec_archive_cik(value: object) -> str | None:
    """Return the CIK from a registered official SEC archive address."""
    if not isinstance(value, str):
        return None
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or parsed.hostname not in {"www.sec.gov", "sec.gov"}
            or parsed.username or parsed.password or parsed.port not in {None, 443}):
        return None
    match = re.fullmatch(r"/Archives/edgar/data/([0-9]+)/.+", parsed.path)
    return str(int(match[1])) if match else None


def _primary_archive_cik(metadata) -> str | None:
    """A cover fallback can use only a specifically named SEC archive document."""
    ciks = set()
    for field in ("source_url", "https_url"):
        url = metadata.get(field)
        cik = sec_archive_cik(url)
        if cik is None:
            continue
        match = re.fullmatch(
            r"/Archives/edgar/data/[0-9]+/[0-9]{18}/([A-Za-z0-9_.-]+\.html?)",
            urlsplit(url).path,
            re.IGNORECASE,
        )
        if match is not None and not match[1].lower().endswith(("-index.htm", "-index.html")):
            ciks.add(cik)
    return next(iter(ciks)) if len(ciks) == 1 else None


def _registered_sec_cik(metadata):
    """Read registered issuer provenance, not a claim of raw DEI extraction.

    Never reconstruct an archive URL or infer CIK from an accession/ticker.
    The unchanged source URL is an observed SourceRecord fact. Its CIK is
    compared with the registered-company binding and raw scope; it is neither
    that company binding nor evidence of original DEI extraction.
    """

    ciks = set()
    for field in ("cik", "company_id"):
        value = metadata.get(field)
        if value is not None:
            if not isinstance(value, str) or not value.isdigit():
                raise SourceReadError("blocked", "primary_identity_unresolved")
            ciks.add(str(int(value)))
    for field in ("source_url", "https_url"):
        try:
            cik = sec_archive_cik(metadata.get(field))
        except ValueError as exc:
            raise SourceReadError("blocked", "primary_identity_unresolved") from exc
        if cik is not None:
            ciks.add(cik)
    if len(ciks) > 1:
        raise SourceReadError("blocked", "primary_issuer_conflict")
    return next(iter(ciks), None)


def proved_sec_identity(ref, metadata, patch, proof):
    """Original issuer binding does not depend on unrelated date completeness."""

    observation = proof.get("entity")
    if not isinstance(observation, dict):
        return None
    cik = observation.get("primary_cik")
    record_id = observation.get("issuer_record_id")
    if (not isinstance(cik, str) or not re.fullmatch(r"[0-9]+", cik)
            or not isinstance(record_id, str) or not record_id.strip()):
        return None
    labels = {"entity": metadata.get("display_name") or metadata.get("entity") or metadata.get("company_name"),
              "market": metadata.get("market"), "security_id": metadata.get("security_id")}
    if any(labels.get(key) != patch.get(key) for key in labels):
        return None
    identity = SimpleNamespace(canonical_name=patch.get("entity"), market=patch.get("market"),
                               security_id=patch.get("security_id"), source_record_id=record_id,
                               identifiers={"cik": str(int(cik))})
    issuer_proofs = {
        (SOURCE_SCOPE_METHOD, "primary-dei:/EntityCentralIndexKey"),
        (SOURCE_XML_SCOPE_METHOD, "primary-xml:/issuerCik"),
    }
    for key in ('entity','market','security_id'):
        item=proof.get(key)
        if (not isinstance(item,dict) or item.get('value') != patch.get(key)
                or item.get('content_sha256') != ref.content_sha256
                or (item.get('extraction_method'), item.get('locator')) not in issuer_proofs
                or item.get('issuer_record_id') != record_id
                or item.get('primary_cik') != str(int(cik))):
            return None
    return identity


def proved_sec_issuer(ref, metadata, patch, proof):
    """Reuse only complete original DEI scope for positive filing access."""
    identity=proved_sec_identity(ref,metadata,patch,proof)
    if identity is None:
        return None
    return identity if _reusable_sec_scope(ref, identity, patch, proof) is not None else None


def observed_sec_scope_fields(ref, patch, proof):
    """Project only individually bound fields; unknowns cannot make a match."""
    fields={'fiscal_year':{(SOURCE_SCOPE_METHOD,'primary-dei:/DocumentFiscalYearFocus')},
            'fiscal_period':{(SOURCE_SCOPE_METHOD,'primary-dei:/DocumentFiscalPeriodFocus')},
            'form_type':{(SOURCE_SCOPE_METHOD,'primary-dei:/DocumentType'),
                         (SOURCE_XML_SCOPE_METHOD,'primary-xml:/submissionType')},
            'period_end':{(SOURCE_SCOPE_METHOD,'primary-dei:/DocumentPeriodEndDate')}}
    observed={key:patch[key] for key in ('entity','market','security_id')}
    for key,allowed in fields.items():
        item=proof.get(key)
        if (isinstance(item,dict) and item.get('value') == patch.get(key)
                and item.get('content_sha256') == ref.content_sha256
                and (item.get('extraction_method'), item.get('locator')) in allowed):
            observed[key]=patch.get(key)
    if observed.get('form_type'):
        observed['document_kind']=sec_primary_document_kind(observed['form_type'])
    return observed


def source_scope_qualification(
    catalog, ref, *, metadata, request=None, identity=None, identity_cache_dir=None, issuer_only: bool = False,
):
    """Build one SourceRecord scope observation, with no original read/write.

    Request matching remains the resolver's responsibility. This owner compares
    registered issuer provenance and declared scope with original DEI. Existing
    complete proof uses SHA alone; incomplete proof uses the same verified buffer.
    Issuer browse can reuse the established DEI identity of a filing whose
    recorded period date is incomplete.
    """

    market = getattr(request, "market", None) or metadata.get("market")
    kind = getattr(request, "document_kind", None) or metadata.get("document_kind")
    if not sec_original(ref, market, kind):
        return None
    form = getattr(request, "form_type", None) or metadata.get("form_type")
    expected = {key: getattr(request, key, None) if getattr(request, key, None) is not None else metadata.get(key)
                for key in ("fiscal_year", "fiscal_period", "form_type")}
    expected["form_type"] = form
    expected["period_end"] = metadata.get("period_end")
    prior = get_verified_assertion(catalog.reader, ref.source_id, ref.content_sha256, reader="steady")
    try:
        previous = evidence_payload(prior["evidence_json"], prior["assertion_id"]) if prior else {}
    except ValueError as exc:
        raise SourceReadError("blocked", "local_fact_validation_failed") from exc
    patch = previous.get("source_fact_patch") or {}
    proof = previous.get("source_fact_evidence") or {}
    registered_cik = _registered_sec_cik(metadata)
    if identity is None:
        identity_proof = proved_sec_identity if issuer_only else proved_sec_issuer
        identity = identity_proof(ref, metadata, patch, proof)
    if identity is None:
        # URL CIK describes where the bytes came from; it does not prove that
        # the imported company labels belong to that CIK. Observe the existing
        # registered company once only when its original binding is missing.
        source_identity = SimpleNamespace(
            entity=metadata.get("display_name") or metadata.get("entity") or metadata.get("company_name") or metadata.get("security_id"),
            market=market, security_id=metadata.get("security_id"))
        try:
            identity = source_issuer_identity(catalog, source_identity, identity_cache_dir)
        except (ValueError, SourceReadError) as exc:
            raise SourceReadError("blocked", "primary_identity_unresolved") from exc
    cik = identity.identifiers.get("cik")
    if registered_cik and (not isinstance(cik, str) or not re.fullmatch(r"[0-9]+", cik)
                           or str(int(cik)) != registered_cik):
        raise SourceReadError("blocked", "primary_issuer_conflict")
    primary = _reusable_sec_scope(ref, identity, patch, proof)
    return SourceScopeQualification(ref, identity, expected, kind, primary, _primary_archive_cik(metadata))


__all__ = [
    "SOURCE_SCOPE_METHOD",
    "SOURCE_COVER_SCOPE_METHOD",
    "SOURCE_XML_SCOPE_METHOD",
    "SourceScopeQualification",
    "observed_sec_scope_fields",
    "proved_sec_identity",
    "proved_sec_issuer",
    "sec_archive_cik",
    "sec_original",
    "source_issuer_identity",
    "source_scope_qualification",
]
