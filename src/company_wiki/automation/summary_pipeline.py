"""Single-document inline summary pipeline with 3-tier LLM fallback and hard cost caps.

Replaces the 13-table DAG/Lease/Outbox/Supervisor machinery with one direct,
crash-safe pipeline:

  1. Check immutable NarrativeArtifactStore for an existing visible bundle (reuse at $0).
  2. Open & verify source via SourceVersionReader (single pass, SHA-256 + admission).
  3. Parse & select evidence spans (PDF crash-isolated subprocess; HTML/MD/TXT inline).
  4. Skip LLM call ($0) if selection is ``skipped_no_narrative``.
  5. Otherwise invoke configured LLM provider chain in-process (e.g. minimax -> glm -> mimo),
     atomically reserving against the 2-table SummaryLedger ($2.00/day hard cap).
  6. Validate citations strictly against pinned EvidenceSpans, observe language
     diagnostically (R7: never hard-kill paid summaries), build canonical
     ``NarrativeBundle``, and commit atomically to ``NarrativeArtifactStore``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import logging
from pathlib import Path
import time
from typing import Any, cast

from company_wiki.document_model import NarrativeLanguageError, narrative_language_family
from company_wiki.document_normalization import html_content_type
from company_wiki.narrative_subject import NarrativeSubjectRef, publication_target
from company_wiki.source_catalog.catalog_facade import SourceCatalog
from company_wiki.source_catalog.config import load_catalog_config
from company_wiki.source_catalog.narrative_artifact_store import (
    NARRATIVE_BUNDLE_ROLE,
    NarrativeArtifactDraft,
    NarrativeArtifactNotVisibleError,
    NarrativeArtifactStore,
    NarrativeArtifactVersion,
)
from company_wiki.source_catalog.narrative_carriers import source_class_for
from company_wiki.source_catalog.narrative_evidence import (
    NARRATIVE_SELECTOR_NAME,
    resolve_narrative_selector_version,
)
from company_wiki.source_catalog.narrative_language import (
    detect_narrative_language,
    source_html_transport_charset,
)
from company_wiki.source_catalog.narrative_normalization import NarrativeNormalization
from company_wiki.source_catalog.narrative_official_json import (
    OfficialProjectionAdapterError,
    ProjectionLoader,
    VerifiedProjectionView,
    bind_projection_loader,
    select_verified_projection,
)
from company_wiki.source_catalog.narrative_pdf_reading import PdfReading
from company_wiki.source_catalog.narrative_selection import NarrativeMaterialError
from company_wiki.source_catalog.narrative_selector_binding import bind_narrative_selector
from company_wiki.source_catalog.source_reader import SourceReadError, SourceVersionReader
from company_wiki.source_contract import SourceRef

from .model_switches import is_provider_disabled
from .models import canonical_json, canonical_json_hash
from .narrative_batch_request import (
    NarrativeBatchItem,
    NarrativeBatchRequest,
    PROJECTED_BATCH_REQUEST_SCHEMA,
)
from .narrative_contracts import (
    BUNDLE_SCHEMA,
    NarrativeBundle,
    NarrativeContractError,
    NarrativeSelectResult,
    NarrativeSummaryResult,
    PROJECTED_BUNDLE_SCHEMA,
    PROJECTED_SELECT_RESULT_SCHEMA,
    PROJECTED_SUMMARY_RESULT_SCHEMA,
    PromptReviewValue,
    SUMMARY_RESULT_SCHEMA,
    SelectionValue,
    SourceMetadataValue,
    SourceRefValue,
)
from .narrative_http_model import (
    ModelCredentialsError,
    ModelEnvelopeError,
    ModelHTTPError,
    ModelOutputTruncatedError,
    ModelRequestTooLargeError,
    ModelResponseTooLargeError,
    NarrativeHTTPModel,
)
from .narrative_model import (
    ModelCitationError,
    ModelRateLimitError,
    ModelResponseError,
    ModelTimeoutError,
    NarrativeModel,
    NarrativeModelRequest,
    decode_model_draft,
)
from .narrative_output_language import observe_summary_language
from .parse_worker import ParseWorkerError, parse_and_select_source
from .summary_store import (
    DAILY_HARD_CAP_MICRO_USD,
    SummaryBudgetExceededError,
    SummaryLedger,
    compute_micro_usd,
    utc_now_iso,
)

__all__ = [
    "ModelTierSpec",
    "SummaryItemOutcome",
    "run_summary_batch",
    "summarize_item",
]

_logger = logging.getLogger(__name__)

_BUNDLE_PRODUCER_NAME = "company_wiki.narrative_bundle"
_BUNDLE_PRODUCER_VERSION = "1.0.0"

_TRANSIENT_ERRORS = frozenset({
    "MODEL_RATE_LIMIT",
    "MODEL_TIMEOUT",
    "MODEL_HTTP_SERVER_ERROR",
    "MODEL_HTTP_TRANSPORT",
    "MODEL_HTTP_INCOMPLETE",
    "MODEL_CREDENTIALS_INVALID",
    "MODEL_BUDGET_DENIED",
    "MODELS_DISABLED_BY_USER",
    "daily_summary_budget_exceeded",
    "PDF_PARSE_TIMEOUT",
    "IO_TRANSIENT",
})


@dataclass(frozen=True)
class ModelTierSpec:
    """One provider tier in the inline fallback chain (e.g. minimax -> glm -> mimo)."""

    provider: str
    model_options: dict[str, Any]
    pricing_version: str
    input_micro_usd_per_million_tokens: int
    output_micro_usd_per_million_tokens: int
    model_override: NarrativeModel | None = None

    @property
    def model_id(self) -> str:
        return str(self.model_options.get("model_id") or self.provider)

    @property
    def max_output_tokens(self) -> int:
        return int(self.model_options.get("max_output_tokens", 2400))

    def build_client(self) -> NarrativeModel:
        if self.model_override is not None:
            return self.model_override
        return NarrativeHTTPModel(**self.model_options)

    def estimate_worst_case_micro_usd(self, request_bytes_len: int) -> tuple[int, int]:
        # Conservative upper bound: ~1 token per 2 UTF-8 bytes + configured max_output_tokens.
        est_input_tokens = max(1, (request_bytes_len + 1) // 2)
        est_output_tokens = self.max_output_tokens
        micro = compute_micro_usd(
            est_input_tokens,
            est_output_tokens,
            input_micro_usd_per_million=self.input_micro_usd_per_million_tokens,
            output_micro_usd_per_million=self.output_micro_usd_per_million_tokens,
        )
        return micro, est_input_tokens + est_output_tokens


@dataclass(frozen=True)
class SummaryItemOutcome:
    item_key: str
    kind: str
    status: str  # completed | skipped | failed | deferred
    artifact_ref: dict[str, Any] | None = None
    errors: tuple[str, ...] = ()
    reused: bool = False

    def to_document_dict(self) -> dict[str, Any]:
        return {
            "document_id": self.item_key,
            "status": self.status,
            "artifact_ref": self.artifact_ref,
            "errors": list(self.errors),
        }

    def to_item_dict(self) -> dict[str, Any]:
        return {
            "item_key": self.item_key,
            "kind": self.kind,
            "status": self.status,
            "artifact_ref": self.artifact_ref,
            "errors": list(self.errors),
        }


def _artifact_ref_dict(version: NarrativeArtifactVersion) -> dict[str, Any]:
    return {
        "artifact_version_id": version.artifact_version_id,
        "content_sha256": version.content_sha256,
        "byte_size": version.byte_size,
        "selection_status": version.selection_status,
        "quality_status": version.quality_status,
    }


def _work_key_for_raw(ref: SourceRefValue) -> str:
    return canonical_json_hash(
        {
            "kind": "raw",
            "document_id": ref.document_id,
            "source_id": ref.source_id,
            "content_sha256": ref.content_sha256,
        }
    )


def _work_key_for_projection(item: NarrativeBatchItem) -> str:
    return canonical_json_hash(
        {
            "kind": "official_json",
            "projection_id": item.projection_id,
            "projection_sha256": item.projection_sha256,
        }
    )


def _reorder_tiers(
    tiers: Sequence[ModelTierSpec],
    ledger: SummaryLedger,
) -> list[ModelTierSpec]:
    items = list(tiers)
    if len(items) <= 1:
        return items
    cooled = SummaryLedger.recently_rate_limited_models(ledger.db_path)
    if not cooled:
        return items
    healthy = [t for t in items if t.model_id not in cooled]
    demoted = [t for t in items if t.model_id in cooled]
    return healthy + demoted if healthy else items


def _select_projection_item(
    item: NarrativeBatchItem,
    *,
    reader: SourceVersionReader,
    projection_loader: ProjectionLoader,
    selector_version: str | None,
) -> tuple[NarrativeSelectResult, VerifiedProjectionView]:
    assert item.projection_id is not None and item.projection_sha256 is not None
    subject_ref = NarrativeSubjectRef.for_official_json_projection(
        item_key=item.projection_id,
        subject_sha256=item.projection_sha256,
    )
    view = projection_loader(subject_ref)
    descriptions = [
        reader.describe_version(SourceRef(**ref)) for ref in view.subject.parent_source_refs
    ]
    kinds = {m.get("document_kind") for m in descriptions if m.get("document_kind")}
    titles = {m.get("title") for m in descriptions if m.get("title")}
    title = next(iter(titles)) if len(titles) == 1 else "Official JSON records"
    kind = next(iter(kinds)) if len(kinds) == 1 else "official_json_disclosure"
    bound_selector = bind_narrative_selector(selector_version=selector_version)
    package = select_verified_projection(view, title=str(title), selector=bound_selector)
    if view.language is None and package.status != "skipped_no_narrative":
        raise NarrativeMaterialError("SOURCE_LANGUAGE_UNDETERMINED", "projection language undetermined")
    if package.status == "blocked" or (
        not package.evidence_spans
        and (not package.coverage_complete or package.status != "skipped_no_narrative")
    ):
        raise NarrativeMaterialError("PARSER_INCOMPLETE", "projection has no usable selected evidence")

    producers = {(span.parser_name, span.parser_version) for span in view.evidence_spans}
    if not producers and view.coverage_complete:
        p_name, _, p_ver = view.subject.to_dict()["adapter"]["parser"].rpartition("/")
    elif len(producers) == 1:
        p_name, p_ver = next(iter(producers))
    else:
        raise NarrativeMaterialError("PARSER_INCOMPLETE", "projection has ambiguous parser identity")

    review = PromptReviewValue("not_reviewed", None, None, None, None)
    page_count = len(view.subject.parent_source_refs)
    selection = SelectionValue.from_dict(
        {
            "status": package.status,
            "coverage_complete": package.coverage_complete,
            "source_units": package.source_units,
            "candidate_count": package.candidate_count,
            "selected_count": len(package.evidence_spans),
            "omitted_candidate_count": package.omitted_candidate_count,
            "dropped_financial_count": package.dropped_financial_count,
            "pages_total": page_count,
            "pages_read": page_count,
            "lines_total": 0,
            "tables_total": 0,
            "tables_scanned": 0,
        }
    )
    raw: dict[str, Any] = {
        "schema_version": PROJECTED_SELECT_RESULT_SCHEMA,
        "subject_binding": view.subject.to_dict(),
        "source_metadata": {
            "source_class": "official_json",
            "title": str(title),
            "document_kind": str(kind),
            "language": view.language or "unknown",
        },
        "parser": {"name": p_name, "version": p_ver},
        "selector": {"name": NARRATIVE_SELECTOR_NAME, "version": bound_selector.selector_version},
        "selection": selection.to_dict(),
        "evidence_spans": [span.to_dict() for span in package.evidence_spans],
        "prompt_review": review.to_dict(),
        "summary_scope": "selected_evidence_only",
    }
    if package.reading_context is not None:
        raw["reading_context"] = package.reading_context
    return NarrativeSelectResult.from_dict(raw), view


def _invoke_model_with_fallback(
    *,
    selected: NarrativeSelectResult,
    run_id: str,
    document_id: str,
    tiers: Sequence[ModelTierSpec],
    ledger: SummaryLedger,
    daily_cap_micro_usd: int,
    run_cap_micro_usd: int | None,
    run_cap_tokens: int | None,
    deadline: float | None,
) -> tuple[NarrativeSummaryResult, str | None]:
    """Run inline 3-tier fallback across configured LLM providers."""
    ordered_tiers = _reorder_tiers(tiers, ledger)
    enabled_tiers = [
        t for t in ordered_tiers if not is_provider_disabled(t.provider, worker="company_wiki")
    ]
    if ordered_tiers and not enabled_tiers:
        return _failed_sentinel("MODELS_DISABLED_BY_USER")
    ordered_tiers = enabled_tiers
    model_request = NarrativeModelRequest.from_selection(selected)
    last_error_code = "MODEL_UNAVAILABLE"

    for tier in ordered_tiers:
        if is_provider_disabled(tier.provider, worker="company_wiki"):
            last_error_code = "MODELS_DISABLED_BY_USER"
            continue
        if deadline is not None and time.monotonic() >= deadline:
            return _failed_sentinel("MODEL_TIMEOUT")
        client = tier.build_client()
        est_bytes = len(model_request.instruction.encode("utf-8")) + len(
            model_request.data_json.encode("utf-8")
        )
        est_micro, est_tokens = tier.estimate_worst_case_micro_usd(est_bytes)
        reservation = ledger.reserve_usage(
            run_id=run_id,
            document_id=document_id,
            provider=tier.provider,
            model_id=tier.model_id,
            estimated_micro_usd=est_micro,
            estimated_tokens=est_tokens,
            daily_cap_micro_usd=daily_cap_micro_usd,
            run_cap_micro_usd=run_cap_micro_usd,
            run_cap_tokens=run_cap_tokens,
        )
        try:
            response = client.generate(model_request)
        except ModelRateLimitError:
            ledger.settle_usage(reservation.usage_id, status="failed", error_code="MODEL_RATE_LIMIT")
            last_error_code = "MODEL_RATE_LIMIT"
            continue
        except ModelCredentialsError:
            ledger.settle_usage(
                reservation.usage_id, status="failed", error_code="MODEL_CREDENTIALS_INVALID"
            )
            last_error_code = "MODEL_CREDENTIALS_INVALID"
            continue
        except ModelRequestTooLargeError:
            ledger.settle_usage(
                reservation.usage_id, status="failed", error_code="MODEL_REQUEST_TOO_LARGE"
            )
            return _failed_sentinel("MODEL_REQUEST_TOO_LARGE")
        except ModelResponseTooLargeError:
            ledger.settle_usage(
                reservation.usage_id, status="unknown", error_code="MODEL_RESPONSE_TOO_LARGE"
            )
            last_error_code = "MODEL_RESPONSE_TOO_LARGE"
            continue
        except ModelTimeoutError:
            ledger.settle_usage(reservation.usage_id, status="unknown", error_code="MODEL_TIMEOUT")
            last_error_code = "MODEL_TIMEOUT"
            continue
        except ModelHTTPError as exc:
            status = "failed" if not exc.retryable else "unknown"
            ledger.settle_usage(reservation.usage_id, status=status, error_code=exc.error_code)
            last_error_code = exc.error_code
            continue
        except (ModelOutputTruncatedError, ModelEnvelopeError) as exc:
            in_tok = exc.input_tokens or 0
            out_tok = exc.output_tokens or 0
            code = "MODEL_OUTPUT_TRUNCATED" if isinstance(exc, ModelOutputTruncatedError) else "MODEL_RESPONSE_INVALID"
            if exc.input_tokens is not None and exc.output_tokens is not None:
                charged = compute_micro_usd(
                    in_tok,
                    out_tok,
                    input_micro_usd_per_million=tier.input_micro_usd_per_million_tokens,
                    output_micro_usd_per_million=tier.output_micro_usd_per_million_tokens,
                )
                ledger.settle_usage(
                    reservation.usage_id,
                    status="settled",
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    charged_micro_usd=charged,
                    error_code=code,
                )
            else:
                ledger.settle_usage(reservation.usage_id, status="unknown", error_code=code)
            last_error_code = code
            continue
        except ModelResponseError:
            ledger.settle_usage(
                reservation.usage_id, status="unknown", error_code="MODEL_HTTP_TRANSPORT"
            )
            last_error_code = "MODEL_HTTP_TRANSPORT"
            continue

        # Paid call succeeded: settle exact usage immediately before decoding.
        in_tok = response.input_tokens or 0
        out_tok = response.output_tokens or 0
        if response.input_tokens is not None and response.output_tokens is not None:
            charged = compute_micro_usd(
                in_tok,
                out_tok,
                input_micro_usd_per_million=tier.input_micro_usd_per_million_tokens,
                output_micro_usd_per_million=tier.output_micro_usd_per_million_tokens,
            )
            ledger.settle_usage(
                reservation.usage_id,
                status="settled",
                input_tokens=in_tok,
                output_tokens=out_tok,
                charged_micro_usd=charged,
            )
        else:
            ledger.settle_usage(reservation.usage_id, status="unknown", error_code="USAGE_UNREPORTED")

        try:
            draft_dict = decode_model_draft(response, selected=selected)
        except (ModelCitationError, ModelResponseError, NarrativeContractError) as exc:
            _logger.warning(
                "summary decode failed document_id=%s model=%s error=%s",
                document_id,
                response.model_id,
                type(exc).__name__,
            )
            last_error_code = "SUMMARY_INVALID"
            continue

        projected = selected.subject.kind == "official_json"
        summary_raw: dict[str, Any] = {
            "schema_version": PROJECTED_SUMMARY_RESULT_SCHEMA if projected else SUMMARY_RESULT_SCHEMA,
            "language": selected.source_metadata.language,
            "translate": False,
            "status": "completed",
            "draft": draft_dict,
            "model": {
                "adapter_id": response.adapter_id,
                "model_id": response.model_id,
                "prompt_version": response.prompt_version,
                "response_sha256": response.response_sha256,
            },
            "prompt_review": selected.prompt_review.to_dict(),
        }
        if projected:
            summary_raw["subject_binding"] = selected.subject.to_dict()
        else:
            summary_raw["source_ref"] = selected.source_ref.to_dict()

        summary = NarrativeSummaryResult.from_dict(summary_raw)
        summary.validate_against(selected)
        # Diagnostic script check only (R7: never discard a paid summary).
        if summary.draft is not None:
            obs = observe_summary_language(
                summary.draft.claims, evidence_spans=selected.evidence_spans
            )
            if obs.state == "different":
                _logger.warning(
                    "SUMMARY_LANGUAGE_OBSERVED_DIFFERENT document_id=%s output=%s source=%s",
                    document_id,
                    obs.output_family,
                    obs.source_families,
                )
        return summary, None

    return _failed_sentinel(last_error_code)


def _failed_sentinel(code: str) -> tuple[Any, str]:
    return None, code


def _build_bundle(
    selected: NarrativeSelectResult,
    summary: NarrativeSummaryResult,
) -> NarrativeBundle:
    projected = selected.subject.kind == "official_json"
    summary_raw = summary.to_dict()
    quality = (
        "skipped_no_narrative"
        if summary.status == "summary_not_needed"
        else (
            "needs_review"
            if summary.draft is not None and summary.draft.status == "needs_review"
            else "verified"
        )
    )
    raw: dict[str, Any] = {
        "schema_version": PROJECTED_BUNDLE_SCHEMA if projected else BUNDLE_SCHEMA,
        "source_metadata": selected.source_metadata.to_dict(),
        "quality_status": quality,
        "selection": selected.selection.to_dict(),
        "evidence_spans": [span.to_dict() for span in selected.evidence_spans],
        "summary": {
            "status": summary_raw["status"],
            "translate": summary_raw["translate"],
            "draft": summary_raw["draft"],
            "model": summary_raw["model"],
        },
        "prompt_review": selected.prompt_review.to_dict(),
        "versions": {
            "parser": selected.parser.version,
            "selector": selected.selector.version,
            "material": (
                str(selected.transcript_lineage.values["extractor_version"])
                if selected.transcript_lineage is not None
                else None
            ),
            "model": summary.model.model_id if summary.model is not None else None,
            "prompt": summary.model.prompt_version if summary.model is not None else None,
            "bundle_producer": _BUNDLE_PRODUCER_VERSION,
        },
        "replay": {
            "required": True,
            "locator_count": len(selected.evidence_spans),
        },
    }
    if selected.reading_context is not None:
        raw["reading_context"] = selected.to_dict()["reading_context"]
    if projected:
        raw["subject_binding"] = selected.subject.to_dict()
    else:
        raw["source_ref"] = selected.source_ref.to_dict()
        raw["expected_read_policy_sha256"] = selected.expected_read_policy_sha256
        raw["transcript_lineage"] = (
            selected.transcript_lineage.to_dict() if selected.transcript_lineage is not None else None
        )
        raw["transcript_byte_bindings"] = [
            item.to_dict() for item in selected.transcript_byte_bindings
        ]
    bundle = NarrativeBundle.from_dict(raw)
    bundle.validate_against(selected, summary)
    return bundle


def _publish_bundle(
    artifacts: NarrativeArtifactStore,
    bundle: NarrativeBundle,
) -> NarrativeArtifactVersion:
    payload = canonical_json(bundle.to_dict()).encode("utf-8")
    bundle_sha = canonical_json_hash(bundle.to_dict())
    now = utc_now_iso()

    if bundle.subject.kind == "official_json":
        manifest = {
            "schema_version": "narrative-generation/2",
            "subject_binding": bundle.subject.to_dict(),
            "source_metadata": bundle.source_metadata.to_dict(),
            "selector_version": bundle.versions.selector,
            "model_id": bundle.versions.model,
            "prompt_version": bundle.versions.prompt,
        }
        generation_sha = canonical_json_hash(manifest)
        target = publication_target(bundle.subject, generation_sha)
        effect_key = canonical_json_hash(
            {"target": target, "bundle_sha256": bundle_sha, "producer": _BUNDLE_PRODUCER_VERSION}
        )
        effect_id = f"eff-{effect_key[:32]}"
        anchor = bundle.subject.anchor_ref
        work_key = canonical_json_hash(
            {
                "schema_version": "narrative-work-key/3.0",
                "subject_binding": bundle.subject.to_dict(),
                "generation_sha256": generation_sha,
                "artifact_role": NARRATIVE_BUNDLE_ROLE,
                "producer_name": _BUNDLE_PRODUCER_NAME,
                "producer_version": _BUNDLE_PRODUCER_VERSION,
                "publication_effect_key": effect_key,
            }
        )
        metadata = {
            "bundle_schema": bundle.schema_version,
            "summary_status": bundle.summary.status,
            "subject_binding": bundle.subject.to_dict(),
            "generation_manifest": manifest,
            "generation_sha256": generation_sha,
        }
        draft = NarrativeArtifactDraft(
            effect_id=effect_id,
            work_key=work_key,
            document_id=anchor["document_id"],
            source_id=anchor["source_id"],
            source_sha256=anchor["content_sha256"],
            producer_name=_BUNDLE_PRODUCER_NAME,
            producer_version=_BUNDLE_PRODUCER_VERSION,
            policy_sha256=generation_sha,
            selection_status=bundle.selection.status,
            quality_status=bundle.quality_status,
            metadata_json=canonical_json(metadata),
            created_at=now,
            artifact_role=NARRATIVE_BUNDLE_ROLE,
        )
    else:
        raw_policy = bundle.expected_read_policy_sha256
        assert raw_policy is not None
        target = publication_target(bundle.subject, None)
        effect_key = canonical_json_hash(
            {"target": target, "bundle_sha256": bundle_sha, "producer": _BUNDLE_PRODUCER_VERSION}
        )
        effect_id = f"eff-{effect_key[:32]}"
        work_key = canonical_json_hash(
            {
                "schema_version": "narrative-work-key/2.0",
                "document_id": bundle.source_ref.document_id,
                "source_id": bundle.source_ref.source_id,
                "source_sha256": bundle.source_ref.content_sha256,
                "artifact_role": NARRATIVE_BUNDLE_ROLE,
                "producer_name": _BUNDLE_PRODUCER_NAME,
                "producer_version": _BUNDLE_PRODUCER_VERSION,
                "policy_sha256": raw_policy,
                "publication_effect_key": effect_key,
            }
        )
        draft = NarrativeArtifactDraft(
            effect_id=effect_id,
            work_key=work_key,
            document_id=bundle.source_ref.document_id,
            source_id=bundle.source_ref.source_id,
            source_sha256=bundle.source_ref.content_sha256,
            producer_name=_BUNDLE_PRODUCER_NAME,
            producer_version=_BUNDLE_PRODUCER_VERSION,
            policy_sha256=raw_policy,
            selection_status=bundle.selection.status,
            quality_status=bundle.quality_status,
            metadata_json=canonical_json(
                {
                    "bundle_schema": bundle.schema_version,
                    "summary_status": bundle.summary.status,
                }
            ),
            created_at=now,
            artifact_role=NARRATIVE_BUNDLE_ROLE,
        )

    prepared = artifacts.prepare(draft, payload)
    with artifacts.operation_lock(
        operation="narrative-bundle-activate",
        scope_key="narrative-bundle-activate",
    ):
        return artifacts.activate(
            draft.effect_id,
            verified_after_hash=prepared.content_sha256,
            activated_at=utc_now_iso(),
        )


def summarize_item(
    item: NarrativeBatchItem,
    *,
    run_id: str,
    reader: SourceVersionReader,
    artifacts: NarrativeArtifactStore,
    ledger: SummaryLedger,
    tiers: Sequence[ModelTierSpec],
    selector_version: str | None = None,
    normalization: NarrativeNormalization | None = None,
    pdf_reading: PdfReading | None = None,
    projection_loader: ProjectionLoader | None = None,
    catalog_config_path: Path | None = None,
    project_root: Path | None = None,
    refresh: bool = False,
    isolate_pdf: bool = True,
    daily_cap_micro_usd: int = DAILY_HARD_CAP_MICRO_USD,
    run_cap_micro_usd: int | None = None,
    run_cap_tokens: int | None = None,
    deadline: float | None = None,
) -> SummaryItemOutcome:
    """Execute the full single-document summary pipeline for one raw or projected item."""
    if item.kind == "raw":
        assert item.source_ref is not None
        ref = item.source_ref
        work_key = _work_key_for_raw(ref)
        doc_id = ref.document_id
        src_id = ref.source_id
        src_sha = ref.content_sha256
    else:
        work_key = _work_key_for_projection(item)
        doc_id = item.item_key
        src_id = item.projection_id or item.item_key
        src_sha = item.projection_sha256 or ""

    def record_fail(code: str) -> SummaryItemOutcome:
        ledger.upsert_status(
            work_key=work_key,
            run_id=run_id,
            document_id=doc_id,
            source_id=src_id,
            source_sha256=src_sha,
            status="failed",
            error_code=code,
            is_transient=code in _TRANSIENT_ERRORS,
        )
        return SummaryItemOutcome(item.item_key, item.kind, "failed", None, (code,))

    if deadline is not None and time.monotonic() >= deadline:
        return SummaryItemOutcome(item.item_key, item.kind, "deferred", None, ("BATCH_DEADLINE_EXCEEDED",))

    # Step 1: Reuse already-visible bundle at $0 unless refresh=True.
    if item.kind == "raw" and not refresh:
        assert item.source_ref is not None
        try:
            existing = artifacts.latest_visible_version(
                document_id=item.source_ref.document_id,
                source_id=item.source_ref.source_id,
                source_sha256=item.source_ref.content_sha256,
            )
            status = "skipped" if existing.quality_status == "skipped_no_narrative" else "completed"
            ledger.upsert_status(
                work_key=work_key,
                run_id=run_id,
                document_id=doc_id,
                source_id=src_id,
                source_sha256=src_sha,
                status="skipped" if status == "skipped" else "succeeded",
                artifact_version_id=existing.artifact_version_id,
                artifact_sha256=existing.content_sha256,
                artifact_byte_size=existing.byte_size,
            )
            return SummaryItemOutcome(
                item.item_key, item.kind, status, _artifact_ref_dict(existing), (), reused=True
            )
        except NarrativeArtifactNotVisibleError:
            pass

    ledger.upsert_status(
        work_key=work_key,
        run_id=run_id,
        document_id=doc_id,
        source_id=src_id,
        source_sha256=src_sha,
        status="running",
    )

    # Step 2 & 3: Open source, detect language, parse & select evidence spans.
    try:
        if item.kind == "official_json":
            if projection_loader is None:
                return record_fail("PROJECTION_SOURCE_PORT_UNAVAILABLE")
            selected, _view = _select_projection_item(
                item,
                reader=reader,
                projection_loader=projection_loader,
                selector_version=selector_version,
            )
        else:
            assert item.source_ref is not None
            ref = item.source_ref
            current = reader.query_ref(ref.document_id, ref.source_id, ref.content_sha256)
            if (
                current.document_id != ref.document_id
                or current.source_id != ref.source_id
                or current.content_sha256 != ref.content_sha256
                or current.byte_size != ref.byte_size
                or current.mime_type != ref.mime_type
            ):
                return record_fail("SOURCE_REF_CHANGED")
            policy = reader.read_policy_sha256(current)
            meta = reader.describe_version(current)
            kind = cast(str | None, meta.get("document_kind")) or "unknown"
            source_class = source_class_for(current.mime_type, kind)
            html_charset = source_html_transport_charset(reader, current)
            declared_lang = cast(str | None, meta.get("language"))

            need_inline_open = (
                declared_lang in {None, "unknown"}
                or not (
                    isolate_pdf
                    and current.mime_type == "application/pdf"
                    and pdf_reading is None
                    and catalog_config_path is not None
                    and project_root is not None
                )
            )
            opened = (
                reader.open_version(
                    current,
                    purpose="narrative_derivation",
                )
                if need_inline_open
                else None
            )
            if declared_lang in {None, "unknown"}:
                assert opened is not None
                language = detect_narrative_language(
                    opened.data,
                    html_content_type(current.mime_type, html_charset),
                    normalization=normalization,
                    source_class=source_class,
                )
            else:
                assert declared_lang is not None
                language = narrative_language_family(declared_lang)

            source_meta = SourceMetadataValue.from_dict(
                {
                    "source_class": source_class,
                    **({"html_transport_charset": html_charset} if html_charset is not None else {}),
                    "title": meta.get("title"),
                    "document_kind": kind,
                    "language": language,
                    **(
                        {"declared_language": declared_lang}
                        if declared_lang not in {None, "unknown", language}
                        else {}
                    ),
                }
            )
            remaining = (
                max(5.0, deadline - time.monotonic()) if deadline is not None else 180.0
            )
            selected = parse_and_select_source(
                opened=opened,
                source_ref=ref,
                expected_read_policy_sha256=policy,
                source_metadata=source_meta,
                selector_version=resolve_narrative_selector_version(selector_version),
                normalization=normalization,
                pdf_reading=pdf_reading,
                catalog_config_path=catalog_config_path,
                project_root=project_root,
                isolate_pdf=isolate_pdf,
                timeout_seconds=remaining,
                checkpoint=lambda: (_raise_if_expired(deadline)),
            )
    except SourceReadError as exc:
        return record_fail(exc.reason)
    except NarrativeLanguageError as exc:
        return record_fail(exc.code)
    except (NarrativeMaterialError, ParseWorkerError) as exc:
        return record_fail(exc.code)
    except OfficialProjectionAdapterError as exc:
        return record_fail(str(exc))
    except (NarrativeContractError, ValueError) as exc:
        _logger.warning("selection failed document_id=%s error=%s", doc_id, exc)
        return record_fail("PARSER_INCOMPLETE")
    except TimeoutError:
        return SummaryItemOutcome(item.item_key, item.kind, "deferred", None, ("BATCH_DEADLINE_EXCEEDED",))

    # Step 4: Skip LLM call ($0) if no narrative evidence.
    if selected.selection.status == "skipped_no_narrative":
        projected = selected.subject.kind == "official_json"
        skip_raw: dict[str, Any] = {
            "schema_version": PROJECTED_SUMMARY_RESULT_SCHEMA if projected else SUMMARY_RESULT_SCHEMA,
            "language": selected.source_metadata.language,
            "translate": False,
            "status": "summary_not_needed",
            "draft": None,
            "model": None,
            "prompt_review": selected.prompt_review.to_dict(),
        }
        if projected:
            skip_raw["subject_binding"] = selected.subject.to_dict()
        else:
            skip_raw["source_ref"] = selected.source_ref.to_dict()
        skip_summary = NarrativeSummaryResult.from_dict(skip_raw)
        bundle = _build_bundle(selected, skip_summary)
        version = _publish_bundle(artifacts, bundle)
        ledger.upsert_status(
            work_key=work_key,
            run_id=run_id,
            document_id=doc_id,
            source_id=src_id,
            source_sha256=src_sha,
            status="skipped",
            artifact_version_id=version.artifact_version_id,
            artifact_sha256=version.content_sha256,
            artifact_byte_size=version.byte_size,
        )
        return SummaryItemOutcome(
            item.item_key, item.kind, "skipped", _artifact_ref_dict(version), ()
        )

    # Step 5: Inline 3-tier LLM invocation under SummaryLedger hard caps.
    try:
        summary, error_code = _invoke_model_with_fallback(
            selected=selected,
            run_id=run_id,
            document_id=doc_id,
            tiers=tiers,
            ledger=ledger,
            daily_cap_micro_usd=daily_cap_micro_usd,
            run_cap_micro_usd=run_cap_micro_usd,
            run_cap_tokens=run_cap_tokens,
            deadline=deadline,
        )
    except SummaryBudgetExceededError as exc:
        ledger.upsert_status(
            work_key=work_key,
            run_id=run_id,
            document_id=doc_id,
            source_id=src_id,
            source_sha256=src_sha,
            status="failed",
            error_code=exc.code,
            is_transient=True,
        )
        return SummaryItemOutcome(item.item_key, item.kind, "deferred", None, (exc.code,))

    if summary is None:
        if error_code == "MODELS_DISABLED_BY_USER":
            ledger.upsert_status(
                work_key=work_key,
                run_id=run_id,
                document_id=doc_id,
                source_id=src_id,
                source_sha256=src_sha,
                status="pending",
                error_code="MODELS_DISABLED_BY_USER",
                is_transient=True,
            )
            return SummaryItemOutcome(
                item.item_key, item.kind, "deferred", None, ("MODELS_DISABLED_BY_USER",)
            )
        return record_fail(error_code or "MODEL_UNAVAILABLE")

    # Step 6: Build canonical NarrativeBundle and publish atomically.
    try:
        bundle = _build_bundle(selected, summary)
        version = _publish_bundle(artifacts, bundle)
    except Exception as exc:  # noqa: BLE001
        _logger.warning("bundle publish failed document_id=%s error=%s", doc_id, exc)
        return record_fail(f"PUBLISH_{type(exc).__name__}")

    ledger.upsert_status(
        work_key=work_key,
        run_id=run_id,
        document_id=doc_id,
        source_id=src_id,
        source_sha256=src_sha,
        status="succeeded",
        artifact_version_id=version.artifact_version_id,
        artifact_sha256=version.content_sha256,
        artifact_byte_size=version.byte_size,
    )
    return SummaryItemOutcome(
        item.item_key, item.kind, "completed", _artifact_ref_dict(version), ()
    )


def _raise_if_expired(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError("BATCH_DEADLINE_EXCEEDED")


def run_summary_batch(
    request: NarrativeBatchRequest,
    *,
    project_root: Path,
    catalog_config_path: Path,
    db_path: Path,
    work_dir: Path | None = None,
    tiers: Sequence[ModelTierSpec] | None = None,
    daily_cap_micro_usd: int = DAILY_HARD_CAP_MICRO_USD,
    wall_seconds: float | None = None,
    isolate_pdf: bool = True,
    pdf_reading: PdfReading | None = None,
    model_override: NarrativeModel | None = None,
) -> dict[str, Any]:
    """Execute a finite NarrativeBatchRequest item-by-item and emit narrative-batch-result/1|2."""
    del work_dir  # Inline pipeline uses no scratch work directory.
    effective_seconds = (
        min(float(request.max_seconds), float(wall_seconds))
        if wall_seconds is not None
        else float(request.max_seconds)
    )
    deadline = time.monotonic() + effective_seconds

    ledger = SummaryLedger(db_path)
    ledger.recover_stale_reservations()

    effective_tiers = list(tiers) if tiers else [
        ModelTierSpec(
            provider=str(request.model_options.get("model_id", "configured")),
            model_options=request.model_options,
            pricing_version=request.pricing_version,
            input_micro_usd_per_million_tokens=request.input_micro_usd_per_million_tokens,
            output_micro_usd_per_million_tokens=request.output_micro_usd_per_million_tokens,
            model_override=model_override,
        )
    ]

    config = load_catalog_config(catalog_config_path, project_root=project_root)
    catalog = SourceCatalog(config)
    outcomes: list[SummaryItemOutcome] = []
    try:
        reader = SourceVersionReader(catalog)
        artifacts = catalog.open_narrative_artifact_store()
        normalization = NarrativeNormalization.deferred_from_project(project_root)
        need_projection = any(item.kind == "official_json" for item in request.work_items)
        projection_loader = bind_projection_loader(catalog) if need_projection else None

        for item in request.work_items:
            outcome = summarize_item(
                item,
                run_id=request.run_id,
                reader=reader,
                artifacts=artifacts,
                ledger=ledger,
                tiers=effective_tiers,
                selector_version=request.selector_version,
                normalization=normalization,
                pdf_reading=pdf_reading,
                projection_loader=projection_loader,
                catalog_config_path=catalog_config_path,
                project_root=project_root,
                refresh=request.refresh,
                isolate_pdf=isolate_pdf,
                daily_cap_micro_usd=daily_cap_micro_usd,
                run_cap_micro_usd=request.max_micro_usd,
                run_cap_tokens=request.max_tokens,
                deadline=deadline,
            )
            outcomes.append(outcome)
            if "daily_summary_budget_exceeded" in outcome.errors:
                # Stop processing remaining items once the $2.00/day hard ceiling is hit.
                for remaining_item in request.work_items[len(outcomes):]:
                    outcomes.append(
                        SummaryItemOutcome(
                            remaining_item.item_key,
                            remaining_item.kind,
                            "deferred",
                            None,
                            ("daily_summary_budget_exceeded",),
                        )
                    )
                break
    finally:
        catalog.close()

    snapshot = ledger.run_snapshot(request.run_id)
    if all(o.status in {"completed", "skipped"} for o in outcomes):
        batch_status = "completed"
    elif any(o.status in {"completed", "skipped"} for o in outcomes):
        batch_status = "partial"
    else:
        batch_status = "failed"

    projected = request.schema_version == PROJECTED_BATCH_REQUEST_SCHEMA
    receipt: dict[str, Any] = {
        "schema_version": "narrative-batch-result/2" if projected else "narrative-batch-result/1",
        "run_id": request.run_id,
        "status": batch_status,
        "budget": snapshot.to_receipt_budget(),
    }
    if projected:
        receipt["items"] = [o.to_item_dict() for o in outcomes]
    else:
        receipt["documents"] = [o.to_document_dict() for o in outcomes]
    return receipt
