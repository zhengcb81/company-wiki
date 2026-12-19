"""Replay and bundle handler for selected narrative evidence."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import re
from typing import Any

from company_wiki.narrative_subject import NarrativeSubject, publication_target
from company_wiki.document_model import NarrativeLanguageError
from company_wiki.source_catalog.official_json_projection import ProjectionError

from company_wiki.source_catalog.narrative_evidence import (
    NARRATIVE_SELECTOR_NAME,
    resolve_narrative_selector_version,
)
from company_wiki.source_contract import ParseStatus
from company_wiki.source_contract.source_version import SourceReadError, VerifiedContent
from company_wiki.source_catalog.transcript_text_extract import (
    TranscriptMaterialError,
)

from .execution_context import JobExecutionContext
from .models import (
    Effect,
    EffectStatus,
    HandlerError,
    HandlerMetrics,
    HandlerOutcome,
    HandlerResult,
    canonical_json_hash,
    make_effect_key,
)
from company_wiki.source_catalog.narrative_formats import parser_component
from company_wiki.source_catalog.narrative_normalization import NarrativeNormalization
from company_wiki.source_catalog.narrative_pdf_reading import PdfReading
from .narrative_contracts import (
    ContractSizeError,
    NarrativeBundle,
    NarrativeContractError,
    NarrativeSelectResult,
    NarrativeSummaryResult,
    PhysicalPathLeakError,
    PromptReviewValue,
    SourceRevisionEventPayload,
    select_material_verification_sha256,
)
from company_wiki.source_catalog.narrative_official_json import OfficialProjectionAdapterError, ProjectionLoader
from company_wiki.source_catalog.narrative_material_replay import (
    NarrativeReplayError,
    PdfEvidenceReplayer,
    replay_verified_narrative_evidence,
    replay_verified_projection,
)
from .narrative_source_guard import (
    NarrativeSourceGuardError,
    NarrativeSourceReader,
    open_verified_source,
    source_ref,
    validate_source_metadata,
)
from .narrative_summary_execution import read_summary_job_result
from .narrative_model_runtime import resolve_model_boundary
from .narrative_summary_protocols import summary_bundle_format, scoped_protocol_for_projection, scoped_protocol_for_prompt
from .narrative_model_scoped import compile_scoped_model_view
from .narrative_summary_assessment import assess_summary


BUNDLE_PRODUCER_VERSION = "1.0.0"
EFFECT_TYPE = "narrative_bundle.publish"


@dataclass
class _VerifyFailure(Exception):
    code: str
    outcome: HandlerOutcome
    detail: str


def _failure(code: str, outcome: HandlerOutcome, detail: str) -> HandlerResult:
    return HandlerResult(
        outcome=outcome,
        result={},
        artifacts=(),
        effects=(),
        metrics=HandlerMetrics(tokens=0, cost_usd=0.0, duration_ms=0),
        error=HandlerError(code=code, detail=detail),
    )


def _read_error_result(error: SourceReadError) -> HandlerResult:
    if error.reason == "catalog_unavailable":
        return _failure("IO_TRANSIENT", HandlerOutcome.RETRYABLE, error.reason)
    if error.reason in {
        "read_policy_mismatch",
        "invalid_read_policy_pin",
        "remediation_pending",
        "root_admission_denied",
        "source_not_active",
    }:
        return _failure("POLICY_DENIED", HandlerOutcome.TERMINAL_FAILURE, error.reason)
    if error.reason in {"expected_version_mismatch", "source_ref_changed"}:
        return _failure(
            "SOURCE_HASH_MISMATCH", HandlerOutcome.TERMINAL_FAILURE, error.reason
        )
    return _failure("SOURCE_UNAVAILABLE", HandlerOutcome.TERMINAL_FAILURE, error.reason)


def _dependencies(
    context: JobExecutionContext,
) -> tuple[NarrativeSelectResult, NarrativeSummaryResult, dict[str, Any] | None]:
    selected_raw = context.dependency_results.get("source.narrative_select")
    summary_raw = context.dependency_results.get("source.narrative_summarize")
    values = (selected_raw, summary_raw)
    if len(context.dependency_results) != 2 or any(value is None for value in values):
        raise _VerifyFailure(
            "DEPENDENCY_INVALID",
            HandlerOutcome.TERMINAL_FAILURE,
            "verify requires select and summarize dependencies",
        )
    assert selected_raw is not None and summary_raw is not None
    if any(
        value.outcome is not HandlerOutcome.SUCCEEDED
        or value.error is not None
        or value.effects
        for value in (selected_raw, summary_raw)
    ):
        raise _VerifyFailure(
            "DEPENDENCY_INVALID",
            HandlerOutcome.TERMINAL_FAILURE,
            "verify dependency is unsuccessful or effectful",
        )
    try:
        selected = NarrativeSelectResult.from_dict(selected_raw.result)
        summary, assessment = read_summary_job_result(summary_raw.result, selected=selected)
    except NarrativeContractError as exc:
        raise _VerifyFailure(
            "DEPENDENCY_INVALID",
            HandlerOutcome.TERMINAL_FAILURE,
            "verify dependency violates its strict contract",
        ) from exc
    return selected, summary, assessment


def _validate_dependency_identity(
    payload: SourceRevisionEventPayload,
    selected: NarrativeSelectResult,
    summary: NarrativeSummaryResult,
    normalization=None,
    *, selector_version: str,
    reading_projection_version: str | None = None,
    pdf_reading: PdfReading | None = None,
) -> None:
    if (
        selected.subject != payload.subject
        or selected.source_metadata.to_dict() != payload.source_metadata.to_dict()
        or selected.expected_read_policy_sha256 != payload.expected_read_policy_sha256
        or summary.subject != selected.subject
    ):
        raise _VerifyFailure(
            "DEPENDENCY_INVALID", HandlerOutcome.TERMINAL_FAILURE,
            "dependency identity differs from the source event",
        )
    projected = selected.subject.kind == "official_json"
    parser_current = True
    if not projected:
        parser_name, parser_version = parser_component(
            selected.source_ref.mime_type, selected.source_metadata.source_class,
            normalization=normalization, parser_version=selected.parser.version,
            pdf_reading=pdf_reading,
        )
        parser_current = selected.parser.name == parser_name and selected.parser.version == parser_version
    active_prompt = resolve_model_boundary(reading_projection_version, projected=projected).prompt_version
    if (
        not parser_current
        or selected.selector.name != NARRATIVE_SELECTOR_NAME
        or selected.selector.version != selector_version
        or (summary.model is not None and summary.model.prompt_version != active_prompt)
    ):
        raise _VerifyFailure(
            "DEPENDENCY_INVALID", HandlerOutcome.TERMINAL_FAILURE,
            "dependency component version is not the active version",
        )


class NarrativeVerifyHandler:
    """Replay all locators and emit one logical publication effect."""

    def __init__(
        self,
        *,
        reader: NarrativeSourceReader,
        pdf_replayer: PdfEvidenceReplayer | None = None,
        pdf_reading: PdfReading | None = None,
        normalization: NarrativeNormalization | None = None,
        projection_loader: ProjectionLoader | None = None,
        generation_sha256: Callable[[NarrativeSubject], str] | None = None,
        selector_version: str | None = None,
        reading_model_projection: Callable[[NarrativeSubject], str | None] | None = None,
    ) -> None:
        self._selector_version = resolve_narrative_selector_version(selector_version)
        self._reader = reader
        if pdf_replayer is not None and pdf_reading is not None:
            raise ValueError("provide one complete PDF reading implementation")
        self._explicit_pdf_replayer = pdf_replayer is not None
        self._pdf_reading = pdf_reading or PdfReading(replayer=pdf_replayer)
        self._normalization = normalization or NarrativeNormalization()
        self.__projection_loader = projection_loader
        self._generation_sha256 = generation_sha256
        self._reading_model_projection = reading_model_projection

    def __call__(self, context: JobExecutionContext) -> HandlerResult:
        try:
            return self._execute(context)
        except SourceReadError as exc:
            return _read_error_result(exc)
        except ProjectionError as exc:
            return _failure(
                "SOURCE_UNAVAILABLE" if exc.code == "projection_not_found" else "LOCATOR_REPLAY_FAILED",
                HandlerOutcome.TERMINAL_FAILURE, exc.code,
            )
        except OfficialProjectionAdapterError as exc:
            return _failure(
                "SOURCE_HASH_MISMATCH" if str(exc) == "projection_hash_mismatch" else "LOCATOR_REPLAY_FAILED",
                HandlerOutcome.TERMINAL_FAILURE, str(exc),
            )
        except NarrativeLanguageError as exc:
            return _failure(exc.code, HandlerOutcome.TERMINAL_FAILURE, str(exc))
        except NarrativeSourceGuardError as exc:
            return _failure(exc.code, HandlerOutcome.TERMINAL_FAILURE, exc.detail)
        except _VerifyFailure as exc:
            return _failure(exc.code, exc.outcome, exc.detail)
        except TranscriptMaterialError:
            return _failure(
                "LOCATOR_REPLAY_FAILED",
                HandlerOutcome.TERMINAL_FAILURE,
                "transcript material cannot be replayed",
            )

    def _execute(self, context: JobExecutionContext) -> HandlerResult:
        context.checkpoint()
        payload = self._payload(context)
        selected, summary, assessment = _dependencies(context)
        reading_projection_version=(self._reading_model_projection(selected.subject)
                                    if self._reading_model_projection is not None else None)
        _validate_dependency_identity(payload, selected, summary, self._normalization,
            selector_version=self._selector_version,
            pdf_reading=self._pdf_reading,
            reading_projection_version=reading_projection_version)
        if payload.subject.kind == "official_json":
            return self._execute_projection(context, payload, selected, summary,
                reading_projection_version=reading_projection_version, summary_assessment=assessment)
        review = self._current_review(selected, summary)
        context.checkpoint()
        if selected.material_verification_sha256 is not None and not self._explicit_pdf_replayer:
            self._verify_selected_artifact(payload, selected)
        else:
            opened = open_verified_source(self._reader, payload)
            context.checkpoint()
            self._replay(opened, selected)
        bundle = self._bundle(selected, summary, review,
            reading_projection_version=reading_projection_version, summary_assessment=assessment)
        context.checkpoint()
        effect = self._effect(context, bundle)
        return HandlerResult(
            outcome=HandlerOutcome.SUCCEEDED,
            result=bundle.to_dict(),
            artifacts=(),
            effects=(effect,),
            metrics=HandlerMetrics(tokens=0, cost_usd=0.0, duration_ms=0),
            error=None,
        )

    def _execute_projection(
        self, context: JobExecutionContext, payload: SourceRevisionEventPayload,
        selected: NarrativeSelectResult, summary: NarrativeSummaryResult,
        *, reading_projection_version: str | None = None,
        summary_assessment: dict[str, Any] | None = None,
    ) -> HandlerResult:
        if self.__projection_loader is None:
            raise _VerifyFailure(
                "SOURCE_UNAVAILABLE", HandlerOutcome.TERMINAL_FAILURE,
                "official projection source port is not configured",
            )
        view = self.__projection_loader(payload.subject)
        if view.subject != selected.subject:
            raise _VerifyFailure(
                "DEPENDENCY_INVALID", HandlerOutcome.TERMINAL_FAILURE,
                "dependency subject differs from the verified projection",
            )
        if any((span.parser_name, span.parser_version) != (selected.parser.name, selected.parser.version)
               for span in view.evidence_spans):
            raise _VerifyFailure(
                "DEPENDENCY_INVALID", HandlerOutcome.TERMINAL_FAILURE,
                "dependency parser differs from the real official source producer",
            )
        review = self._current_review(selected, summary)
        context.checkpoint()
        try:
            replay_verified_projection(view, selected)
        except NarrativeReplayError as exc:
            raise _VerifyFailure(
                "LOCATOR_REPLAY_FAILED", HandlerOutcome.TERMINAL_FAILURE,
                "selected official fields differ from the verified source view",
            ) from exc
        bundle = self._bundle(selected, summary, review,
            reading_projection_version=reading_projection_version, summary_assessment=summary_assessment)
        generation = self._projection_generation(selected.subject)
        context.checkpoint()
        effect = self._effect(context, bundle, generation_sha256=generation)
        return HandlerResult(
            outcome=HandlerOutcome.SUCCEEDED, result=bundle.to_dict(), artifacts=(), effects=(effect,),
            metrics=HandlerMetrics(tokens=0, cost_usd=0.0, duration_ms=0), error=None,
        )

    def _projection_generation(self, subject: NarrativeSubject) -> str:
        try:
            if self._generation_sha256 is None:
                raise ValueError("missing generation resolver")
            generation = self._generation_sha256(subject)
            if not isinstance(generation, str) or re.fullmatch(r"[0-9a-f]{64}", generation) is None:
                raise ValueError("invalid generation SHA")
            return generation
        except (KeyError, TypeError, ValueError) as exc:
            raise _VerifyFailure(
                "DEPENDENCY_INVALID", HandlerOutcome.TERMINAL_FAILURE,
                "official projection has no exact frozen generation SHA",
            ) from exc

    @staticmethod
    def _payload(context: JobExecutionContext) -> SourceRevisionEventPayload:
        if (
            context.job.job_type != "source.narrative_verify"
            or context.source_revision is None
        ):
            raise _VerifyFailure(
                "INPUT_SCHEMA_INVALID",
                HandlerOutcome.TERMINAL_FAILURE,
                "verify context identity is invalid",
            )
        return context.source_revision

    @staticmethod
    def _current_review(
        selected: NarrativeSelectResult,
        summary: NarrativeSummaryResult,
    ) -> PromptReviewValue:
        # Prompt review is descriptive metadata; source identity and locator replay
        # provide the automatic acceptance checks for a bundle.
        selected.prompt_review.validate_source(selected.source_ref)
        if summary.prompt_review != selected.prompt_review:
            raise _VerifyFailure(
                "DEPENDENCY_INVALID",
                HandlerOutcome.TERMINAL_FAILURE,
                "summary review metadata differs from selection",
            )
        return selected.prompt_review

    def _verify_selected_artifact(
        self, payload: SourceRevisionEventPayload, selected: NarrativeSelectResult
    ) -> None:
        """Consume the immutable verified select payload without re-hashing or re-parsing raw bytes."""
        expected_digest = select_material_verification_sha256(selected)
        if selected.material_verification_sha256 != expected_digest:
            raise _VerifyFailure(
                "LOCATOR_REPLAY_FAILED",
                HandlerOutcome.TERMINAL_FAILURE,
                "selected evidence verification digest differs from select artifact",
            )
        if any(
            span.source_id != payload.source_ref.source_id
            or span.parse_status != ParseStatus.PARSED
            or {"low_ocr_confidence", "locator_unstable"}.intersection(span.quality_flags)
            for span in selected.evidence_spans
        ):
            raise _VerifyFailure(
                "LOCATOR_REPLAY_FAILED",
                HandlerOutcome.TERMINAL_FAILURE,
                "selected evidence spans failed structural verification",
            )
        ref = source_ref(payload)
        check_admission = getattr(self._reader, "check_version_admission", None)
        if callable(check_admission):
            check_admission(ref, purpose="narrative_derivation")
        metadata = self._reader.describe_version(ref)
        validate_source_metadata(payload, metadata)

    def _replay(self, content: VerifiedContent, selected: NarrativeSelectResult) -> None:
        try:
            replay_verified_narrative_evidence(
                content, selected, pdf_reading=self._pdf_reading, normalization=self._normalization,
            )
        except NarrativeReplayError as exc:
            raise _VerifyFailure(
                "LOCATOR_REPLAY_FAILED",
                HandlerOutcome.TERMINAL_FAILURE,
                "selected evidence replay could not complete",
            ) from exc

    @staticmethod
    def _bundle(
        selected: NarrativeSelectResult,
        summary: NarrativeSummaryResult,
        review: PromptReviewValue,
        *, reading_projection_version: str | None = None,
        summary_assessment: dict[str, Any] | None = None,
    ) -> NarrativeBundle:
        summary_raw = summary.to_dict()
        declared = scoped_protocol_for_projection(reading_projection_version)
        declared_prompt=(declared.prompt if declared is not None and declared.assess_fidelity
                         else summary.model.prompt_version if summary.model else None)
        recipe=summary_bundle_format(declared_prompt)
        quality = (
            "skipped_no_narrative"
            if summary.status == "summary_not_needed"
            else (
                "needs_review"
                if summary.draft is not None and summary.draft.status == "needs_review"
                else "verified"
            )
        )
        raw = {
            "schema_version": recipe.raw_schema,
            "source_ref": selected.source_ref.to_dict(),
            "expected_read_policy_sha256": selected.expected_read_policy_sha256,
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
            "prompt_review": review.to_dict(),
            "transcript_lineage": (
                selected.transcript_lineage.to_dict()
                if selected.transcript_lineage is not None
                else None
            ),
            "transcript_byte_bindings": [
                item.to_dict() for item in selected.transcript_byte_bindings
            ],
            "versions": {
                "parser": selected.parser.version,
                "selector": selected.selector.version,
                "material": (
                    str(selected.transcript_lineage.values["extractor_version"])
                    if selected.transcript_lineage is not None
                    else None
                ),
                "model": summary.model.model_id if summary.model is not None else None,
                "prompt": (
                    declared_prompt
                ),
                "bundle_producer": recipe.producer,
            },
            "replay": {
                "required": True,
                "locator_count": len(selected.evidence_spans),
            },
        }
        if selected.reading_context is not None:
            raw["reading_context"] = selected.to_dict()["reading_context"]
        if selected.subject.kind == "official_json":
            raw["schema_version"] = recipe.projected_schema
            raw["subject_binding"] = selected.subject.to_dict()
            for key in ("source_ref", "expected_read_policy_sha256", "transcript_lineage", "transcript_byte_bindings"):
                raw.pop(key)
        if recipe.assessed and summary_assessment is not None:
            raw['summary_assessment'] = summary_assessment
        elif recipe.assessed and summary.draft is not None:
            assert declared_prompt is not None
            protocol = scoped_protocol_for_prompt(declared_prompt)
            view=compile_scoped_model_view(selected,max_claims=protocol.plan_max_claims)
            raw['summary_assessment']=assess_summary(selected,summary_raw['draft']['claims'],
                requested_task_keys=[task.key for task in view.model_tasks],
                plan_max_claims=protocol.plan_max_claims,
                    assessor_version=protocol.assessor_version)
        elif recipe.assessed:
            raw['summary_assessment']=None
        try:
            bundle = NarrativeBundle.from_dict(raw)
            bundle.validate_against(selected, summary)
            return bundle
        except ContractSizeError as exc:
            raise _VerifyFailure(
                "RESULT_TOO_LARGE",
                HandlerOutcome.TERMINAL_FAILURE,
                "narrative bundle exceeds its byte budget",
            ) from exc
        except PhysicalPathLeakError as exc:
            raise _VerifyFailure(
                "SUMMARY_INVALID",
                HandlerOutcome.TERMINAL_FAILURE,
                "narrative bundle contains a physical path",
            ) from exc
        except NarrativeContractError as exc:
            raise _VerifyFailure(
                "SUMMARY_INVALID",
                HandlerOutcome.TERMINAL_FAILURE,
                "narrative bundle violates its strict contract",
            ) from exc

    @staticmethod
    def _effect(context: JobExecutionContext, bundle: NarrativeBundle, *, generation_sha256: str | None = None) -> Effect:
        bundle_hash = canonical_json_hash(bundle.to_dict())
        target = publication_target(bundle.subject, generation_sha256)
        effect_key = make_effect_key(
            EFFECT_TYPE,
            target,
            canonical_json_hash({"verification_job_id": context.job.job_id,
                                 "bundle_sha256": bundle_hash}),
            bundle.versions.bundle_producer,
        )
        return Effect(
            effect_id=f"eff-{effect_key[:32]}",
            effect_key=effect_key,
            job_id=context.job.job_id,
            effect_type=EFFECT_TYPE,
            target=target,
            before_hash=None,
            intended_after_hash=bundle_hash,
            actual_after_hash=None,
            status=EffectStatus.PENDING,
            created_at=context.event.observed_at,
            verified_at=None,
        )


__all__ = ["BUNDLE_PRODUCER_VERSION", "NarrativeVerifyHandler"]
