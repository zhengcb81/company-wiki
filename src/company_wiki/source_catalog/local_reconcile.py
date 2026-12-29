"""Explicit local intake: prove existing facts, then use the unchanged public reader."""

from __future__ import annotations
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
import re
import os
from typing import Any
from urllib.parse import urlsplit

from company_wiki.parser_adapters import NativePdfError, read_native_pdf_prefix

from .assertion_service import (
    SOURCE_FACT_FIELDS,
    evidence_payload,
    get_verified_assertion,
    restore_document_facts,
    source_issuer_identity,
    source_scope_qualification,
    validate_source_facts,
    sec_original,
    sec_archive_cik,
    SOURCE_SCOPE_METHOD as SEC_SCOPE_METHOD,
    SOURCE_COVER_SCOPE_METHOD as SEC_COVER_SCOPE_METHOD,
    SOURCE_XML_SCOPE_METHOD as SEC_XML_SCOPE_METHOD,
)
from .dayu_fiscal_metadata import extract_sec_scope, complete_sec_primary, FiscalMetadataError
from .document_kinds import document_kind_matches, sec_primary_document_kind
from .identity_candidates import iter_identity_filing_candidates
from .policy import root_is_reusable_for_filing
from .optional_sec_cache import read_optional_sec_cache
from .reader import LocationRegistration
from .local_inventory import (
    LocalPrepareLimits,
    LocalReadBudget,
    metadata_retirement,
    observe_document,
    read_registered_sidecar,
)
from .resolver import (
    SourceRequest,
    SourceResolver,
    compare_provider_original,
)
from .source_location import inside_configured_roots, is_hydration_required
from .source_reader import FilingReuseObservation, SourceReadError, SourceRef, SourceVersionReader
from .source_group_scope import SourceRegistrationScope
from .lock import CatalogOperationLockedError
from .canonical_scope import (
    HistoricalCaptureScopes, ScopeRelation, qualified_source_scope, scope_entity_exact, scope_relatedness,
)
from .source_availability import capture_observation, verified_open_observation
from .adapter_dispatch import discover_issuer_paths
from .metadata_observation import observe_metadata
from .document_kinds import PERIODIC_DOCUMENT_KINDS
from .source_availability import stored_availability_evidence
from .qualification import qualify_source

SCHEMA = "local-source-prepare/1"

_NOISE_REASONS = frozenset({
    "local_metadata_incomplete",
    "local_document_kind_unresolved",
    "fiscal_period_unresolved",
})


@dataclass
class _PreparationProgress:
    """Per-call history across discovery recursion; never persisted as state."""
    operations: list[dict[str, Any]] = field(default_factory=list)
    diagnostics: list[dict[str, Any]] = field(default_factory=list)
    verified_reuse: FilingReuseObservation | None = None
    verified_original_url: str | None = None
    # Only actual owner proof in this call may establish non-relevance.
    not_relevant_documents: set[str] = field(default_factory=set)

    def observe_issuer(self, identity: object) -> None:
        if getattr(identity, "active", None) is False:
            observation = {"reason": "inactive_issuer"}
            if observation not in self.diagnostics:
                self.diagnostics.append(observation)

    def record_operation(self, operation: dict[str, Any]) -> None:
        """Both intake paths retain the same pathless completed-owner facts."""
        self.operations.append({key: value for key, value in operation.items()
                                if key not in {"source_ref", "verified_locations"}})

    def record_invalid_sec_metadata(self, ref: SourceRef, reason: str, *, cache: bool) -> None:
        diagnostic: dict[str, Any] = {
            "reason": "optional_sec_cache_ignored" if cache else "sec_publication_sidecar_ignored",
            "failure_reason": reason,
        }
        if _diagnostic_ref_valid(ref):
            diagnostic["source_ref"] = asdict(ref)
        if diagnostic not in self.diagnostics:
            self.diagnostics.append(diagnostic)

    def record_unresolved(self, ref: SourceRef, reason: str) -> None:
        """Expose pathless logical identity only; this is not availability proof.

        Deduplication keeps the list bounded by distinct unresolved sources in
        this call.  No fixed count cap: trimming the caller's own result to
        hit a representation quota would be silent evidence loss (R7).
        """
        # Never project exception text, unrecognised reason values or storage metadata.
        failure_reason = (reason if reason in _NOISE_REASONS
                          else "local_fact_validation_failed")
        diagnostic: dict[str, Any] = {
            "reason": "unresolved_source_reference_invalid",
            "failure_reason": failure_reason,
        }
        if _diagnostic_ref_valid(ref):
            diagnostic["reason"] = "local_candidate_scope_unresolved"
            diagnostic["source_ref"] = asdict(ref)
        if diagnostic not in self.diagnostics:
            self.diagnostics.append(diagnostic)


def _diagnostic_ref_valid(ref: SourceRef) -> bool:
    """Validate the existing six-field value without reading a catalog or original."""
    if type(ref) is not SourceRef:
        return False
    digest = ref.content_sha256
    return (
        ref.schema_version == "2.0"
        and isinstance(digest, str)
        and re.fullmatch(r"[0-9a-f]{64}", digest) is not None
        and ref.document_id == "urn:company-wiki:document:sha256:" + digest
        and ref.source_id == "urn:company-wiki:source:sha256:" + digest
        and type(ref.byte_size) is int
        and 0 <= ref.byte_size <= 2**63 - 1
        and isinstance(ref.mime_type, str)
        and re.fullmatch(r"[A-Za-z0-9!#$&^_.+-]{1,127}/[A-Za-z0-9!#$&^_.+-]{1,127}", ref.mime_type) is not None
    )


def _result(status, reason, *, ref=None, blocks=False, operations=(), diagnostics=()):
    return {
        "schema_version": SCHEMA,
        "status": status,
        "reason": reason,
        "source_ref": asdict(ref) if ref else None,
        "blocks_download": blocks,
        "operations": list(operations),
        "diagnostics": list(diagnostics),
        "download_events": 0,
    }


def _identity(catalog, request, cache_dir):
    return source_issuer_identity(catalog, request, cache_dir)


def _register_local_sources(catalog, *, root_id, relative_paths, budget) -> dict[str, LocationRegistration]:
    """A quarantined requested original is a gap, not an empty local lake.

    Group attachment diagnostics do not veto a healthy primary. The scanner
    continues to own hashing/registration; this observes its requested results.
    """
    catalog.register_sources(root_id=root_id, relative_paths=relative_paths, budget=budget)
    locations = {}
    for primary in {relative.removesuffix(".source.json") for relative in relative_paths}:
        location = catalog.reader.location_registration(root_id, primary)
        if location is None or (location.role == "original_primary" and (
                not location.source_id or location.status not in {"active", "retired"})):
            raise SourceReadError("unavailable", "local_original_registration_failed")
        locations[primary] = location
    return locations


def _sec_cache_observation(cached, ref, primary):
    """Prove that provider metadata describes these exact original bytes."""
    meta, sha = cached.metadata, cached.content_sha256
    original_name = cached.original_name
    accession = meta.get("accession_number") or meta.get("internal_document_id")
    if (
        meta.get("is_deleted") is not False
        or meta.get("ingest_complete") is not True
        or str(meta.get("company_id", "")).lstrip("0") != primary["cik"]
        or meta.get("primary_document") != original_name
        or meta.get("form_type") != primary["form_type"]
        or meta.get("report_date") != primary["report_date"]
        or not isinstance(accession, str)
        or not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession)
    ):
        raise SourceReadError("blocked", "provider_cache_identity_conflict")
    files = meta.get("files")
    matching = (
        [x for x in files if isinstance(x, dict) and x.get("name") == original_name]
        if isinstance(files, list)
        else []
    )
    if (
        len(matching) != 1
        or matching[0].get("sha256") != ref.content_sha256
        or matching[0].get("size") != ref.byte_size
    ):
        raise SourceReadError("blocked", "provider_cache_byte_binding_conflict")
    published = meta.get("filing_date")
    if published is not None:
        try:
            if date.fromisoformat(published).isoformat() != published:
                raise ValueError()
        except (ValueError, TypeError) as original_error:
            raise SourceReadError("blocked", "publication_date_invalid") from original_error
    url = matching[0].get("source_url")
    if url is not None and _sec_archive_publication(url) != (primary["cik"], _sec_accession(accession)):
        raise SourceReadError("blocked", "provider_cache_url_conflict")
    # An accession identifies a disclosure containing several files. An alias
    # establishes its publication date but cannot supply an unverified raw URL.
    bound_url = url if url is not None and urlsplit(url).path.rsplit("/", 1)[-1] == original_name else None
    return {
        "published_date": published,
        "source_url": bound_url,
        "provider": "sec",
        "provider_document_id": accession,
        "locator": cached.locator,
        "metadata_sha256": sha,
    }


def _sec_archive_publication(url):
    """Extract publication identity from an official archive URL, excluding the filename."""
    try:
        cik = sec_archive_cik(url)
    except ValueError:
        return None
    if cik is None:
        return None
    entry = re.fullmatch(r"/Archives/edgar/data/[0-9]+/([0-9]{18})/[^/]+", urlsplit(url).path)
    return (cik, entry[1]) if entry else None


def _sec_accession(value):
    if isinstance(value, str) and re.fullmatch(r"(?:[0-9]{18}|[0-9]{10}-[0-9]{2}-[0-9]{6})", value):
        return value.replace("-", "")
    return value


def _sec_publication_field(key, value):
    if key == "source_url":
        return _sec_archive_publication(value) or value
    if key == "provider_document_id":
        return _sec_accession(value)
    return value


def _competes_with_verified_publication(observation, prior):
    prior_archive = _sec_archive_publication(prior.get("source_url"))
    identity = {
        "published_date": prior.get("published_date") or prior.get("filing_date"),
        "source_url": prior.get("source_url"),
        "provider_document_id": prior.get("provider_document_id") or (prior_archive[1] if prior_archive else None),
    }
    # Provider identifies how bytes were captured, rather than the SEC disclosure itself.
    return any(prior_value is not None and observation[key] is not None
               and _sec_publication_field(key, prior_value) != _sec_publication_field(key, observation[key])
               for key, prior_value in identity.items())


def _sec_publication_metadata(catalog, original, budget, *, kind, observe, on_invalid, prior):
    """Read and compare optional observations without borrowing fields across publications."""
    observations = []
    for location in original.locations:
        cached = read_registered_sidecar(
            catalog, original.ref, location, kind=kind, budget=budget,
            on_invalid_metadata=on_invalid,
        )
        if cached is None:
            continue
        observation = read_optional_sec_cache(lambda: observe(cached), on_invalid=on_invalid)
        if observation is None:
            continue
        if _competes_with_verified_publication(observation, prior):
            on_invalid("provider_cache_publication_conflict")
            continue
        observations.append(observation)
    if not observations:
        return None
    for key in ("published_date", "source_url", "provider_document_id"):
        values = {_sec_publication_field(key, entry[key]) for entry in observations if entry[key] is not None}
        if len(values) > 1:
            on_invalid("provider_cache_publication_conflict")
            return None
    # Retain one coherent observation and its locator/hash, preferring proven dates.
    return next((entry for entry in observations if entry["published_date"]), observations[0])


def _sec_sidecar_observation(cached, ref, identity, primary):
    """Validate a publication declaration independently of source eligibility."""
    meta, sha = cached.metadata, cached.content_sha256
    if (meta.get("content_sha256") != ref.content_sha256
            or (meta.get("market"), meta.get("security_id")) != (identity.market, identity.security_id)
            or meta.get("entity") != identity.canonical_name):
        raise SourceReadError("blocked", "provider_cache_identity_conflict")
    published = meta.get("published_date") or meta.get("filing_date")
    if published is not None:
        try:
            if date.fromisoformat(published).isoformat() != published:
                raise ValueError()
        except (ValueError, TypeError) as original_error:
            raise SourceReadError("blocked", "publication_date_invalid") from original_error
    fields = {key: meta.get(key) for key in ("source_url", "provider", "provider_document_id")}
    fields["published_date"] = published
    try:
        validate_source_facts(fields, {
            key: {"value": value, "locator": cached.locator} for key, value in fields.items()
        })
    except ValueError as exc:
        raise SourceReadError("blocked", "provider_cache_identity_conflict") from exc
    try:
        issuer = sec_archive_cik(fields["source_url"])
    except ValueError as exc:
        raise SourceReadError("blocked", "provider_cache_url_conflict") from exc
    archive = _sec_archive_publication(fields["source_url"])
    declared = fields["provider_document_id"]
    if (issuer is not None and issuer != primary["cik"]
            or archive and declared and re.fullmatch(r"[0-9]{18}", _sec_accession(declared))
            and archive[1] != _sec_accession(declared)):
        raise SourceReadError("blocked", "provider_cache_url_conflict")
    return {**fields, "locator": cached.locator, "metadata_sha256": sha}


def _prior_source_facts(catalog, ref):
    prior = get_verified_assertion(catalog.reader, ref.source_id, ref.content_sha256, reader="steady")
    previous = evidence_payload(prior["evidence_json"], prior["assertion_id"]) if prior else {}
    return previous.get("source_fact_patch") or {}, previous.get("source_fact_evidence") or {}


def _scope_matches(primary, request):
    # Only the periodic SEC families constrain the primary form; every other
    # request kind (generic regulatory, IR, prospectus, datasets) is unchanged.
    kind_ok = (request.document_kind not in {"annual_report", "quarterly_report"}
               or document_kind_matches(request.document_kind,
                                        sec_primary_document_kind(primary["form_type"])))
    return (all(getattr(request, key) is None or getattr(request, key) == primary.get(key)
                for key in ("fiscal_year", "fiscal_period", "form_type"))
            and kind_ok)



_CN_CODE_BOUND_TITLE = re.compile(
    r"[^,，。:：;；!?]{1,100}(?:公司|集团)"
    r"(?P<title>(?:20\d{2}|投资者关系活动|投资者交流活动).*)")
_CN_TITLE_REFERENCE = re.compile(r"^(?:请(?:查阅|参阅|参考)|参见|详见)")


def _cn_cover_titles(lines, name, *, coded):
    """Bounded standalone headings; a matching code permits a legal-name prefix.

    Display abbreviations are not legal-name dictionaries. Identity has already
    been checked on this page; prose punctuation never becomes a title prefix.
    """
    # A wrapped reference and its bare title suffix remain the same source
    # proposition. A newline cannot turn a referenced report into this report.
    referenced=set()
    reference_open=False
    for index,line in enumerate(lines):
        reference_open = reference_open or bool(_CN_TITLE_REFERENCE.match(line))
        if reference_open:
            referenced.add(index)
            if line.rstrip('”’\"）)]').endswith(('。','；',';','！','!','？','?')):
                reference_open=False
    for start in range(min(12,len(lines))):
        for width in range(1,4):
            if referenced.intersection(range(start,min(start+width,len(lines)))):
                continue
            original=''.join(lines[start:start+width])
            if _CN_TITLE_REFERENCE.match(original):
                continue
            title=original.removeprefix(name)
            if coded:
                match=_CN_CODE_BOUND_TITLE.fullmatch(original)
                if match:
                    title=match['title']
            yield original,title


def _cn_ipo_prospectus_cover(pages, identity, digest):
    """Only a native cover block binds IPO scope; body mentions cannot name it.

    All text is already within the existing three-page read budget. Check the
    full frontmatter for contradictions before returning any positive proof:
    a positive earlier page never authorises a different or unbound cover
    elsewhere in the same frontmatter.
    """
    name = re.sub(r"\s+", "", identity.canonical_name)
    title = "首次公开发行股票招股说明书"
    periodic = re.compile(r"(20\d{2})年?(半年度|年度|第一季度|第二季度|第三季度|第四季度)报告(?:[（(](?:修订|更正|更新).*?[）)])?")
    found = []
    seen_title = False
    conflict = False
    for number, text in enumerate(pages, 1):
        lines = [re.sub(r"\s+", "", line) for line in text.splitlines() if line.strip()][:40]
        codes = set(re.findall(r"(?:股票|证券)代码[:：]?([0-9]{6})(?!\d)", re.sub(r"\s+", "", text)))
        if codes and codes != {identity.security_id}:
            conflict = True
        for _, heading in _cn_cover_titles(lines, name, coded=True):
            if periodic.fullmatch(heading) or heading in {
                "投资者关系活动记录表", "投资者关系活动记录", "投资者交流活动记录表"
            }:
                conflict = True
        for start in range(min(12, len(lines))):
            for width in range(1, 4):
                if "".join(lines[start:start+width]) != title:
                    continue
                seen_title = True
                issuer_bound = False
                prefix_valid = True
                for line in lines[:start]:
                    code = re.fullmatch(r"(?:股票|证券)代码[:：]?([0-9]{6})", line)
                    company = re.fullmatch(r"[\w（）()·]{1,100}(?:公司|集团)", line)
                    if line == name:
                        issuer_bound = True
                    elif code:
                        issuer_bound = issuer_bound or code[1] == identity.security_id
                        prefix_valid = prefix_valid and code[1] == identity.security_id
                    elif company:
                        # A short name is not an authority for another legal
                        # name, including a subsidiary sharing that substring.
                        # Only the exact known issuer line or code can bind it.
                        prefix_valid = False
                    elif re.fullmatch(r"证券简称[:：]?" + re.escape(name), line):
                        issuer_bound = True
                    elif re.fullmatch(r"[A-Za-z0-9&.,()\-]{1,200}", line):
                        pass  # English spelling/page number, not issuer authority.
                    elif re.fullmatch(r"[（(](?:住所|注册地址)[:：].{1,200}[）)]", line):
                        pass
                    else:
                        prefix_valid = False
                if prefix_valid and issuer_bound:
                    found.append(number)
                else:
                    # A positive earlier page cannot authorise a different or
                    # unbound IPO cover elsewhere in the same frontmatter.
                    conflict = True
    if not seen_title:
        return None
    if conflict or not found:
        raise SourceReadError("blocked", "local_document_kind_unresolved")
    facts = {"entity": identity.canonical_name, "market": identity.market,
             "security_id": identity.security_id, "document_kind": "prospectus",
             "title": title, "fiscal_year": None, "fiscal_period": None}
    return facts, {key: {"value": value, "locator": f"pdf:page:{found[0]}:ipo-prospectus-cover",
                        "content_sha256": digest, "extraction_method": "cn-ipo-prospectus-cover/1"}
                   for key, value in facts.items()}


def _cn_cover_scope(original, identity, budget, *, allow_other_kinds=False):
    """Observe a bounded periodic cover, never turn its filename into facts."""
    try:
        pages = read_native_pdf_prefix(
            original.data, max_pages=3, max_chars_per_page=20_000, checkpoint=budget.check,
        )
    except NativePdfError as exc:
        raise SourceReadError("blocked", "local_original_unreadable") from exc
    if allow_other_kinds:
        prospectus = _cn_ipo_prospectus_cover(pages, identity, original.ref.content_sha256)
        if prospectus is not None:
            return prospectus
    for number, text in enumerate(pages, 1):
        compact = re.sub(r"\s+", "", text)
        name = re.sub(r"\s+", "", identity.canonical_name)
        named = name in compact
        codes = set(re.findall(r"(?:股票|证券)代码[:：]?([0-9]{6})(?!\d)", compact))
        if codes and codes != {identity.security_id}:
            raise SourceReadError("blocked", "primary_issuer_conflict")
        coded = identity.security_id in codes
        if not (named or coded):
            continue
        lines = [re.sub(r"\s+", "", line) for line in text.splitlines() if line.strip()][:40]
        titles=tuple(_cn_cover_titles(lines,name,coded=coded))
        ir_title = next((original for original,title in titles if title in {
            "投资者关系活动记录表", "投资者关系活动记录", "投资者交流活动记录表"}), None)
        if ir_title and allow_other_kinds:
            facts = {"entity": identity.canonical_name, "market": identity.market,
                     "security_id": identity.security_id, "document_kind": "investor_relations",
                     "title": ir_title, "fiscal_year": None, "fiscal_period": None}
            return facts, {key: {"value": value, "locator": f"pdf:page:{number}:document-title",
                                "content_sha256": original.ref.content_sha256,
                                "extraction_method": "cn-document-title/1"} for key, value in facts.items()}
        if any(re.search(r"投资者关系活动记录|招股说明书|募集说明书|[问答][:：]", line) for line in lines[:12]):
            raise SourceReadError("blocked", "local_document_kind_unresolved")
        match = None
        for _,title in titles:
            match = re.fullmatch(r"(20\d{2})年?(半年度|年度|第一季度|第二季度|第三季度|第四季度)报告(?:[（(](?:修订|更正|更新).*?[）)])?", title)
            if match is not None:
                break
        if match is None and allow_other_kinds:
            summary_match = None
            for _, title in titles:
                summary_match = re.fullmatch(
                    r"(20\d{2})年?(半年度|年度|第一季度|第二季度|第三季度|第四季度)报告摘要(?:[（(].*?[）)])?",
                    title,
                )
                if summary_match is not None:
                    break
            if summary_match is not None:
                facts = {
                    "entity": identity.canonical_name,
                    "market": identity.market,
                    "security_id": identity.security_id,
                    "document_kind": "regulatory_filing",
                    "fiscal_year": None,
                    "fiscal_period": None,
                    "title": f"{identity.canonical_name} {summary_match[0]}",
                }
                evidence = {
                    key: {
                        "value": value,
                        "locator": f"pdf:page:{number}:periodic-summary-cover",
                        "content_sha256": original.ref.content_sha256,
                        "extraction_method": "cn-periodic-summary-cover/1",
                    }
                    for key, value in facts.items()
                }
                return facts, evidence
        if match is None:
            continue
        label = match[2]
        period = {"年度": "FY", "半年度": "H1", "第一季度": "Q1", "第二季度": "Q2", "第三季度": "Q3", "第四季度": "Q4"}[label]
        kind = "annual_report" if period == "FY" else ("semi_annual_report" if period == "H1" else "quarterly_report")
        facts = {"entity": identity.canonical_name, "market": identity.market,
                 "security_id": identity.security_id, "document_kind": kind,
                 "fiscal_year": int(match[1]), "fiscal_period": period,
                 "title": f"{identity.canonical_name} {match[0]}"}
        evidence = {key: {"value": value, "locator": f"pdf:page:{number}:periodic-cover",
                          "content_sha256": original.ref.content_sha256,
                          "extraction_method": "cn-periodic-cover/1"} for key, value in facts.items()}
        return facts, evidence
    raise SourceReadError("blocked", "local_metadata_incomplete")


def _sec_fact_observations(ref, identity, facts, primary, publication_proof):
    issuer_keys = {"entity", "market", "security_id"}
    form_keys = {"form_type", "document_kind"}
    locators = {
        **dict.fromkeys(issuer_keys, "primary-dei:/EntityCentralIndexKey"),
        **dict.fromkeys(form_keys, "primary-dei:/DocumentType"),
        "period_end": "primary-dei:/DocumentPeriodEndDate",
        "fiscal_year": "primary-dei:/DocumentFiscalYearFocus",
        "fiscal_period": "primary-dei:/DocumentFiscalPeriodFocus",
        "title": "html:/html/head/title",
    }
    cover = set()
    xml_keys = set()
    if primary.get("kind") == "primary_xml":
        xml_keys.update(issuer_keys | form_keys)
        locators.update(dict.fromkeys(issuer_keys, "primary-xml:/issuerCik"))
        locators.update(dict.fromkeys(form_keys, "primary-xml:/submissionType"))
    if primary.get("issuer_from_cover"):
        cover.update(issuer_keys)
        locators.update(dict.fromkeys(issuer_keys, "html:/body/cover/registrant"))
    if primary.get("form_from_cover"):
        cover.update(form_keys)
        locators.update(dict.fromkeys(form_keys, "html:/body/cover/form"))
    evidence = {
        key: {
            "locator": locators[key], "value": value, "content_sha256": ref.content_sha256,
            "issuer_record_id": identity.source_record_id,
            "extraction_method": (
                SEC_XML_SCOPE_METHOD if key in xml_keys
                else (SEC_COVER_SCOPE_METHOD if key in cover else SEC_SCOPE_METHOD)
            ),
        }
        for key, value in facts.items()
        if key in locators
    }
    for key in issuer_keys:
        evidence[key]["primary_cik"] = primary["cik"]
    evidence.update(publication_proof)
    return evidence


def _proven_facts(
    catalog, original, identity, request, budget, *, progress, claimed_match=False, match_scope=True,
):
    ref = original.ref
    prior_patch, prior_proof = _prior_source_facts(catalog, ref)
    qualification = source_scope_qualification(catalog, ref,
        metadata={"market": identity.market, "document_kind": request.document_kind,
                  "form_type": prior_patch.get("form_type"), "source_url": prior_patch.get("source_url")},
        request=request, identity=identity)
    if qualification is not None:
        reused_scope = not qualification.needs_original
        primary = qualification.scope(original.data, budget=budget, extractor=extract_sec_scope)
        matches = _scope_matches(primary, request)
        if match_scope and not matches:
            if claimed_match:
                raise SourceReadError("blocked", "primary_scope_conflict")
            return None, None
        if not reused_scope and matches and qualification.requires_fiscal_scope:
            primary = complete_sec_primary(primary)
        # Discovery records the source's actual observed scope, including a
        # different period, so bounded retries can move past it. Irrelevance
        # does not require publication/provider details from another period.
        cache = None
        if matches and primary.get("report_date") is not None:
            def report_invalid(reason):
                progress.record_invalid_sec_metadata(ref, reason, cache=True)

            cache = _sec_publication_metadata(
                catalog, original, budget, kind="sec_provider_meta", prior=prior_patch,
                observe=lambda cached: _sec_cache_observation(cached, ref, primary),
                on_invalid=report_invalid,
            )
            if cache is None and not prior_patch.get("published_date"):
                cache = _sec_publication_metadata(
                    catalog, original, budget, kind="source_sidecar", prior=prior_patch,
                    observe=lambda cached: _sec_sidecar_observation(cached, ref, identity, primary),
                    on_invalid=lambda reason: progress.record_invalid_sec_metadata(ref, reason, cache=False),
                )
        # Verified facts are already bound to this source's original hash.
        publication = {}
        publication_proof = {}
        for key in ("published_date", "filing_date", "source_url", "provider", "provider_document_id"):
            cache_key = "published_date" if key == "filing_date" else key
            value = prior_patch.get(key)
            proof = prior_proof.get(key)
            if value is None and cache is not None and cache.get(cache_key) is not None:
                value = cache[cache_key]
                proof = {"locator": cache["locator"], "value": value,
                         "metadata_sha256": cache["metadata_sha256"], "content_sha256": ref.content_sha256}
            if value is not None or key in {"published_date", "filing_date", "source_url"}:
                publication[key] = value
                publication_proof[key] = proof or {
                    "locator": "source-metadata:unknown", "value": value, "content_sha256": ref.content_sha256,
                }
        facts = {
            "entity": identity.canonical_name,
            "market": identity.market,
            "security_id": identity.security_id,
            "document_kind": sec_primary_document_kind(primary['form_type']),
            "fiscal_year": primary["fiscal_year"],
            "fiscal_period": primary["fiscal_period"],
            "period_end": primary.get("report_date"),
            "form_type": primary["form_type"],
            "title": primary.get("title"),
            **publication,
        }
        facts = {
            key: value for key, value in facts.items()
            if value is not None or key in publication or (key == "title" and primary.get("kind") != "primary_xml")
        }
        evidence = _sec_fact_observations(ref, identity, facts, primary, publication_proof)
        return facts, evidence
    # Other already-verified source fact declarations can be rechecked against their actual bytes.
    required = {"entity", "market", "security_id", "document_kind"}
    if request.fiscal_year is not None:
        required.add("fiscal_year")
    if request.fiscal_period is not None:
        required.add("fiscal_period")
    identity_conflict = any(prior_patch.get(key) not in (None, expected) for key, expected in (
        ("market", identity.market), ("security_id", identity.security_id)))
    if identity_conflict or not required <= set(prior_patch) or any(
        prior_patch.get(key) is None for key in required
    ):
        if ref.mime_type == "application/pdf" and identity.market == "CN":
            facts, proof = _cn_cover_scope(original, identity, budget, allow_other_kinds=True)
            facts["published_date"] = None if identity_conflict else prior_patch.get("published_date")
            proof["published_date"] = (None if identity_conflict else prior_proof.get("published_date")) or {
                "locator": "source-metadata:publication-unknown", "value": facts["published_date"]}
            return facts, proof
        raise SourceReadError("blocked", "local_metadata_incomplete")
    if (prior_patch["market"], prior_patch["security_id"]) != (
        identity.market,
        identity.security_id,
    ):
        raise SourceReadError("blocked", "primary_identity_unresolved")
    if match_scope and any(
        getattr(request, key) is not None
        and getattr(request, key) != prior_patch.get(key)
        for key in ("fiscal_year", "fiscal_period", "document_kind")
    ):
        return None, None
    return {
        key: value for key, value in prior_patch.items() if key in SOURCE_FACT_FIELDS
    }, prior_proof


def _facts_with_availability(catalog, original, identity, request, budget, **options):
    facts, evidence = _proven_facts(catalog, original, identity, request, budget, **options)
    if facts is None:
        return None, None
    facts.setdefault("published_date", None)
    if facts["published_date"] is None:
        previous = evidence.get("published_date", {})
        observation = {**previous, "value": None,
                       "locator": "source-observation:publication-unknown"}
        # Preserve the earliest owner-verified observation across retries.
        observation.setdefault("verified_open", verified_open_observation(original))
        irrelevant_sec_scope = (options.get("match_scope") is False and identity.market == "US"
                                and not _scope_matches(facts,request))
        captured = None if irrelevant_sec_scope else capture_observation(catalog, original.ref, budget=budget)
        if captured is not None:
            observation["availability_capture"] = captured
        evidence["published_date"] = observation
    return facts, evidence


def _verified_scope_skip_reason(scope, request: SourceRequest, *, ref: SourceRef) -> str | None:
    """Return a non-blocking skip reason for already-verified non-target originals."""
    if sec_original(ref, request.market, request.document_kind):
        # US SEC HTML/XML originals carry intrinsic DEI/XML proof that may
        # repair a mislabeled market declaration; never skip them on market mismatch.
        return None
    if (
        scope.authority in {
            "source-facts",
            "historical-canonical-request",
            "historical-third-party-dataset",
        }
        and request.market is not None
        and scope.facts.get("market") is not None
        and str(scope.facts["market"]).strip().upper() != request.market.strip().upper()
    ):
        return "other_market_source_facts"
    if (
        scope.authority == "source-facts"
        and scope.facts.get("document_kind") == "regulatory_filing"
        and scope.facts.get("fiscal_year") is None
        and request.fiscal_year is not None
    ):
        same_listing = (
            (
                request.market is None
                or scope.facts.get("market") is None
                or str(scope.facts["market"]).strip().upper() == request.market.strip().upper()
            )
            and (
                request.security_id is None
                or scope.facts.get("security_id") is None
                or str(scope.facts["security_id"]).strip().casefold()
                == request.security_id.strip().casefold()
            )
        )
        published_date = scope.facts.get("published_date")
        if same_listing and isinstance(published_date, str):
            try:
                parsed_date = date.fromisoformat(published_date)
            except ValueError:
                parsed_date = None
            if (
                parsed_date is not None
                and parsed_date.isoformat() == published_date
                and parsed_date.year < request.fiscal_year
            ):
                return "published_before_requested_fiscal_year"
    return None


def _discover_source_groups(catalog, identity, budget, request, *, identity_cache_dir=None,
                            historical=None, _progress=None):
    """Finite issuer-layout metadata enumeration, separate from raw verification."""
    changed = False
    discovery_gaps: list[tuple[str, str]] = []
    unresolved_originals: list[tuple[str, str]] = []
    progress = _progress or _PreparationProgress()
    excluded = progress.not_relevant_documents
    if identity is None:
        names = {request.entity, request.security_id}
        security_ids = (request.security_id, request.security_id)
    else:
        names = {identity.canonical_name, identity.ticker, identity.security_id}
        security_ids = (identity.ticker, identity.security_id)

    def record_discovery_gap(status: str, reason: str) -> None:
        observation = (status, reason)
        if observation not in discovery_gaps:
            discovery_gaps.append(observation)
            progress.diagnostics.append({"reason": reason})

    def local_path(path, root, *, directory):
        budget.check()
        try:
            status = path.lstat()
        except FileNotFoundError:
            return False
        if is_hydration_required(status):
            record_discovery_gap("unavailable", "placeholder_not_hydrated")
            return False
        if path.is_symlink():
            return False
        return (path.is_dir() if directory else path.is_file()) and inside_configured_roots(
            Path(os.path.realpath(path)), (root,))

    _scan_limit_reasons = frozenset({
        "local_candidate_limit",
        "local_prepare_deadline",
        "budget_exceeded",
        "local_source_group_limit",
        "local_discovery_entry_limit",
    })

    def _first_serious_unresolved() -> tuple[str, str] | None:
        return next((item for item in unresolved_originals if item[1] not in _NOISE_REASONS), None)

    try:
        for root in catalog.config.roots:
            if not root_is_reusable_for_filing(root, catalog.config):
                continue
            def is_registered_primary(relative):
                location = catalog.reader.location_registration(root.root_id, relative)
                return (location is not None and location.role == "original_primary"
                        and bool(location.source_id) and location.status in {"active", "retired"})

            selected = discover_issuer_paths(
                root, names=tuple(names), security_ids=security_ids,
                is_local=lambda path, *, directory: local_path(path, root, directory=directory),
                metadata_reader=budget.metadata_reader(root.path),
                observe_group=budget.observe_group, observe_entry=budget.observe_entry,
                is_registered_primary=is_registered_primary,
                record_unresolved_primary=lambda reason: record_discovery_gap("blocked", reason),
            )
            def priority(relative):
                # Hints order work only. Qualification below observes actual bytes.
                name = Path(relative).name.casefold()
                year_hit = request.fiscal_year is not None and str(request.fiscal_year) in name
                period_tokens = {"FY": ("annual", "年报", "年度"), "H1": ("h1", "半年", "中期"),
                                 "Q1": ("q1", "一季"), "Q2": ("q2", "二季"),
                                 "Q3": ("q3", "三季"), "Q4": ("q4", "四季")}
                period_hit = any(token in name for token in period_tokens.get(request.fiscal_period, ()))
                return (not year_hit, not period_hit, relative)

            for relative in sorted(selected, key=priority):
                location = catalog.reader.location_registration(root.root_id, relative)
                if location is None or location.role != "original_primary":
                    # Each completed registration/proof survives a later bound.
                    if budget.max_candidates is not None and budget.candidates >= budget.max_candidates:
                        serious = _first_serious_unresolved()
                        if serious is not None:
                            raise SourceReadError(serious[0], serious[1])
                        raise SourceReadError("unavailable", "local_candidate_limit")
                    registered = _register_local_sources(catalog, root_id=root.root_id, relative_paths={relative}, budget=budget)
                    changed = True
                    location = registered.get(relative)
                document_id = location.document_id if location is not None and location.role == "original_primary" else None
                if document_id in excluded:
                    continue
                row = catalog.reader.exact_source_version(document_id) if document_id is not None else None
                if row is None:
                    raise SourceReadError("unavailable", "local_original_registration_failed")
                ref = SourceRef(row["document_id"], row["source_id"], row["content_sha256"], row["byte_size"], row["mime_type"])
                metadata = observe_metadata(row["metadata_json"]).metadata
                scope = qualified_source_scope(
                    catalog, ref,
                    {"document_kind": row["document_kind"], "metadata": metadata},
                    historical=historical,
                )
                skip_reason = _verified_scope_skip_reason(scope, request, ref=ref)
                if skip_reason is not None:
                    diag = {"document_id": ref.document_id, "reason": skip_reason}
                    if diag not in progress.diagnostics:
                        progress.diagnostics.append(diag)
                    continue
                relation = scope_relatedness(scope, request)
                if relation is ScopeRelation.NOT_RELEVANT:
                    continue
                period_known = scope.facts.get("document_kind") not in PERIODIC_DOCUMENT_KINDS or (
                    type(scope.facts.get("fiscal_year")) is int and bool(scope.facts.get("fiscal_period")))
                date_observed = bool(scope.facts.get("published_date")) or stored_availability_evidence(catalog, ref, budget=budget) is not None
                if (relation is ScopeRelation.MATCH and scope.authority == "source-facts" and period_known
                        and date_observed and row['document_kind'] == scope.facts['document_kind']):
                    # Discovery consumes stored scope proof. The final selected
                    # version is opened once below; do not re-open every old PDF.
                    continue
                try:
                    # Requested names may locate files. An identity obtained from
                    # one original can qualify only that original, even when the
                    # next original is in the same issuer directory.
                    source_identity = identity or scope.identity() or _identity(catalog, request, identity_cache_dir)

                    def prove(original):
                        # Persist original scope so bounded retries can skip a
                        # proved old period without rereading the same original.
                        return _facts_with_availability(catalog, original, source_identity, request, budget,
                                                        progress=progress, match_scope=False)

                    operation = restore_document_facts(catalog, ref=ref, retirement_observation=observe_document(catalog, ref.document_id, budget=budget),
                                                       budget=budget, fact_replay=prove, as_of_date=request.as_of_date)
                    if operation["status"] == "not_relevant":
                        excluded.add(ref.document_id)
                    else:
                        progress.record_operation(operation)
                    changed = True
                except (SourceReadError, FiscalMetadataError, ValueError, OSError, CatalogOperationLockedError) as exc:
                    if isinstance(exc, SourceReadError) and exc.reason in {"budget_exceeded", "cancelled", "local_prepare_deadline"}:
                        if exc.reason != "cancelled":
                            serious = _first_serious_unresolved()
                            if serious is not None:
                                raise SourceReadError(serious[0], serious[1]) from exc
                        raise
                    if not isinstance(exc, SourceReadError) or exc.reason != "local_original_missing":
                        reason = getattr(
                            exc, "reason", getattr(exc, "error_code", "local_fact_validation_failed")
                        )
                        progress.record_unresolved(ref, reason)
                        unresolved_originals.append((
                            getattr(exc, "status", "unavailable" if isinstance(exc, CatalogOperationLockedError) else "blocked"),
                            reason,
                        ))
                        if reason in _NOISE_REASONS:
                            excluded.add(ref.document_id)
                if (request.mode != "latest_as_of" and not discovery_gaps and not _first_serious_unresolved()
                        and SourceVersionReader(catalog).query_local(request).status == "found"):
                    return True
    except SourceReadError as exc:
        if exc.reason in _scan_limit_reasons:
            serious = _first_serious_unresolved()
            if serious is not None:
                raise SourceReadError(serious[0], serious[1]) from exc
        raise
    serious = _first_serious_unresolved()
    if serious is not None:
        # Only genuine safety/integrity/issuer conflicts block preparation.
        # Unrecognized metadata noise stays in progress.diagnostics as
        # non-blocking evidence without vetoing valid matches or downloads (R7).
        raise SourceReadError(serious[0], serious[1])
    if discovery_gaps:
        # Missing group-level hints do not veto separately verified exact bytes.
        # Finish visible candidates first so a real conflicting match survives.
        if (request.mode != "latest_as_of"
                and SourceVersionReader(catalog).query_local(request).status in {"found", "ambiguous"}):
            return changed
        status, reason = discovery_gaps[0]
        raise SourceReadError(status, reason)
    return changed


def _prepare_local_source(
    catalog,
    request: SourceRequest,
    *,
    identity_cache_dir: Path | None = None,
    limits: LocalPrepareLimits | None = None,
    registrations: tuple[SourceRegistrationScope, ...] = (),
    _discovery_done=False,
    _budget=None,
    _progress=None,
) -> dict[str, Any]:
    """Explicit bounded writer composition; source-query stays read only."""
    if not isinstance(request, SourceRequest):
        raise TypeError("request must be SourceRequest")
    budget = _budget or LocalReadBudget(limits or LocalPrepareLimits())
    progress = _progress or _PreparationProgress()
    historical = HistoricalCaptureScopes(catalog, budget)
    if not catalog.config.database_path.exists():
        # Explicit prepare owns a finite writer operation; pure query/open
        # keeps its read-only missing-catalog refusal.
        _ = catalog.store
    reader = SourceVersionReader(catalog)
    query = reader.query_local(request)
    identity = None
    if request.mode == "latest_as_of" and not _discovery_done:
        if query.matches:
            ref = query.matches[0]
            identity = qualified_source_scope(catalog, ref, {"document_kind": request.document_kind}).identity()
        if identity is None:
            try:
                identity = _identity(catalog, request, identity_cache_dir)
            except (ValueError, SourceReadError):
                pass  # Search by request hints when local issuer resolution is unavailable.
        _discover_source_groups(catalog, identity, budget, request,
                                identity_cache_dir=identity_cache_dir,
                                historical=historical, _progress=progress)
        return _prepare_local_source(catalog, request, identity_cache_dir=identity_cache_dir,
            limits=limits, _discovery_done=True, _budget=budget, _progress=progress)
    claimed_matches = {ref.document_id for ref in query.matches} if query.status == "found" else set()
    if query.status == "found":
        ref = query.matches[0]
        ready_reason = "local_source_reconciled" if _discovery_done else "existing_active_source"
        observed = progress.verified_reuse
        if (observed is not None and not progress.operations and observed.request_id == request.request_id
                and observed.source_ref == ref):
            budget.check()
            return _result("ready", ready_reason, ref=ref)
        try:
            metadata = reader.describe_version(ref) if request.market is None else None
            market = request.market if metadata is None else metadata.get("market")
            if not sec_original(ref, market, request.document_kind):
                reader.verify_version(ref, purpose="filing_reuse", budget=budget)
                return _result("ready", ready_reason, ref=ref)
            qualification = source_scope_qualification(catalog, ref,
                metadata=metadata if metadata is not None else reader.describe_version(ref),
                request=request, identity_cache_dir=identity_cache_dir)
            if (qualification is None or qualification.primary is not None
                    or not qualification.requires_fiscal_scope):
                reader.verify_version_with_scope(
                    ref,
                    purpose="filing_reuse",
                    budget=budget,
                    scope_qualification=qualification,
                )
                if qualification is not None:
                    progress.observe_issuer(qualification.identity)
                return _result("ready", ready_reason, ref=ref, diagnostics=progress.diagnostics)
        except (ValueError, SourceReadError) as exc:
            return _result(getattr(exc, "status", "blocked"),
                           getattr(exc, "reason", "local_fact_validation_failed"), blocks=True,
                           operations=progress.operations, diagnostics=progress.diagnostics)
        # Layout discovery may leave a registered version untouched. Its
        # cached declaration still needs intrinsic original scope proof.
        identity = qualification.identity
    if query.status == "ambiguous":
        return _result("ambiguous", query.reason, blocks=True)
    if budget.max_candidates is not None and (
        sum(len(scope.relative_paths) for scope in registrations) > budget.max_candidates
    ):
        raise ValueError("registration scope exceeds local limit")
    for scope in registrations:
        budget.check()
        _register_local_sources(catalog,
            root_id=scope.root_id, relative_paths=set(scope.relative_paths), budget=budget
        )
    resolver = SourceResolver(catalog)
    identity_tokens = resolver.filing_identity_tokens(request, identity_cache_dir=identity_cache_dir)
    indexed_candidates = iter_identity_filing_candidates(
        catalog, document_kind=request.document_kind, source_statuses=("active", "retired"),
        identity_tokens=identity_tokens,
    )
    diagnostics = progress.diagnostics
    operations = progress.operations
    qualified_documents = set()
    targeted = False
    eligible = []
    known_identity = None
    registered_issuer = False
    for candidate in indexed_candidates:
        budget.check()
        metadata = resolver.project_source_metadata(candidate)
        if not resolver.entity_matches(
            request.entity, candidate, metadata=metadata,
            identity_tokens=identity_tokens,
        ):
            continue
        registered_issuer = True
        if candidate["document_id"] in progress.not_relevant_documents:
            continue
        row = catalog.reader.exact_source_version(candidate["document_id"])
        ref = SourceRef(row["document_id"],row["source_id"],row["content_sha256"],row["byte_size"],row["mime_type"])
        body_owner = (sec_original(ref, request.market, request.document_kind)
                      or request.market == "CN" and ref.mime_type == "application/pdf")
        identity_match = resolver.match_source_identity(
            market=request.market,
            security_id=request.security_id,
            issuer_link_id=request.issuer_link_id,
            metadata=metadata,
        )
        if identity_match == "incomplete" and not body_owner:
            diagnostics.append({
                "document_id": candidate["document_id"],
                "reason": "registered_identity_incomplete",
            })
            continue
        if identity_match == "conflict" and not body_owner:
            diagnostics.append({"document_id": candidate["document_id"], "reason": "registered_identity_conflict"})
            continue
        if progress.verified_original_url is not None:
            asset_relation = compare_provider_original(metadata, request, progress.verified_original_url)
            if asset_relation == "same":
                # The strict observed-URL reuse failed before this narrowed retry.
                return _result("blocked", "provider_original_scope_conflict", blocks=True,
                               operations=operations, diagnostics=diagnostics)
            if asset_relation == "different":
                progress.not_relevant_documents.add(ref.document_id)
                continue
        qualified = qualified_source_scope(catalog,ref,candidate,historical=historical)
        skip_reason = _verified_scope_skip_reason(qualified, request, ref=ref)
        if skip_reason is not None:
            diag = {"document_id": ref.document_id, "reason": skip_reason}
            if diag not in diagnostics:
                diagnostics.append(diag)
            continue
        relation = scope_relatedness(qualified,request)
        if relation is ScopeRelation.NOT_RELEVANT:
            # An alias/listing-only exclusion never donates an issuer identity.
            if scope_entity_exact(qualified, request):
                known_identity = known_identity or qualified.identity()
            diagnostics.append({"document_id":ref.document_id,"reason":"trusted_scope_not_relevant"})
            continue
        eligible.append(candidate)
        if relation is ScopeRelation.MATCH and qualified.authority == "source-facts":
            known_identity = known_identity or qualified.identity()
    if not registered_issuer:
        if not _discovery_done:
            try:
                identity = _identity(catalog, request, identity_cache_dir)
            except (ValueError, SourceReadError):
                return _result("not_found", "no_registered_local_source")
            if _discover_source_groups(catalog, identity, budget, request,
                                       historical=historical, _progress=progress):
                return _prepare_local_source(
                    catalog,
                    request,
                    identity_cache_dir=identity_cache_dir,
                    limits=limits,
                    _discovery_done=True,
                    _budget=budget,
                    _progress=progress,
                )
        return _result("not_found", "no_registered_local_source")
    candidates = eligible
    if not candidates:
        if not _discovery_done:
            discovery_identity = known_identity
            if discovery_identity is None:
                try:
                    discovery_identity = _identity(catalog, request, identity_cache_dir)
                except (ValueError, SourceReadError):
                    discovery_identity = None
            if discovery_identity is not None and _discover_source_groups(
                catalog, discovery_identity, budget, request, historical=historical, _progress=progress
            ):
                return _prepare_local_source(catalog,request,identity_cache_dir=identity_cache_dir,
                    limits=limits,_discovery_done=True,_budget=budget, _progress=progress)
        return _result("not_found","no_matching_local_period",diagnostics=diagnostics)
    try:
        identity = identity or known_identity or _identity(catalog, request, identity_cache_dir)
    except (ValueError, SourceReadError) as exc:
        return _result(
            "blocked",
            getattr(exc, "reason", "verified_issuer_unavailable"),
            blocks=True,
        )
    progress.observe_issuer(identity)
    if budget.max_candidates is not None and len(candidates) > budget.max_candidates:
        return _result("unavailable", "local_candidate_limit", blocks=True)
    for candidate in candidates:
        budget.check()
        row = catalog.reader.exact_source_version(candidate["document_id"])
        ref = SourceRef(
            row["document_id"],
            row["source_id"],
            row["content_sha256"],
            row["byte_size"],
            row["mime_type"],
        )
        try:
            observed = observe_document(catalog, ref.document_id, budget=budget)
            if row["source_status"] == "retired" and not metadata_retirement(observed):
                raise SourceReadError("blocked", "retirement_not_metadata_only")
            observed_facts = []

            def qualify(checked):
                facts, evidence = _facts_with_availability(
                    catalog, checked, identity, request, budget,
                    progress=progress,
                    claimed_match=ref.document_id in claimed_matches,
                    match_scope=False,
                )
                observed_facts.append(facts)
                return facts, evidence

            operation = restore_document_facts(
                catalog,
                ref=ref,
                retirement_observation=observed,
                budget=budget,
                fact_replay=qualify,
                as_of_date=request.as_of_date,
            )
            if operation["status"] == "not_relevant":
                progress.not_relevant_documents.add(ref.document_id)
                continue
            facts = observed_facts[0]
            progress.record_operation(operation)
            observed_scope = qualified_source_scope(catalog,ref,
                {"document_kind":facts["document_kind"]},historical=historical)
            if scope_relatedness(observed_scope,request) is ScopeRelation.NOT_RELEVANT:
                progress.not_relevant_documents.add(ref.document_id)
                continue
            targeted = True
            qualified_documents.add(ref.document_id)
            if facts["published_date"] is not None and facts["published_date"] > request.as_of_date:
                diagnostics.append(
                    {
                        "document_id": ref.document_id,
                        "reason": "publication_after_as_of",
                    }
                )
            elif facts["published_date"] is None:
                date_quality = qualify_source(None, as_of_date=request.as_of_date,
                    availability_evidence=stored_availability_evidence(catalog, ref, budget=budget), source_sha256=ref.content_sha256)
                if not date_quality.historical_date_eligible:
                    diagnostics.append({"document_id": ref.document_id, "reason": "publication_date_unknown"})
        except (
            SourceReadError,
            FiscalMetadataError,
            ValueError,
            OSError,
            CatalogOperationLockedError,
        ) as exc:
            if isinstance(exc, SourceReadError) and exc.reason == "local_original_missing":
                diagnostics.append({"document_id": ref.document_id, "reason": exc.reason})
                continue
            if isinstance(exc, SourceReadError) and exc.reason in {
                "budget_exceeded", "cancelled", "local_prepare_deadline",
                "local_source_group_limit", "local_discovery_entry_limit",
            }:
                raise
            reason = getattr(
                exc,
                "reason",
                (
                    "local_reconcile_busy"
                    if isinstance(exc, CatalogOperationLockedError)
                    else getattr(
                        exc, "error_code", "local_fact_validation_failed"
                    )
                ),
            )
            if reason in _NOISE_REASONS:
                progress.record_unresolved(ref, reason)
                progress.not_relevant_documents.add(ref.document_id)
                continue
            targeted = True
            diagnostics.append(
                {
                    "document_id": ref.document_id,
                    "reason": reason,
                    "status": getattr(
                        exc,
                        "status",
                        "unavailable"
                        if isinstance(exc, CatalogOperationLockedError)
                        else "blocked",
                    ),
                }
            )
    query = reader.query_local(request)
    if query.status == "found" and query.matches[0].document_id in qualified_documents:
        ref = query.matches[0]
        budget.check()
        return _result(
            "ready",
            "local_source_reconciled",
            ref=ref,
            operations=operations,
            diagnostics=diagnostics,
        )
    if query.status == "ambiguous":
        return _result(
            "ambiguous",
            query.reason,
            blocks=True,
            operations=operations,
            diagnostics=diagnostics,
        )
    if targeted:
        statuses = {x.get("status") for x in diagnostics}
        return _result(
            "unavailable" if "unavailable" in statuses else "blocked",
            "local_metadata_gap",
            blocks=True,
            operations=operations,
            diagnostics=diagnostics,
        )
    if not _discovery_done and _discover_source_groups(
        catalog, identity, budget, request, historical=historical, _progress=progress
    ):
        return _prepare_local_source(
            catalog,
            request,
            identity_cache_dir=identity_cache_dir,
            limits=limits,
            _discovery_done=True,
            _budget=budget,
            _progress=progress,
        )
    return _result(
        "not_found",
        "no_matching_local_period",
        operations=operations,
        diagnostics=diagnostics,
    )


def prepare_local_source(
    catalog,
    request: SourceRequest,
    *,
    identity_cache_dir: Path | None = None,
    limits: LocalPrepareLimits | None = None,
    registrations: tuple[SourceRegistrationScope, ...] = (),
) -> dict[str, Any]:
    """Return named local outcomes; a failed proof never means permission to fetch."""
    return prepare_local_source_operation(
        catalog, request, identity_cache_dir=identity_cache_dir,
        limits=limits, registrations=registrations,
    )


def prepare_local_source_operation(
    catalog, request: SourceRequest, *,
    identity_cache_dir: Path | None = None,
    limits: LocalPrepareLimits | None = None,
    registrations: tuple[SourceRegistrationScope, ...] = (),
    verified_reuse: FilingReuseObservation | None = None,
    verified_original_url: str | None = None,
) -> dict[str, Any]:
    """Internal composition may consume only this operation's owner proof."""
    budget = LocalReadBudget(limits or LocalPrepareLimits())
    progress = _PreparationProgress(verified_reuse=verified_reuse, verified_original_url=verified_original_url)
    try:
        result = _prepare_local_source(
            catalog,
            request,
            identity_cache_dir=identity_cache_dir,
            limits=limits,
            registrations=registrations,
            _budget=budget,
            _progress=progress,
        )
    except SourceReadError as exc:
        result = _result(exc.status, exc.reason, blocks=True)
    except CatalogOperationLockedError:
        result = _result("unavailable", "local_reconcile_busy", blocks=True)
    # The terminal refusal must not erase earlier completed operations or
    # observations. Retain the existing eight-field wire shape and reasons.
    progress.diagnostics.extend(item for item in budget.optional_metadata_diagnostics
                               if item not in progress.diagnostics)
    for key in ("operations", "diagnostics"):
        observed = list(getattr(progress, key))
        observed.extend(item for item in result[key] if item not in observed)
        result[key] = observed
    if result["status"] != "ready":
        result["operations"].append(budget.observation(reason=result["reason"]))
    return result


# Public owner port for acquisition consumers, defined with its public name
# so acquisition consumers never couple to an internal alias.

__all__ = ["prepare_local_source", "prepare_local_source_operation"]
