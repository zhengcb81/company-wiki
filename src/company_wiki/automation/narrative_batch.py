"""One finite, scoped application over the existing AUTO task system."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from functools import cache
import json
from pathlib import Path
import re
import sqlite3
import time
from typing import Any

from company_wiki import runtime_feedback
from company_wiki.file_mutex import FileMutexLockedError, os_file_mutex
from company_wiki.file_usage import database_file_sizes
from company_wiki.narrative_subject import NarrativeSubjectRef
from company_wiki.resource_budget import document_work_budget_factory

from company_wiki.source_catalog import SourceCatalog
from company_wiki.source_catalog.config import load_catalog_config
from company_wiki.source_catalog.narrative_artifact_store import (
    NarrativeArtifactNotVisibleError, NarrativeArtifactReader,
)
from company_wiki.document_model import narrative_language_family
from company_wiki.source_catalog.narrative_language import detect_narrative_language
from company_wiki.source_catalog.narrative_normalization import NarrativeNormalization, PPTX_MIME
from company_wiki.source_contract import SourceRef
from company_wiki.source_catalog.source_reader import SourceVersionReader
from company_wiki.source_catalog.source_read_policy import (
    EXACT_READ_POLICY_FINGERPRINT_SCHEMA_VERSION, READ_POLICY_FINGERPRINT_SCHEMA_VERSION,
)

from .migrations import AutomationMigrationError
from .models import EffectStatus, Event, HandlerResult, Job, JobStatus, RuntimeGate, RuntimeState, canonical_json, canonical_json_hash
from .narrative_batch_request import NarrativeBatchRequest
from .narrative_contracts import SourceRevisionEventPayload
from .narrative_model import FailedFinalDiagnostic, NARRATIVE_PROMPT_VERSION
from .narrative_generation import generation_manifest, projection_generation_manifest, generation_sha256, find_reuse_pin, read_reuse_pin, READING_PROJECTION_UNSET, with_frozen_model_identity
from .narrative_generation_binding import (
    FrozenGenerationBindingError,
    freeze_generation_manifests as _freeze_generations,
    paid_reuse_scope_sha256,
    thaw_generation_manifests,
)
from company_wiki.source_catalog.narrative_official_json import ProjectionLoader, bind_projection_loader
from .narrative_verify import BUNDLE_PRODUCER_VERSION
from company_wiki.source_catalog.narrative_formats import source_class_for
from .narrative_paid_reuse import (
    GenerationOwner,
    find_legacy_publication,
    find_local_auto_publication,
    find_paid_reading_reuse,
    legacy_generation_owners,
    matching_legacy_owner,
    selected_metered_request_sha256,
)
from .narrative_projection import NarrativeEffectDispatcher
from .narrative_run_reader import NarrativeRunReader
from .narrative_summary_protocols import (
    EXTRACTIVE_MODEL_PROJECTION_VERSION, EXTRACTIVE_PROMPT_VERSION, scoped_protocol_for_projection,
)
from .narrative_run_store import (
    NarrativeRunError, NarrativeRunStore, RunConflictError, StorageBudgetExceeded,
)
from .narrative_storage_budget import BatchStorageBudget, LegacyStorageFootprint, StorageSnapshot
from .narrative_source_guard import (
    NarrativeSourceGuardError,
    source_ref,
    validate_opened_source,
)
from .narrative_verify import EFFECT_TYPE
from .policy import PolicyConfig
from .registry import create_default_registry
from .scheduler import AutomationScheduler
from .store import AutomationStore, RuntimeGateClosedError
from .supervisor import AutomationSupervisor, SupervisorConfig
from .terminal_receipt_contracts import FinalArtifactPin
from .narrative_run_store import FinalOutputOwnerUnresolved
from .terminal_receipts import compact_terminal_narrative_jobs


@dataclass(frozen=True)
class BatchEvents:
    input_hash: str
    events: tuple[Event, ...]
    source_facts: tuple[dict[str, Any], ...] = ()
    generation_manifests: dict = field(default_factory=dict)
    reused_artifact_pins: dict = field(default_factory=dict)
    normalization_config: dict | None = None
    # Operation-local proof only. Never serialize this into a resumable binding:
    # another invocation must read the current original again.
    verified_reuse_keys: frozenset[str] = frozenset()


_NARRATIVE_JOB_TYPES = ("source.narrative_select", "source.narrative_summarize", "source.narrative_verify")
_TERMINAL = {JobStatus.SUCCEEDED, JobStatus.DEAD_LETTER, JobStatus.BLOCKED_HUMAN, JobStatus.CANCELLED}
_MODEL_OUTPUT_BUDGET_BASIS = "per-item-final-limit/1"
_SOURCE_FACT_FIELDS = ("canonical_entity_id", "market", "security_id", "fiscal_year", "fiscal_period",
                       "period_end", "published_date", "form_type")


class BatchResumeError(ValueError):
    """A stable machine refusal; no provider body, physical path or secret detail."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class BatchPreparationDeadlineExceeded(TimeoutError):
    """The existing request time budget was spent before workers started."""


def _check_preparation_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() >= deadline:
        raise BatchPreparationDeadlineExceeded("BATCH_PREPARATION_DEADLINE_EXCEEDED")


def _current_sources(
    request, reader, *, deadline=None, normalization=None, projection_loader: ProjectionLoader | None = None
):
    """Read current identity/period and exact version admission without writing."""
    _check_preparation_deadline(deadline)
    payloads = []
    source_facts = []
    for item in request.work_items:
        _check_preparation_deadline(deadline)
        if item.kind == "official_json":
            if projection_loader is None:
                raise ValueError("PROJECTION_SOURCE_PORT_UNAVAILABLE")
            assert item.projection_id is not None and item.projection_sha256 is not None
            reference = NarrativeSubjectRef.for_official_json_projection(
                item_key=item.projection_id, subject_sha256=item.projection_sha256,
            )
            view = projection_loader(reference)
            _check_preparation_deadline(deadline)
            descriptions = [
                reader.describe_version(SourceRef(**ref))
                for ref in view.subject.parent_source_refs
            ]
            kinds = {
                m.get("document_kind") for m in descriptions if m.get("document_kind")
            }
            titles = {m.get("title") for m in descriptions if m.get("title")}
            metadata = {
                "source_class": "official_json",
                "title": next(iter(titles))
                if len(titles) == 1
                else "Official JSON records",
                "document_kind": next(iter(kinds))
                if len(kinds) == 1
                else "official_json_disclosure",
                "language": view.language or "unknown",
            }
            payloads.append(
                SourceRevisionEventPayload.from_dict(
                    {
                        "schema_version": "source-revision-event/3.0",
                        "subject_binding": view.subject.to_dict(),
                        "source_metadata": metadata,
                    }
                )
            )
            source_facts.append(
                {
                    "item_key": view.subject.item_key,
                    "subject_binding": view.subject.to_dict(),
                    "document_kind": metadata["document_kind"],
                }
            )
            continue
        ref = item.source_ref
        assert ref is not None
        current = reader.query_ref(ref.document_id, ref.source_id, ref.content_sha256)
        if asdict(current) != ref.to_dict():
            raise ValueError("SOURCE_REF_CHANGED")
        policy = reader.read_policy_sha256(current)
        metadata = reader.describe_version(current)
        _check_preparation_deadline(deadline)
        kind = metadata["document_kind"] or "unknown"
        language = metadata.get("language")
        declared_language = language
        if language in {None, "unknown"}:
            opened = reader.open_version(
                current,
                purpose="narrative_derivation",
                expected_read_policy_sha256=policy,
            )
            _check_preparation_deadline(deadline)
            try:
                validate_opened_source(
                    current,
                    opened,
                    expected_read_policy_sha256=policy,
                )
            except NarrativeSourceGuardError as exc:
                if exc.code == "SOURCE_HASH_MISMATCH":
                    raise ValueError("SOURCE_LANGUAGE_SOURCE_MISMATCH") from exc
                raise
            language = detect_narrative_language(
                opened.data, current.mime_type, normalization=normalization
            )
            _check_preparation_deadline(deadline)
        else:
            language = narrative_language_family(language)
        payloads.append(
            SourceRevisionEventPayload.from_dict(
                {
                    "schema_version": "source-revision-event/2.0",
                    "source_ref": ref.to_dict(),
                    "expected_read_policy_sha256": policy,
                    "source_metadata": {
                        "source_class": source_class_for(current.mime_type, kind),
                        "title": metadata["title"],
                        "document_kind": kind,
                        "language": language,
                        **(
                            {"declared_language": declared_language}
                            if declared_language not in {None, "unknown", language}
                            else {}
                        ),
                    },
                }
            )
        )
        source_facts.append(
            {
                "document_id": ref.document_id,
                "document_kind": kind,
                **{field: metadata.get(field) for field in _SOURCE_FACT_FIELDS},
            }
        )
    _check_preparation_deadline(deadline)
    return payloads, tuple(source_facts)


def build_batch_events(
    request: NarrativeBatchRequest,
    reader: SourceVersionReader,
    *,
    now: str,
    deadline: float | None = None,
    projection_loader: ProjectionLoader | None = None,
    normalization=None,
) -> BatchEvents:
    """Bind current source facts and execution settings before materializing jobs."""
    payloads, facts = _current_sources(
        request, reader, deadline=deadline, projection_loader=projection_loader,
        normalization=normalization
    )
    return _events_from_sources(request, payloads, facts, now=now)


def _events_from_sources(request, payloads, facts, *, now):
    """Pure event construction over the source facts already checked once."""
    input_hash = canonical_json_hash(
        {
            "request_sha256": request.input_hash,
            "source_payloads": [payload.to_dict() for payload in payloads],
        }
    )
    return BatchEvents(
        input_hash,
        tuple(
            Event(
                "narrative-batch-"
                + canonical_json_hash({"run": input_hash, "source": payload.item_key}),
                "source.revision_registered",
                "narrative_subject"
                if payload.subject.kind == "official_json"
                else "source_revision",
                payload.item_key,
                payload.input_hash,
                canonical_json(payload.to_dict()),
                "narrative-batch/1:" + input_hash,
                now,
                now,
            )
            for payload in payloads
        ),
        facts,
    )


def _execution_versions(request):
    registry = create_default_registry()
    return {**request.execution_versions,
            "handlers": {kind: registry.get(kind).handler_version for kind in _NARRATIVE_JOB_TYPES}}


def _effective_execution_versions(request, frozen_versions=None, *, require_available=False):
    """Resolve the run's execution once; a changed default is not new intent.

    Frozen history supplies metadata and generation locks even when it only
    needs a public read. Unfinished execution additionally requires its real
    implementations. Only an omitted selector can retain a supported old
    policy; all other components must still match the installed runtime.
    """
    current = _execution_versions(request)
    if frozen_versions is None:
        return current
    if require_available:
        if request.selector_version is None:
            from company_wiki.source_catalog.narrative_evidence import (
                NarrativeSelectorVersionError,
                resolve_narrative_selector_version,
            )

            try:
                current["selector"] = resolve_narrative_selector_version(
                    frozen_versions.get("selector")
                )
            except NarrativeSelectorVersionError as exc:
                raise BatchResumeError(
                    "BATCH_EXECUTION_VERSION_UNAVAILABLE_NEW_RUN_REQUIRED"
                ) from exc
        if frozen_versions != current:
            raise BatchResumeError("BATCH_EXECUTION_VERSION_UNAVAILABLE_NEW_RUN_REQUIRED")
    return frozen_versions


def _job_prompt_versions(jobs, manifests):
    """Freeze each model job's actual prompt without moving source logic to the ledger."""
    return {
        job.job_id: manifests[job.subject_id]["execution_versions"]["prompt"]
        for job in jobs if job.job_type == "source.narrative_summarize"
    }


def _uses_distinct_job_prompts(manifests, default_prompt, *, jobs):
    """Actual model versions belong to each job, not its request container."""
    if not manifests:
        return False  # Historical unbound runs retain their immutable default.
    return any(prompt != default_prompt
               for prompt in _job_prompt_versions(jobs, manifests).values())


def _frozen_binding(request, binding, *, jobs=()):
    policies = {
        payload.item_key: payload.expected_read_policy_sha256
        for event in binding.events
        for payload in [
            SourceRevisionEventPayload.from_dict(json.loads(event.payload_json))
        ]
        if payload.subject.kind == "raw"
    }
    reusable = bool(binding.generation_manifests)
    if reusable and set(binding.generation_manifests) != {
        item.item_key for item in request.work_items
    }:
        raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
    if binding.reused_artifact_pins and not reusable:
        raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
    frozen = {
        "schema_version": "narrative-run-binding/4"
        if request.schema_version == "narrative-batch-request/2"
        else ("narrative-run-binding/3" if reusable else "narrative-run-binding/2"),
        "request_sha256": request.request_sha256,
        "model_output_budget_basis": _MODEL_OUTPUT_BUDGET_BASIS,
        "execution_versions": _execution_versions(request),
        "read_policy_schema_version": EXACT_READ_POLICY_FINGERPRINT_SCHEMA_VERSION,
        "read_policy_sha256": canonical_json_hash(policies),
        "source_read_policies": policies,
        "source_facts": list(binding.source_facts),
    }
    if reusable:
        _validate_normalization_binding(
            binding.generation_manifests, binding.normalization_config
        )
        frozen.update(
            **_freeze_generations(binding.generation_manifests),
            reused_artifact_pins=binding.reused_artifact_pins,
            normalization_config=binding.normalization_config,
        )
    if (request.schema_version == "narrative-batch-request/2"
            or _uses_distinct_job_prompts(binding.generation_manifests,
                frozen["execution_versions"]["prompt"], jobs=jobs)):
        frozen["job_prompt_versions"] = _job_prompt_versions(
            jobs, binding.generation_manifests
        )
    return canonical_json(frozen)


def _model_output_budget(request, frozen=None) -> int:
    """Bound model result sizes independently of physical storage writes."""
    limit = len(request.work_items) * request.max_final_bytes
    if frozen is None or frozen.get("model_output_budget_basis") == _MODEL_OUTPUT_BUDGET_BASIS:
        return limit
    if "model_output_budget_basis" not in frozen:
        # Existing runs keep the limits they froze before physical accounting
        # and model result budgets were separated at admission.
        return min(limit, request.max_persistent_bytes)
    raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")


def _thaw_generations(frozen):
    try:
        return thaw_generation_manifests(frozen)
    except FrozenGenerationBindingError as exc:
        raise BatchResumeError(str(exc)) from exc


def _validate_normalization_binding(manifests, snapshot):
    """Require the recorded recipe before executing work with current software.

    This is an execution admission check, not a historical identity decoder.
    Completed reads prove the recorded generation against its publication and
    let the public reading owner verify current source bytes and locators.
    """
    from company_wiki.source_catalog.narrative_formats import NORMALIZED_MIME_TYPES

    try:
        for manifest in manifests.values():
            if manifest.get("schema_version") == "narrative-generation/2":
                continue
            mime = manifest["source_ref"]["mime_type"]
            if (mime == "application/pdf"
                    and manifest["source_metadata"]["source_class"] == "filing"):
                from company_wiki.source_catalog.narrative_pdf_reading import PdfReading
                recipe = manifest.get("parser_components")
                if recipe is not None:
                    PdfReading().validate_frozen_recipe(recipe)
                continue
            if (
                mime not in NORMALIZED_MIME_TYPES
                or manifest["source_metadata"]["source_class"] != "filing"
            ):
                continue
            component = manifest["parser_component"]
            components = manifest.get("parser_components")
            ocr = mime == PPTX_MIME and component["version"] == "2.0.0"
            if components is None and not ocr:
                continue  # Legal historical pure manifests carry only the parser tuple.
            port = NarrativeNormalization.from_snapshot(snapshot if ocr else None)
            actual = port.identity(mime, parser_version=component["version"])
            if components != actual or component != {
                "name": actual["parser_name"],
                "version": actual["parser_version"],
            }:
                raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
    except (KeyError, TypeError, ValueError) as exc:
        raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID") from exc


def _validate_published_generation(manifest, version):
    """Bind a recipe-bearing history to the exact recorded publication.

    Neither today's SDK nor a self-consistent rehash of a changed run binding
    proves what produced an old artifact. Its existing publication carries the
    complete immutable generation, including every recipe field. Pre-recipe
    legacy publications retain their existing public-reader checks.
    """
    if manifest is None:
        return
    try:
        if (manifest.get("execution_versions", {}).get("selector") == "0.9.0"
                and "selection_generation" not in manifest):
            from .narrative_generation import reading_candidate_manifest
            manifest = reading_candidate_manifest(version, manifest)
        metadata = json.loads(version.metadata_json)
        if (isinstance(metadata, dict) and "generation_manifest" not in metadata
                and "parser_components" not in manifest):
            return  # A genuinely pre-generation legacy publication.
        if (not isinstance(metadata, dict)
                or metadata.get("generation_manifest") != manifest
                or metadata.get("generation_sha256") != generation_sha256(manifest)):
            raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
    except (TypeError, ValueError) as exc:
        raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID") from exc


def _completed_history_generation_matches(expected, manifest, *, completed_history):
    """Compare historical omissions without changing the signed generation.

    Historical producers omitted an explicit HTTP reasoning effort. Only a
    fully settled read may keep that unknown value absent; new generations and
    every other field retain exact equality. Old settled PDFs also predate the
    reading recipe: its absence is unknown history, never current capability.
    Callers must additionally prove settled work and visible publications.
    """
    if (completed_history
            and expected.get("schema_version") == manifest.get("schema_version") == "narrative-generation/1"
            and manifest.get("source_ref", {}).get("mime_type") == "application/pdf"
            and manifest.get("source_metadata", {}).get("source_class") == "filing"
            and "parser_components" not in manifest
            and isinstance(expected.get("parser_components"), dict)):
        expected = {key: value for key, value in expected.items() if key != "parser_components"}
    if expected == manifest:
        return True
    if (
        not completed_history
        or expected.get("schema_version") != "narrative-generation/1"
        or manifest.get("schema_version") != "narrative-generation/1"
        or not isinstance(expected.get("model"), dict)
        or not isinstance(manifest.get("model"), dict)
        or "reasoning_effort" in manifest["model"]
        or expected["model"].get("reasoning_effort") is None
    ):
        return False
    model = dict(expected["model"])
    model.pop("reasoning_effort")
    return {**expected, "model": model} == manifest


def _completed_read_history(open_artifacts: Callable[[], NarrativeArtifactReader], store, jobs):
    """Require terminal AUTO work, delivered effects and visible publications.

    A delivered outbox alone can precede catalog activation. Both observations
    are necessary to keep the completed-history branch away from workers.
    """
    if any(job.status not in _TERMINAL for job in jobs):
        return False
    if not jobs:
        return True  # Frozen reuse pins are replayed by the existing final read.
    effects = store.effect_deliveries_for_jobs(tuple(job.job_id for job in jobs))
    if any(
        effect.outbox_status != "delivered"
        or effect.effect_status not in {"verified", "applied"}
        for effect in effects
    ):
        return False
    published_jobs = {
        effect.job_id for effect in effects if effect.effect_type == EFFECT_TYPE
    }
    if any(
        job.job_type == "source.narrative_verify"
        and job.status is JobStatus.SUCCEEDED
        and job.job_id not in published_jobs
        for job in jobs
    ):
        return False
    artifacts = open_artifacts()
    try:
        for effect in effects:
            if effect.effect_type == EFFECT_TYPE:
                artifacts.visible_version_for_effect(effect.effect_id)
    except NarrativeArtifactNotVisibleError:
        return False
    finally:
        artifacts.close()
    return True


def _resume_binding(
    request, reader, store, runs, run, *, deadline,
    open_artifacts: Callable[[], NarrativeArtifactReader], prepared_sources=None,
):
    """Verify the frozen membership against current source facts, never re-sign it."""
    if request.schema_version == "narrative-batch-request/2":
        return _resume_item_binding(
            request,
            reader,
            store,
            runs,
            run,
            deadline=deadline,
            open_artifacts=open_artifacts,
            prepared_sources=prepared_sources,
        )
    if run.binding_json is None:
        raise BatchResumeError("BATCH_LEGACY_BINDING_UNVERIFIABLE")
    try:
        frozen = json.loads(run.binding_json)
        if not isinstance(frozen, dict):
            raise BatchResumeError("BATCH_LEGACY_BINDING_UNVERIFIABLE")
        schema_pair = (
            frozen.get("schema_version"),
            frozen.get("read_policy_schema_version"),
        )
        reusable = schema_pair == (
            "narrative-run-binding/3",
            EXACT_READ_POLICY_FINGERPRINT_SCHEMA_VERSION,
        )
        scoped = reusable or schema_pair == (
            "narrative-run-binding/2",
            EXACT_READ_POLICY_FINGERPRINT_SCHEMA_VERSION,
        )
        if not scoped and schema_pair != (
            "narrative-run-binding/1",
            READ_POLICY_FINGERPRINT_SCHEMA_VERSION,
        ):
            raise BatchResumeError("BATCH_LEGACY_BINDING_UNVERIFIABLE")
        if frozen["request_sha256"] != request.request_sha256:
            raise BatchResumeError("BATCH_REQUEST_CHANGED")
        versions = frozen["execution_versions"]
        if (
            not isinstance(versions, dict)
            or set(versions) != set(_execution_versions(request))
            or not isinstance(versions.get("handlers"), dict)
            or set(versions["handlers"]) != set(_NARRATIVE_JOB_TYPES)
            or any(
                not isinstance(v, str) or not v
                for k, v in versions.items()
                if k != "handlers"
            )
            or any(
                not isinstance(v, str) or not v for v in versions["handlers"].values()
            )
        ):
            raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
        if (
            run.prompt_version != versions["prompt"]
            or run.model_id != request.model_options["model_id"]
            or (
                run.pricing_version,
                run.input_micro_usd_per_million_tokens,
                run.output_micro_usd_per_million_tokens,
                run.max_tokens,
                run.max_micro_usd,
                run.max_output_bytes,
            )
            != (
                request.pricing_version,
                request.input_micro_usd_per_million_tokens,
                request.output_micro_usd_per_million_tokens,
                request.max_tokens,
                request.max_micro_usd,
                _model_output_budget(request, frozen),
            )
        ):
            raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
        documents = {item.item_key for item in request.work_items}
        if scoped:
            policies = frozen["source_read_policies"]
            if (
                not isinstance(policies, dict)
                or set(policies) != documents
                or any(
                    not isinstance(pin, str) or not re.fullmatch(r"[0-9a-f]{64}", pin)
                    for pin in policies.values()
                )
                or frozen["read_policy_sha256"] != canonical_json_hash(policies)
            ):
                raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
        else:
            # An old digest contains no recoverable per-root rules. Retain its
            # original interpretation and never re-sign events/usage/baseline.
            policies = {
                document: frozen["read_policy_sha256"] for document in documents
            }
        pins = frozen["reused_artifact_pins"] if reusable else {}
        manifests = _thaw_generations(frozen) if reusable else {}
        payload_wires = {
            document: {
                "schema_version": "source-revision-event/2.0",
                "source_ref": manifest["source_ref"],
                "source_metadata": manifest["source_metadata"],
                "expected_read_policy_sha256": policies[document],
            }
            for document, manifest in manifests.items()
        }
        if reusable and (
            not isinstance(pins, dict)
            or not set(pins) <= documents
            or not isinstance(manifests, dict)
            or set(manifests) != documents
            or not isinstance(payload_wires, dict)
            or set(payload_wires) != documents
        ):
            raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
        jobs = store.list_jobs(job_ids=run.job_ids)
        members = runs.job_bindings(run.run_id)
        if (
            len(jobs)
            != (len(request.work_items) - len(pins)) * len(_NARRATIVE_JOB_TYPES)
            or set(members) != set(run.job_ids)
            or canonical_json_hash(list(sorted(run.job_ids))) != run.scope_sha256
        ):
            raise BatchResumeError("BATCH_FROZEN_MEMBERSHIP_INVALID")
        if ("job_prompt_versions" in frozen
                or _uses_distinct_job_prompts(manifests, versions["prompt"], jobs=jobs)):
            if frozen.get("job_prompt_versions") != _job_prompt_versions(jobs, manifests):
                raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
        event_ids = {job.created_from_event_id for job in jobs}
        events = tuple(store.get_event(event_id) for event_id in sorted(event_ids))
        if len(events) != len(request.work_items) - len(pins) or any(
            event is None for event in events
        ):
            raise BatchResumeError("BATCH_FROZEN_MEMBERSHIP_INVALID")
        by_document = {}
        if reusable:
            for document in pins:
                payload = SourceRevisionEventPayload.from_dict(payload_wires[document])
                event = Event(
                    "narrative-batch-"
                    + canonical_json_hash({"run": run.input_hash, "source": document}),
                    "source.revision_registered",
                    "source_revision",
                    document,
                    payload.input_hash,
                    canonical_json(payload.to_dict()),
                    "narrative-batch/1:" + run.input_hash,
                    run.created_at,
                    run.created_at,
                )
                events += (event,)
        for event in events:
            payload = SourceRevisionEventPayload.from_dict(
                json.loads(event.payload_json)
            )
            if (
                event.input_hash != payload.input_hash
                or event.policy_version != "narrative-batch/1:" + run.input_hash
                or event.subject_id != payload.source_ref.document_id
                or payload.expected_read_policy_sha256
                != policies.get(payload.source_ref.document_id)
                or event.event_id
                != "narrative-batch-"
                + canonical_json_hash(
                    {"run": run.input_hash, "source": payload.item_key}
                )
            ):
                raise BatchResumeError("BATCH_FROZEN_MEMBERSHIP_INVALID")
            related = tuple(
                job for job in jobs if job.created_from_event_id == event.event_id
            )
            expected_count = (
                0 if event.subject_id in pins else len(_NARRATIVE_JOB_TYPES)
            )
            if (
                len(related) != expected_count
                or {job.job_type for job in related}
                != (set(_NARRATIVE_JOB_TYPES) if expected_count else set())
                or any(
                    (job.input_hash, job.handler_version) != members[job.job_id]
                    or job.handler_version != versions["handlers"][job.job_type]
                    or job.policy_version != event.policy_version
                    or job.input_hash != event.input_hash
                    or job.subject_id != event.subject_id
                    for job in related
                )
            ):
                raise BatchResumeError("BATCH_FROZEN_MEMBERSHIP_INVALID")
            if reusable and payload.to_dict() != payload_wires.get(event.subject_id):
                raise BatchResumeError("BATCH_FROZEN_MEMBERSHIP_INVALID")
            if reusable:
                manifest = manifests[event.subject_id]
                expected = generation_manifest(
                    request,
                    payload,
                    execution_versions=versions,
                    parser_components=manifest.get("parser_components"),
                    reading_model_projection=manifest.get("reading_model_projection"),
                )
                # Preserve frozen parser/producer interpretation on completed
                # history. The public reader must explicitly replay that version.
                expected["parser_component"] = manifest["parser_component"]
                expected["bundle_producer"] = manifest["bundle_producer"]
                if "material_extractor" in manifest:
                    expected["material_extractor"] = manifest["material_extractor"]
                expected = with_frozen_model_identity(expected, manifest)
                if expected != manifest and not (
                    _completed_history_generation_matches(
                        expected, manifest, completed_history=True
                    )
                    and _completed_read_history(open_artifacts, store, jobs)
                ):
                    raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
            by_document[payload.source_ref.document_id] = (event, payload)
        current_payloads, current_facts = (
            _current_sources(request, reader, deadline=deadline)
            if prepared_sources is None
            else prepared_sources
        )
        if set(by_document) != documents:
            raise BatchResumeError("BATCH_FROZEN_MEMBERSHIP_INVALID")
        ordered_events = []
        for current in current_payloads:
            saved_event, saved = by_document[current.source_ref.document_id]
            saved_wire, current_wire = saved.to_dict(), current.to_dict()
            # Only the pin's interpretation differs when opening a schema-2
            # history under current code. Every source/payload fact must match.
            saved_wire.pop("expected_read_policy_sha256")
            current_wire.pop("expected_read_policy_sha256")
            # Already-created jobs retain their generation descriptions and pins.
            # Same original bytes do not need new model work after a title, issuer
            # declaration or period correction. Current selection/read controls
            # use the current facts separately; no old facts are re-signed here.
            saved_wire.pop("source_metadata")
            current_wire.pop("source_metadata")
            if saved_wire != current_wire:
                raise BatchResumeError("BATCH_SOURCE_FACTS_CHANGED")
            ordered_events.append(saved_event)
        return (
            BatchEvents(
                run.input_hash,
                tuple(ordered_events),
                current_facts,
                manifests,
                pins,
                frozen.get("normalization_config"),
            ),
            versions,
            jobs,
        )
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID") from exc


def _item_generation(request, payload, *, normalization=None, versions=None,
                     parser_components=None,
                     reading_model_projection=READING_PROJECTION_UNSET):
    if (reading_model_projection is READING_PROJECTION_UNSET
            and request.reading_model_projection is not None):
        reading_model_projection = request.reading_model_projection
    versions = versions or _execution_versions(request)
    if payload.subject.kind == "raw":
        raw_versions = {
            k: v
            for k, v in versions.items()
            if k
            not in {
                "projection_prompt",
                "projection_model_request_schema",
                "official_json_adapter",
            }
        }
        if (parser_components is None and normalization is not None
                and payload.source_ref.mime_type == PPTX_MIME
                and payload.source_metadata.source_class == "filing"):
            parser_components = normalization.identity(payload.source_ref.mime_type)
        return generation_manifest(
            request,
            payload,
            execution_versions=raw_versions,
            parser_components=parser_components,
            reading_model_projection=reading_model_projection,
        )
    projected_versions = {k: versions[k] for k in ("adapter", "selector", "handlers")}
    projected_versions.update(
        prompt=versions["projection_prompt"],
        model_request_schema=versions["projection_model_request_schema"],
    )
    return projection_generation_manifest(
        request,
        payload.subject,
        language=payload.source_metadata.language,
        execution_versions=projected_versions,
        bundle_producer=BUNDLE_PRODUCER_VERSION,
        narrative_adapter_version=versions["official_json_adapter"],
        source_metadata=payload.source_metadata.to_dict(),
        reading_model_projection=reading_model_projection,
    )


def _manifest_payload(manifest, policies, key):
    if manifest.get("schema_version") == "narrative-generation/2":
        return SourceRevisionEventPayload.from_dict(
            {
                "schema_version": "source-revision-event/3.0",
                "subject_binding": manifest["subject_binding"],
                "source_metadata": manifest["source_metadata"],
            }
        )
    return SourceRevisionEventPayload.from_dict(
        {
            "schema_version": "source-revision-event/2.0",
            "source_ref": manifest["source_ref"],
            "source_metadata": manifest["source_metadata"],
            "expected_read_policy_sha256": policies[key],
        }
    )


def _resume_item_binding(
    request, reader, store, runs, run, *, deadline,
    open_artifacts: Callable[[], NarrativeArtifactReader], prepared_sources,
):
    """Decode the versioned item binding while retaining the same AUTO jobs/ledger."""
    if run.binding_json is None or prepared_sources is None:
        raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
    try:
        frozen = json.loads(run.binding_json)
        if frozen.get("schema_version") != "narrative-run-binding/4":
            raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
        if frozen["request_sha256"] != request.request_sha256:
            raise BatchResumeError("BATCH_REQUEST_CHANGED")
        versions = frozen["execution_versions"]
        if (
            not isinstance(versions, dict)
            or set(versions) != set(_execution_versions(request))
            or not isinstance(versions.get("handlers"), dict)
            or set(versions["handlers"]) != set(_NARRATIVE_JOB_TYPES)
            or any(
                not isinstance(v, str) or not v
                for k, v in versions.items()
                if k != "handlers"
            )
            or any(
                not isinstance(v, str) or not v for v in versions["handlers"].values()
            )
        ):
            raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
        if (
            run.prompt_version != versions["prompt"]
            or run.model_id != request.model_options["model_id"]
            or (
                run.pricing_version,
                run.input_micro_usd_per_million_tokens,
                run.output_micro_usd_per_million_tokens,
                run.max_tokens,
                run.max_micro_usd,
                run.max_output_bytes,
            )
            != (
                request.pricing_version,
                request.input_micro_usd_per_million_tokens,
                request.output_micro_usd_per_million_tokens,
                request.max_tokens,
                request.max_micro_usd,
                _model_output_budget(request, frozen),
            )
        ):
            raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
        policies = frozen["source_read_policies"]
        raw_keys = {item.item_key for item in request.work_items if item.kind == "raw"}
        if (
            not isinstance(policies, dict)
            or set(policies) != raw_keys
            or any(
                not isinstance(pin, str) or not re.fullmatch(r"[0-9a-f]{64}", pin)
                for pin in policies.values()
            )
            or frozen["read_policy_sha256"] != canonical_json_hash(policies)
            or frozen["read_policy_schema_version"]
            != EXACT_READ_POLICY_FINGERPRINT_SCHEMA_VERSION
        ):
            raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
        manifests = _thaw_generations(frozen)
        pins = frozen["reused_artifact_pins"]
        keys = {item.item_key for item in request.work_items}
        if (
            set(manifests) != keys
            or not isinstance(pins, dict)
            or not set(pins) <= keys
        ):
            raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
        current_payloads, facts = prepared_sources
        current = {payload.item_key: payload for payload in current_payloads}
        if set(current) != keys:
            raise BatchResumeError("BATCH_SOURCE_FACTS_CHANGED")
        jobs = store.list_jobs(job_ids=run.job_ids)
        members = runs.job_bindings(run.run_id)
        if (
            len(jobs) != (len(keys) - len(pins)) * len(_NARRATIVE_JOB_TYPES)
            or set(members) != set(run.job_ids)
            or canonical_json_hash(list(sorted(run.job_ids))) != run.scope_sha256
        ):
            raise BatchResumeError("BATCH_FROZEN_MEMBERSHIP_INVALID")
        if frozen.get("job_prompt_versions") != _job_prompt_versions(jobs, manifests):
            raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
        events = []
        for item in request.work_items:
            _check_preparation_deadline(deadline)
            key = item.item_key
            manifest = manifests[key]
            saved = _manifest_payload(manifest, policies, key)
            if saved.item_key != key or saved.subject != current[key].subject:
                raise BatchResumeError("BATCH_SOURCE_FACTS_CHANGED")
            expected = _item_generation(
                request,
                saved,
                normalization=NarrativeNormalization.from_snapshot(
                    frozen.get("normalization_config"), deadline=deadline
                ),
                versions=versions,
                parser_components=manifest.get("parser_components"),
                reading_model_projection=manifest.get("reading_model_projection"),
            )
            for field in ("parser_component", "bundle_producer", "material_extractor"):
                if field in manifest:
                    expected[field] = manifest[field]
            expected = with_frozen_model_identity(expected, manifest)
            if expected != manifest and not (
                _completed_history_generation_matches(
                    expected, manifest, completed_history=True
                )
                and _completed_read_history(open_artifacts, store, jobs)
            ):
                raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
            event = _events_from_sources(
                request, [saved], (), now=run.created_at
            ).events[0]
            event = Event(
                "narrative-batch-"
                + canonical_json_hash({"run": run.input_hash, "source": key}),
                event.event_type,
                event.subject_type,
                key,
                saved.input_hash,
                canonical_json(saved.to_dict()),
                "narrative-batch/1:" + run.input_hash,
                run.created_at,
                run.created_at,
            )
            if key not in pins:
                actual = store.get_event(event.event_id)
                if actual is None or (
                    actual.event_type,
                    actual.subject_type,
                    actual.subject_id,
                    actual.input_hash,
                    actual.payload_json,
                    actual.policy_version,
                ) != (
                    event.event_type,
                    event.subject_type,
                    key,
                    event.input_hash,
                    event.payload_json,
                    event.policy_version,
                ):
                    raise BatchResumeError("BATCH_FROZEN_MEMBERSHIP_INVALID")
                event = actual
            related = [
                job for job in jobs if job.created_from_event_id == event.event_id
            ]
            count = 0 if key in pins else len(_NARRATIVE_JOB_TYPES)
            if (
                len(related) != count
                or {j.job_type for j in related}
                != (set(_NARRATIVE_JOB_TYPES) if count else set())
                or any(
                    (j.input_hash, j.handler_version) != members[j.job_id]
                    or j.handler_version != versions["handlers"][j.job_type]
                    or j.policy_version != event.policy_version
                    or j.input_hash != event.input_hash
                    or j.subject_id != key
                    for j in related
                )
            ):
                raise BatchResumeError("BATCH_FROZEN_MEMBERSHIP_INVALID")
            events.append(event)
        return (
            BatchEvents(
                run.input_hash,
                tuple(events),
                facts,
                manifests,
                pins,
                frozen.get("normalization_config"),
            ),
            versions,
            jobs,
        )
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID") from exc


def _read_projected_pin(
    artifacts, reader, payload, pin, manifest, *, projection_loader: ProjectionLoader | None,
    normalization=None, expected_model_response_sha256=None,
):
    from .narrative_transport import NarrativeTransportReader
    from .narrative_transport_contracts import NarrativeReadRequest
    from .narrative_contracts import NarrativeBundle
    if manifest.get("execution_versions", {}).get("selector") == "0.9.0" and "selection_generation" not in manifest:
        from .narrative_generation import pinned_reading_manifest
        manifest = pinned_reading_manifest(artifacts, payload, pin, manifest)

    if pin.get("subject_binding") != payload.subject.to_dict() or pin.get(
        "generation_sha256"
    ) != generation_sha256(manifest):
        raise ValueError("BATCH_REUSE_PIN_SUBJECT_MISMATCH")
    result = NarrativeTransportReader(
        artifacts, reader, normalization=normalization,
        projection_loader=projection_loader
    ).read(
        NarrativeReadRequest.from_dict(
            {
                "schema_version": "narrative-read-request/2",
                "narrative_ref": pin,
                "as_of_date": payload.subject.as_of_date,
                "expected_issuer": None,
            }
        )
    )
    bundle = NarrativeBundle.from_dict(json.loads(result.data))
    if expected_model_response_sha256 is not None and (
        bundle.summary.model is None
        or bundle.summary.model.response_sha256 != expected_model_response_sha256
    ):
        raise ValueError("BATCH_REUSE_MODEL_RESPONSE_MISMATCH")
    if "selection_generation" in manifest:
        from .narrative_generation import verify_reading_bundle_generation
        verify_reading_bundle_generation(bundle, manifest)
    if (
        bundle.source_metadata.to_dict() != manifest["source_metadata"]
        or bundle.versions.parser != manifest["parser_component"]["version"]
        or bundle.versions.bundle_producer != manifest["bundle_producer"]
        or bundle.versions.selector != manifest["execution_versions"]["selector"]
        or (
            bundle.summary.model is not None
            and (
                bundle.summary.model.model_id != manifest["model"]["model_id"]
                or bundle.summary.model.adapter_id
                != manifest["execution_versions"]["adapter"]
                or bundle.summary.model.prompt_version
                != manifest["execution_versions"]["prompt"]
            )
        )
    ):
        raise ValueError("BATCH_REUSE_BUNDLE_GENERATION_MISMATCH")
    return (
        bundle.selection.status in {"selected", "partial"}
        and bundle.summary.status == "completed"
        and bool(bundle.evidence_spans)
    ) or (
        bundle.selection.coverage_complete
        and bundle.selection.status == "skipped_no_narrative"
        and bundle.summary.status == "summary_not_needed"
        and not bundle.evidence_spans
        and bundle.selection.selected_count == 0
    )


def _reselection_for_reuse(payload, reader, manifest, *, projection_loader, normalization,
                           work_budget_factory, deadline):
    @cache
    def reselect():
        from .narrative_select import NarrativeSelectHandler

        def checkpoint():
            _check_preparation_deadline(deadline)
        checkpoint()
        try:
            return NarrativeSelectHandler(
                reader=reader, selector_version=manifest["execution_versions"]["selector"],
                normalization=normalization, projection_loader=projection_loader,
                work_budget_factory=work_budget_factory,
            ).select_source(payload, checkpoint=checkpoint)
        except TimeoutError:
            raise
        except Exception as exc:
            raise BatchResumeError("BATCH_REUSE_RESELECT_FAILED") from exc

    return reselect


def _find_item_reuse_pin(
    artifacts, reader, payload, manifest, facts, *, reselect, request_digest, legacy_matches, runs,
    projection_loader: ProjectionLoader | None = None, normalization=None,
):
    from .narrative_generation import artifact_pin, discovered_cache_read

    def read_candidate(version, effective, response_sha256=None):
        if payload.subject.kind == "raw":
            pin = artifact_pin(version)
            if read_reuse_pin(
                artifacts, reader, payload, pin, facts, effective, normalization=normalization,
                expected_model_response_sha256=response_sha256,
            ):
                return pin
        else:
            pin = {
                "schema_version": "narrative-ref/2",
                "artifact_version_id": version.artifact_version_id,
                "artifact_sha256": version.content_sha256,
                "byte_size": version.byte_size,
                "subject_binding": payload.subject.to_dict(),
                "generation_sha256": generation_sha256(effective),
            }
            if _read_projected_pin(
                artifacts, reader, payload, pin, effective, projection_loader=projection_loader,
                normalization=normalization, expected_model_response_sha256=response_sha256,
            ):
                return pin
        return None

    if payload.subject.kind == "raw":
        if pin := find_reuse_pin(
            artifacts, reader, payload, manifest, facts, normalization=normalization, reselect=reselect,
        ):
            return pin, manifest
    else:
        from .narrative_generation import ReadingReuseVerifier, invalid_cache_candidate, reading_candidate_manifest

        reading = manifest.get("execution_versions", {}).get("selector") == "0.9.0"
        verification = ReadingReuseVerifier(reselect)
        versions = (artifacts.visible_base_generation_candidates(subject=payload.subject,
                    base_generation_sha256=generation_sha256(manifest)) if reading else
                    artifacts.visible_subject_generation_candidates(subject=payload.subject,
                        generation_sha256=generation_sha256(manifest)))
        for version in versions:
            effective = manifest
            try:
                metadata = json.loads(version.metadata_json)
                if reading:
                    effective = reading_candidate_manifest(version, manifest)
                elif not isinstance(metadata, dict) or metadata.get("generation_manifest") != manifest:
                    raise ValueError("BATCH_REUSE_MANIFEST_INVALID")
            except (ValueError, KeyError, TypeError) as error:
                invalid_cache_candidate(error)
                continue
            if reading and not verification.matches(effective):
                continue
            if pin := discovered_cache_read(lambda: read_candidate(version, effective)):
                return pin, manifest

    if candidate := find_paid_reading_reuse(
        artifacts, payload.subject, manifest, reselect=reselect,
        request_digest=request_digest, read=read_candidate,
    ):
        return candidate
    if candidate := find_local_auto_publication(
        artifacts, payload.subject, manifest, runs=runs, reselect=reselect,
        request_digest=request_digest, read=read_candidate,
    ):
        return candidate
    return find_legacy_publication(
        artifacts, payload.subject, matches=legacy_matches(), reselect=reselect, read=read_candidate,
    )


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _storage_guard(request, catalog, db_path, work_dir, input_hash, *, read_only=False):
    def shared_database_sizes() -> tuple[int, ...]:
        return database_file_sizes(db_path) + catalog.narrative_database_sizes()

    baseline_path = work_dir / "storage-baseline.json"
    baseline = None
    owned_accounting = None
    if read_only and not baseline_path.is_file():
        raise BatchResumeError("BATCH_WORK_BASELINE_MISSING")
    if baseline_path.exists():
        saved = json.loads(baseline_path.read_text(encoding="utf-8"))
        if saved.get("input_hash") != input_hash:
            raise ValueError("BATCH_WORK_DIRECTORY_CONFLICT")
        baseline = tuple(saved["sizes"])
        if saved.get("schema_version") == "narrative-storage-baseline/2":
            owned_accounting = (db_path, request.run_id)
    elif not read_only:
        owned_accounting = (db_path, request.run_id)
    if owned_accounting is not None:
        # Shared SQLite pages/WAL and the shared CAS tree have no meaningful
        # per-run physical delta. CAS writes are attributed by their owner in
        # the existing AUTO ledger; only this run's private work tree is sampled.
        guard = BatchStorageBudget(files=(), persistent_dirs=(work_dir,), scratch_dirs=(),
            max_persistent_bytes=request.max_persistent_bytes,
            max_scratch_bytes=request.max_scratch_bytes, baseline=baseline,
            owned_accounting=owned_accounting, database_sizes=shared_database_sizes)
        if baseline is None:
            baseline_bytes = canonical_json({
                "schema_version": "narrative-storage-baseline/2", "input_hash": input_hash,
                "sizes": list(guard.baseline),
            }).encode("utf-8")
            if len(baseline_bytes) > request.max_persistent_bytes:
                raise StorageBudgetExceeded("PERSISTENT_BYTES_EXCEEDED")
            baseline_path.write_bytes(baseline_bytes)
        return guard
    # Some pre-ledger baselines have a ninth slot for AUTO recovery locators.
    control_dir = (catalog.legacy_narrative_generation_directory()
                   if len(baseline or ()) == LegacyStorageFootprint.WORK_INDEX + 2 else None)
    legacy_footprint = LegacyStorageFootprint(
        shared_database_sizes, catalog.narrative_object_bytes, work_dir, control_dir,
    )
    guard = BatchStorageBudget(files=(), persistent_dirs=(work_dir,),
        scratch_dirs=(), max_persistent_bytes=request.max_persistent_bytes,
        max_scratch_bytes=request.max_scratch_bytes, baseline=baseline, legacy_footprint=legacy_footprint)
    if db_path.is_file():
        guard.adopt_owned_accounting(db_path, request.run_id, work_dir, create_floor=False)
    return guard


def run_batch(request: NarrativeBatchRequest, *, project_root: Path, catalog_config_path: Path,
              db_path: Path, work_dir: Path,
              on_admitted: Callable[[], None] | None = None) -> dict[str, Any]:
    """Run or resume this exact finite request; paid uncertainty stays reserved."""
    deadline = time.monotonic() + request.max_seconds
    project_root, catalog_config_path, db_path, work_dir = (
        path.resolve() for path in (project_root, catalog_config_path, db_path, work_dir))
    if not db_path.parent.is_dir():
        raise ValueError("AUTOMATION_DATABASE_PARENT_MISSING")
    _check_preparation_deadline(deadline)
    with os_file_mutex(db_path.with_name(db_path.name + ".batch-owner.lock"), timeout_seconds=0.2):
        _check_preparation_deadline(deadline)
        config = load_catalog_config(catalog_config_path, project_root=project_root)
        _check_preparation_deadline(deadline)
        catalog = SourceCatalog(config)
        try:
            return _run_owned(request, catalog, project_root, catalog_config_path, db_path, work_dir,
                              deadline=deadline, on_admitted=on_admitted)
        finally:
            catalog.close()


def _run_owned(
    request, catalog, project_root, config_path, db_path, work_dir, *, deadline, on_admitted=None,
):
    _check_preparation_deadline(deadline)
    reader = SourceVersionReader(catalog)
    projection_loader = bind_projection_loader(catalog)
    # This directory is dedicated to batch records/logs. It must not contain or
    # be an ancestor of raw/config/catalog/database paths being measured.
    if catalog.storage_is_within(work_dir) or any(
        path.is_relative_to(work_dir) for path in (project_root, db_path, config_path)
    ):
        raise ValueError("BATCH_WORK_DIRECTORY_OVERLAPS_STORAGE")
    if (
        work_dir.exists()
        and any(work_dir.iterdir())
        and not (work_dir / "storage-baseline.json").exists()
    ):
        raise ValueError("BATCH_WORK_DIRECTORY_NOT_EMPTY")
    # Complete pure source preparation before AUTO can initialize or migrate.
    # Reuse these facts on resume; code upgrades never re-sign persisted jobs.
    previous = (
        NarrativeRunStore.read_existing_run(db_path, request.run_id)
        if db_path.is_file()
        else None
    )
    frozen = (
        json.loads(previous.binding_json)
        if previous is not None and previous.binding_json is not None
        else None
    )
    if frozen is not None:
        normalization = NarrativeNormalization.from_snapshot(
            frozen.get("normalization_config"), deadline=deadline
        )
    else:
        normalization = NarrativeNormalization.from_project(
            project_root,
            enabled=any(ref.mime_type == PPTX_MIME for ref in request.sources),
            deadline=deadline,
        )
    # One document-work ceiling for this batch, resolved once here — the
    # selection algorithm must not read a configuration file per document.
    work_budget_factory = document_work_budget_factory()
    prepared_sources = _current_sources(
        request,
        reader,
        deadline=deadline,
        normalization=normalization,
        projection_loader=projection_loader,
    )
    effective_versions = _effective_execution_versions(
        request,
        frozen.get("execution_versions", {}) if frozen is not None else None,
    )
    for payload in prepared_sources[0]:
        _check_preparation_deadline(deadline)
        if (payload.subject.kind == "official_json"
                or effective_versions.get("selector") == "0.9.0"):
            # The actual select/public-read owner verifies source bytes. Avoid
            # reading them here too; metadata admission was checked above.
            continue
        opened = reader.open_version(
            source_ref(payload),
            purpose="narrative_derivation",
            expected_read_policy_sha256=payload.expected_read_policy_sha256,
        )
        _check_preparation_deadline(deadline)
        validate_opened_source(
            source_ref(payload),
            opened,
            expected_read_policy_sha256=payload.expected_read_policy_sha256,
        )
        _check_preparation_deadline(deadline)
    _check_preparation_deadline(deadline)
    manifests = _thaw_generations(frozen) if frozen is not None and "generation_settings" in frozen else {
        payload.item_key: _item_generation(
            request, payload, normalization=normalization, versions=effective_versions
        )
        for payload in prepared_sources[0]
    }
    lock_dir = catalog.legacy_narrative_generation_directory()
    lock_dir.mkdir(parents=True, exist_ok=True)
    with ExitStack() as locks:
        def acquire(path):
            _check_preparation_deadline(deadline)
            try:
                locks.enter_context(
                    os_file_mutex(path, timeout_seconds=max(0.001, deadline - time.monotonic()))
                )
            except FileMutexLockedError as exc:
                raise BatchResumeError("BATCH_GENERATION_BUSY") from exc

        # All modern coordinators enter same-source scope before discovering
        # old owner files. Each original exact lock remains usable by older code.
        scopes = {scope for manifest in manifests.values()
                  if (scope := paid_reuse_scope_sha256(manifest)) is not None}
        for scope in sorted(scopes):
            acquire(lock_dir / ("paid-" + scope + ".lock"))
        legacy_owners = legacy_generation_owners(
            lock_dir, manifests, checkpoint=lambda: _check_preparation_deadline(deadline),
        ) if previous is None else {}
        owner_paths = {_generation_pointer(catalog, manifest) for manifest in manifests.values()}
        owner_paths.update(pointer for paths in legacy_owners.values() for pointer in paths)
        for pointer in sorted(owner_paths):
            acquire(pointer.with_suffix(".lock"))
        return _run_prepared(
            request,
            catalog,
            project_root,
            config_path,
            db_path,
            work_dir,
            deadline=deadline,
            prepared_sources=prepared_sources,
            manifests=manifests,
            legacy_owners=legacy_owners,
            normalization=normalization,
            projection_loader=projection_loader,
            work_budget_factory=work_budget_factory,
            effective_versions=effective_versions,
            on_admitted=on_admitted,
        )


def _paid_summary_recovery_candidates(binding, run, jobs, runs):
    """Only an exact new-protocol paid failure can request a zero-POST replay.

    Typed pin observation is not proof of stored response bytes. The worker's
    existing caller checks those bytes and exact request binding before use;
    any mismatch stays failed without acquiring another provider allowance.
    """
    from .narrative_paid_response import PaidResponsePin, PaidResponseError
    if run is None or run.blocked:
        return ()
    records = runs.reservations_for_run(run.run_id)
    candidates = []
    for job in jobs:
        manifest = binding.generation_manifests.get(job.subject_id, {})
        projection = manifest.get('reading_model_projection')
        expected_prompt: str | None
        if projection == EXTRACTIVE_MODEL_PROJECTION_VERSION:
            expected_prompt = EXTRACTIVE_PROMPT_VERSION
        else:
            protocol = scoped_protocol_for_projection(projection)
            expected_prompt = protocol.prompt if protocol else None
        if (job.job_type != 'source.narrative_summarize'
                or job.status not in {JobStatus.DEAD_LETTER, JobStatus.RETRY_WAIT}
                or expected_prompt is None):
            continue
        paid = [record for record in records if record.job_id == job.job_id and record.paid_response_json]
        if len(paid) != 1:
            continue
        record = paid[0]
        if record.output_bytes not in (None, 0) or record.output_sha256 is not None:
            continue
        try:
            pin = PaidResponsePin.from_json(record.paid_response_json)
        except PaidResponseError:
            continue
        if (pin.request_sha256 == record.request_sha256 and pin.model_id == run.model_id
                and pin.prompt_version == expected_prompt):
            candidates.append((job.job_id, record.request_sha256))
    return tuple(candidates)


def _run_prepared(
    request,
    catalog,
    project_root,
    config_path,
    db_path,
    work_dir,
    *,
    deadline,
    prepared_sources,
    manifests,
    legacy_owners,
    normalization,
    projection_loader: ProjectionLoader,
    work_budget_factory,
    effective_versions,
    on_admitted=None,
):
    reader = SourceVersionReader(catalog)
    store = AutomationStore(db_path) if db_path.exists() else None
    runs = NarrativeRunStore(db_path) if store is not None else None
    previous = runs.get_run(request.run_id) if runs is not None else None
    versions = effective_versions
    current_jobs: tuple[Job, ...] = ()
    if previous is not None:
        binding, versions, current_jobs = _resume_binding(
            request,
            reader,
            store,
            runs,
            previous,
            deadline=deadline,
            open_artifacts=catalog.open_narrative_artifact_reader,
            prepared_sources=prepared_sources,
        )
        guard = _storage_guard(
            request, catalog, db_path, work_dir, binding.input_hash, read_only=True
        )
    else:
        binding = _events_from_sources(request, *prepared_sources, now=_now())
        pins = {}
        readonly_artifacts = catalog.open_narrative_artifact_reader()
        try:
            facts = {
                item.get("item_key", item.get("document_id")): item
                for item in prepared_sources[1]
            }
            for payload in prepared_sources[0]:
                _check_preparation_deadline(deadline)
                document = payload.item_key
                manifest = manifests[document]
                reselect = _reselection_for_reuse(
                    payload, reader, manifest, projection_loader=projection_loader,
                    normalization=normalization, work_budget_factory=work_budget_factory, deadline=deadline,
                )

                @cache
                def request_digest():
                    return selected_metered_request_sha256(reselect(), manifest, request.model_options)

                @cache
                def legacy_matches():
                    owner_paths = legacy_owners.get(document, ())
                    if not owner_paths or (digest := request_digest()) is None:
                        return ()
                    return tuple(match for path in owner_paths
                                 if (match := matching_legacy_owner(path, document, manifest, digest)) is not None)

                try:
                    candidate = (
                        _find_item_reuse_pin(
                            readonly_artifacts,
                            reader,
                            payload,
                            manifests[document],
                            facts[document],
                            reselect=reselect,
                            request_digest=request_digest,
                            legacy_matches=legacy_matches,
                            runs=runs,
                            projection_loader=projection_loader,
                            normalization=normalization,
                        )
                        if not request.refresh
                        else None
                    )
                except BatchResumeError:
                    raise
                except ValueError as exc:
                    raise BatchResumeError("BATCH_REUSE_ARTIFACT_INVALID") from exc
                _check_preparation_deadline(deadline)
                # A visible artifact can predate the execution named by the
                # recovery pointer. Reads leave that owner intact; an explicit
                # refresh must check it before making a new request.
                if candidate is not None:
                    pins[document], manifests[document] = candidate
                else:
                    _check_generation_owner(
                        _generation_pointer(catalog, manifest), db_path, request.run_id,
                        unconfirmed_item_key=None if request.refresh else document,
                    )
                    for match in legacy_matches():
                        _check_generation_owner(
                            match.pointer, db_path, request.run_id,
                            unconfirmed_item_key=None if request.refresh else document,
                        )
        finally:
            readonly_artifacts.close()
        binding = BatchEvents(
            binding.input_hash,
            binding.events,
            binding.source_facts,
            manifests,
            pins,
            normalization.snapshot(),
            frozenset(key for key in pins
                      if manifests[key].get("execution_versions", {}).get("selector") == "0.9.0"),
        )
        _check_preparation_deadline(deadline)
        work_dir.mkdir(parents=True, exist_ok=True)
        # Save the baseline before new AUTO initialization/materialization grows files.
        guard = _storage_guard(request, catalog, db_path, work_dir, binding.input_hash)
        if store is None:
            _check_preparation_deadline(deadline)
            store = AutomationStore(db_path)
            runs = NarrativeRunStore(db_path)
    assert store is not None and runs is not None
    gate = store.read_runtime_gate()
    paid_recovery = _paid_summary_recovery_candidates(binding, previous, current_jobs, runs)
    if gate.desired_state is RuntimeState.ENABLED and previous is None:
        raise ValueError("AUTOMATION_RUNTIME_ALREADY_ENABLED")
    if previous is not None and not paid_recovery and (
        all(job.status in _TERMINAL for job in current_jobs)
        or (previous.blocked and _blocked_history_is_idle(store, current_jobs, gate))
    ):
        # Completed or blocked idle history is a read, not a new execution.
        # Blocked pending jobs and the original usage remain untouched.
        readonly_artifacts = catalog.open_narrative_artifact_reader()
        try:
            documents = _final_documents(
                request,
                binding,
                store,
                runs,
                readonly_artifacts,
                read_only=True,
                job_ids=previous.job_ids,
                reader=reader,
                normalization=normalization,
                projection_loader=projection_loader,
            )
        finally:
            readonly_artifacts.close()
        if all(
            document["status"] not in {"activation_pending", "succeeded"}
            for document in documents
        ):
            status = _finished_status(current_jobs, completed=all(
                document["status"] == "completed" for document in documents
            ))
            if previous.blocked:
                status = _blocked_status(previous)
            return _receipt(previous.run_id, status, documents, runs, guard)
    if previous is not None:
        # Only a fully returned public read can avoid execution admission.
        # Pending work, paid-response recovery and activation recovery still
        # require the exact deployed recipe before any workers/gate writes.
        _validate_normalization_binding(
            binding.generation_manifests, binding.normalization_config
        )
        _effective_execution_versions(request, versions, require_available=True)
    if previous is not None and store.has_running_jobs_outside_scope(previous.job_ids):
        raise ValueError("AUTOMATION_FOREIGN_WORKER_ACTIVE")
    if guard.owned_accounting is None:
        guard.adopt_owned_accounting(db_path, request.run_id, work_dir, create_floor=True)
    status = "partial"
    generation = None
    supervisor = None
    try:
        if gate.desired_state is RuntimeState.ENABLED:
            # A surviving enabled gate can only be recovered by the run
            # durably recorded as its owner. Bind and fence it before AUTO
            # events/jobs can be written.
            with catalog.operation_lock(operation="narrative-batch-start"):
                generation = runs.activate_run(
                    request.run_id,
                    expected_generation=gate.control_generation,
                    updated_at=_now(),
                ).control_generation

        if previous is None:
            scheduler = AutomationScheduler(
                store,
                create_default_registry(),
                PolicyConfig(allow_llm=True, allow_network=True),
            )
            event_ids = {
                event.event_id
                for event in binding.events
                if event.subject_id not in binding.reused_artifact_pins
            }
            for event in binding.events:
                if event.subject_id in binding.reused_artifact_pins:
                    continue
                stored = store.get_event(event.event_id)
                if stored is None:
                    stored = store.put_event(event).value
                elif (
                    stored.input_hash,
                    stored.payload_json,
                    stored.policy_version,
                    stored.subject_id,
                ) != (
                    event.input_hash,
                    event.payload_json,
                    event.policy_version,
                    event.subject_id,
                ):
                    raise RunConflictError("batch event changed")
                scheduler.materialize_event(stored)
            scoped_jobs = store.list_jobs(event_ids=tuple(event_ids))
            job_ids = tuple(job.job_id for job in scoped_jobs)
            run = runs.create_run(
                run_id=request.run_id,
                input_hash=binding.input_hash,
                job_ids=job_ids,
                model_id=request.model_options["model_id"],
                prompt_version=NARRATIVE_PROMPT_VERSION,
                pricing_version=request.pricing_version,
                input_micro_usd_per_million_tokens=request.input_micro_usd_per_million_tokens,
                output_micro_usd_per_million_tokens=request.output_micro_usd_per_million_tokens,
                max_tokens=request.max_tokens,
                max_micro_usd=request.max_micro_usd,
                max_output_bytes=_model_output_budget(request),
                created_at=_now(),
                binding_json=_frozen_binding(request, binding, jobs=scoped_jobs),
            )
        else:
            run = previous
        if on_admitted is not None:
            on_admitted()
        if not run.job_ids:
            readonly_artifacts = catalog.open_narrative_artifact_reader()
            try:
                documents = _final_documents(
                    request,
                    binding,
                    store,
                    runs,
                    readonly_artifacts,
                    read_only=True,
                    job_ids=(),
                    reader=reader,
                    normalization=normalization,
                    projection_loader=projection_loader,
                )
                try:
                    guard.check()
                except StorageBudgetExceeded as exc:
                    runs.block_run(run.run_id, error_code=str(exc), updated_at=_now())
                    return _receipt(
                        run.run_id, "storage_exhausted", documents, runs, guard
                    )
                return _receipt(run.run_id, "completed", documents, runs, guard)
            finally:
                readonly_artifacts.close()
        artifacts = catalog.open_narrative_artifact_store(
            write_policy=guard.object_write_policy(request.max_final_bytes),
        )
        for document, manifest in binding.generation_manifests.items():
            if document not in binding.reused_artifact_pins:
                _write_generation_owner(
                    _generation_pointer(catalog, manifest), db_path, run.run_id,
                    storage_guard=guard,
                )
        dispatcher = NarrativeEffectDispatcher(
            store,
            artifacts,
            allowed_job_ids=run.job_ids,
            generation_manifests=binding.generation_manifests,
            projection_loader=projection_loader,
        )
        supervisor = AutomationSupervisor(
            SupervisorConfig(
                db_path=db_path,
                log_dir=work_dir / "logs",
                profile=request.profile,
                runtime_factory_path="company_wiki.automation.narrative_worker_factory:create_runtime",
                runtime_options_json=canonical_json(
                    {
                        "project_root": str(project_root),
                        "catalog_config_path": str(config_path),
                        "run_id": run.run_id,
                        "expected_run_input_hash": run.input_hash,
                        "model": request.model_options,
                        "max_final_bytes": request.max_final_bytes,
                        "normalization_config": binding.normalization_config,
                        "normalization_parsers": _normalization_parsers(
                            binding, versions
                        ),
                        "normalization_deadline": deadline,
                        "response_storage": {
                            "work_dir": str(work_dir),
                            "baseline": list(guard.baseline),
                            "max_persistent_bytes": guard.max_persistent_bytes,
                            "max_scratch_bytes": guard.max_scratch_bytes,
                        },
                    }
                ),
                compute_job_types=(
                    "source.narrative_select",
                    "source.narrative_verify",
                ),
                model_job_types=("source.narrative_summarize",),
                allowed_job_ids=run.job_ids,
                heartbeat_interval_seconds=1,
                lease_seconds=15,
                idle_sleep_seconds=0.05,
                maintenance_interval_seconds=0.05,
                stop_grace_seconds=2,
                child_log_max_bytes=262144,
            )
        )
        if generation is None:
            with catalog.operation_lock(operation="narrative-batch-start"):
                current = store.read_runtime_gate()
                generation = runs.activate_run(
                    request.run_id,
                    expected_generation=current.control_generation,
                    updated_at=_now(),
                ).control_generation
        for job_id, request_sha256 in paid_recovery:
            store.retry_paid_narrative_summary(run_id=run.run_id, job_id=job_id,
                request_sha256=request_sha256, now=_now(), expected_generation=generation)
        terminal = _TERMINAL
        current_jobs = store.list_jobs(job_ids=run.job_ids)
        if len(current_jobs) != len(run.job_ids):
            raise RunConflictError("batch run job disappeared")
        needs_workers = any(job.status not in terminal for job in current_jobs)
        if not run.blocked and needs_workers and time.monotonic() < deadline:
            guard.check()
            supervisor.start()
        while time.monotonic() < deadline:
            current_gate = store.read_runtime_gate()
            if (
                current_gate.desired_state is not RuntimeState.ENABLED
                or current_gate.control_generation != generation
            ):
                status = "paused"
                break
            guard.check(force=False)
            if not run.blocked:
                supervisor.maintain()
                # Finished model attempts with no provider receipt may have
                # reached the provider. Reconcile their reserved bounds as
                # unknown without refunding them; repeat calls are idempotent.
                runs.settle_finished_attempt_reservations(
                    run_id=run.run_id, settled_at=_now()
                )
            now = _now()
            dispatcher.dispatch_next(
                worker_id="narrative-batch-projector",
                now=now,
                lease_until=(
                    datetime.now(timezone.utc) + timedelta(seconds=30)
                ).strftime("%Y-%m-%dT%H:%M:%SZ"),
                expected_generation=generation,
            )
            dispatcher.reconcile_prepared(activated_at=now)
            jobs = store.list_jobs(job_ids=run.job_ids)
            if len(jobs) != len(run.job_ids):
                raise RunConflictError("batch run job disappeared")
            current_run = runs.get_run(run.run_id)
            if current_run is None:
                raise RunConflictError("batch run disappeared")
            # The ledger's hard limit is independent of whether maintenance
            # has already terminalized dependent jobs after a model failure.
            if current_run.blocked:
                status = _blocked_status(current_run)
                break
            if all(job.status in terminal for job in jobs):
                status = _finished_status(jobs, completed=all(job.status is JobStatus.SUCCEEDED for job in jobs))
                break
            time.sleep(0.05)
    except (KeyboardInterrupt, RuntimeGateClosedError):
        # Pause/cancel may occur after the loop's gate snapshot but before a
        # dispatcher write. It is normal control flow; keep pending work and
        # accounting, stop children in finally, and resume the frozen run.
        status = "paused"
    except StorageBudgetExceeded as exc:
        runs.block_run(run.run_id, error_code=str(exc), updated_at=_now())
        status = "storage_exhausted"
    finally:
        if supervisor is not None:
            supervisor.stop()
        if generation is not None:
            with catalog.operation_lock(operation="narrative-batch-stop"):
                current = store.read_runtime_gate()
                if current.control_generation == generation:
                    store.set_runtime_gate(
                        RuntimeState.PAUSED,
                        updated_at=_now(),
                        expected_generation=generation,
                    )
    documents = _final_documents(
        request,
        binding,
        store,
        runs,
        artifacts,
        job_ids=run.job_ids,
        reader=reader,
        normalization=normalization,
        projection_loader=projection_loader,
    )
    for document in documents:
        item_key = document.get("item_key", document.get("document_id"))
        if item_key in binding.reused_artifact_pins:
            continue
        manifest = binding.generation_manifests.get(item_key)
        if manifest is not None:
            pointer = _generation_pointer(catalog, manifest)
            if document["status"] == "completed" or _generation_owner_finished(
                db_path, run.run_id, item_key
            ):
                pointer.unlink(missing_ok=True)
    if status == "completed" and any(
        document["status"] != "completed" for document in documents
    ):
        status = "partial"
    return _receipt(run.run_id, status, documents, runs, guard)


def _normalization_parsers(binding, versions):
    """Pass every native format's recorded parser to its owning Worker."""
    from company_wiki.source_catalog.narrative_formats import NORMALIZED_MIME_TYPES

    parsers = {}
    for event in binding.events:
        payload = SourceRevisionEventPayload.from_dict(json.loads(event.payload_json))
        if (
            payload.source_metadata.source_class != "filing"
            or payload.source_ref.mime_type not in NORMALIZED_MIME_TYPES
        ):
            continue
        manifest = binding.generation_manifests.get(event.subject_id)
        parsers[event.subject_id] = (manifest["parser_component"]["version"] if manifest else
            versions.get("document_normalization", "1.0.0"))
    return parsers


def _generation_pointer(catalog, manifest):
    return catalog.legacy_narrative_generation_directory() / (generation_sha256(manifest) + ".json")



def _generation_owner_finished(db_path, run_id, unconfirmed_item_key=None):
    if not db_path.is_file():
        return False
    with NarrativeRunReader.open(db_path) as reader:
        return reader.generation_execution_finished(run_id, unconfirmed_item_key=unconfirmed_item_key)


def _check_generation_owner(pointer, db_path, run_id, *, unconfirmed_item_key):
    if not pointer.exists():
        return
    try:
        owner = GenerationOwner.from_pointer(pointer)
        if owner.database.resolve() == db_path.resolve() and owner.run_id == run_id:
            return
        if _generation_owner_finished(owner.database, owner.run_id, unconfirmed_item_key):
            pointer.unlink()
            return
        runtime_feedback.checkpoint("original-generation-owner-required", related_run_id=owner.run_id)
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError,
            NarrativeRunError, AutomationMigrationError) as original_error:
        raise BatchResumeError("BATCH_GENERATION_RECOVERY_REQUIRED") from original_error
    raise BatchResumeError("BATCH_GENERATION_RECOVERY_REQUIRED")


def _write_generation_owner(pointer, db_path, run_id, *, storage_guard=None):
    import os
    content = canonical_json({"schema_version": "narrative-generation-recovery/1",
                              "automation_db": str(db_path), "run_id": run_id})
    size = len(content.encode("utf-8"))
    if storage_guard is not None and size > storage_guard.max_scratch_bytes:
        raise StorageBudgetExceeded("SCRATCH_BYTES_EXCEEDED")
    def write(admit):
        created = not pointer.exists()
        if created:
            admit(pointer.name, size)
        temporary = pointer.with_suffix(".partial")
        try:
            with temporary.open("w", encoding="utf-8") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, pointer)
            return pointer.name, size if created else 0
        finally:
            temporary.unlink(missing_ok=True)
    if storage_guard is not None and storage_guard.owned_accounting is not None:
        accounting = storage_guard.accounting_store()
        if accounting is None:
            raise ValueError("BATCH_STORAGE_ACCOUNTING_UNAVAILABLE")
        current = storage_guard.snapshot()
        store_id = "control:" + str(pointer.parent.resolve())
        accounting.account_storage_write(run_id=run_id, store_id=store_id,
            max_bytes=max(0, storage_guard.max_persistent_bytes - current.run_file_bytes), write=write)
    else:
        write(lambda _key, _size: None)


def _blocked_status(run) -> str:
    return "storage_exhausted" if run.block_reason in StorageBudgetExceeded.CODES else "budget_exhausted"


def _finished_status(jobs: tuple[Job, ...], *, completed: bool) -> str:
    errors = {job.last_error_code for job in jobs}
    if errors & StorageBudgetExceeded.CODES:
        return "storage_exhausted"
    if "MODEL_BUDGET_DENIED" in errors:
        return "budget_exhausted"
    return "completed" if completed else "failed"


def _blocked_history_is_idle(
    store: AutomationStore, jobs: tuple[Job, ...], gate: RuntimeGate,
) -> bool:
    """Read blocked history only when execution and delivery are quiescent.

    A paused gate fences new claims. Unfinished attempts (even expired) and
    unpublished effects retain the normal recovery path. Bounded outbox reads
    use the actual effect/job foreign key: another run cannot reactivate this
    blocked history, and opaque outbox identities need no derived naming.
    """
    if gate.desired_state is not RuntimeState.PAUSED:
        return False
    for job in jobs:
        if job.status in {JobStatus.LEASED, JobStatus.RUNNING, JobStatus.VERIFYING}:
            return False
        if any(attempt.finished_at is None for attempt in store.list_attempts(job.job_id)):
            return False
        if any(
            effect.status not in {EffectStatus.VERIFIED, EffectStatus.FAILED, EffectStatus.CANCELLED}
            for effect in store.list_effects(job.job_id)
        ):
            return False
    return not any(
        store.list_outbox_entries(status=status, limit=1, allowed_job_ids=tuple(job.job_id for job in jobs))
        for status in ("pending", "leased", "failed")
    )


def _receipt(run_id, status, documents, runs, guard):
    budget = runs.budget_snapshot(run_id)
    paid_writer_seen = False
    reservations = getattr(runs, 'reservations_for_run', None)
    if callable(reservations):
        from .narrative_paid_response import PaidResponsePin, PaidResponseError
        for record in reservations(run_id):
            if record.paid_response_json is None:
                continue
            try:
                pin = PaidResponsePin.from_json(record.paid_response_json)
            except PaidResponseError:
                continue
            # The same AUTO pin records a completed durable object write. This
            # merges a child observation, not a new meter/baseline or an exact
            # simultaneous-writer peak measurement.
            guard.peak = max(guard.peak, pin.byte_size)
            paid_writer_seen = True
    storage = guard.snapshot()
    return {
        "schema_version": "narrative-batch-result/2"
        if any("item_key" in item for item in documents)
        else "narrative-batch-result/1",
        "run_id": run_id,
        "status": status,
        **(
            {"items": documents}
            if any("item_key" in item for item in documents)
            else {"documents": documents}
        ),
        "budget": {
            "tokens": budget.charged_tokens,
            "estimated_micro_usd": budget.charged_micro_usd,
            "unknown_reservations": budget.unknown_reservations,
            "unsettled_reservations": budget.unsettled_reservations,
        },
        "storage": {
            "persistent_added_bytes": storage.persistent_added_bytes,
            "scratch_peak_bytes": storage.scratch_peak_bytes,
            **({"accounting_scope": "owned_objects_and_run_files",
                "shared_database_bytes": guard.shared_database_bytes,
                "shared_database_attributed_to_run": False}
               if getattr(guard, "owned_accounting", None) is not None else {}),
            **({'scratch_peak_observation': 'committed_writer_lower_bound'}
               if paid_writer_seen else {}),
        },
    }



def _attempt_model_diagnostics(store, reservations, summary_job):
    """Read optional observed meters; old receipts keep their original shape."""
    from .narrative_summary_execution import extract_summary_execution, SUMMARY_EXECUTION_MARKERS
    observations = []
    for attempt in store.list_attempts(summary_job.job_id):
        raw = attempt.result_json
        if raw is None or not any(field in raw for field in ('"reasoning_tokens":', '"usage_diagnostic":', '"failed_final":', '"execution"', *SUMMARY_EXECUTION_MARKERS)):
            continue
        try:
            parsed = HandlerResult.from_dict(json.loads(raw))
            metrics = parsed.metrics
            failed = parsed.result.get("failed_final")
            diagnostic = FailedFinalDiagnostic.from_dict(failed).to_dict() if failed is not None else None
            execution = extract_summary_execution(parsed.result)
            if metrics.reasoning_tokens is None and metrics.usage_diagnostic is None and diagnostic is None and execution is None:
                continue
            reservation = reservations.get(attempt.attempt_id)
            observation: dict[str, Any] = {
                "attempt_id": attempt.attempt_id,
                "usage_status": reservation.usage_status if reservation else "unknown",
                "input_tokens": reservation.input_tokens if reservation else None,
                "output_tokens": reservation.output_tokens if reservation else None,
                "reasoning_tokens": metrics.reasoning_tokens,
                "usage_diagnostic": metrics.usage_diagnostic,
            }
            if diagnostic is not None:
                observation["failed_final"] = diagnostic
            if execution is not None:
                observation["execution"] = execution
            observations.append(observation)
        except (KeyError, TypeError, ValueError):
            # Optional diagnostics never change the original job/fee outcome.
            observations.append({"attempt_id": attempt.attempt_id,
                                 "diagnostic_status": "stored_observation_unreadable"})
    return observations


def _item_result(request, payload, document):
    if request.schema_version == "narrative-batch-request/1":
        return document
    result = {
        k: v
        for k, v in document.items()
        if k not in {"document_id", "item_key", "kind"}
    }
    pin = result.get("artifact_ref")
    if pin is not None and payload.subject.kind == "raw":
        result["artifact_ref"] = {
            "schema_version": "narrative-ref/1",
            "artifact_version_id": pin["artifact_version_id"],
            "artifact_sha256": pin["content_sha256"],
            "byte_size": pin["byte_size"],
            "source_ref": payload.source_ref.to_dict(),
        }
    return {"item_key": payload.item_key, "kind": payload.subject.kind, **result}


def _final_documents(
    request,
    binding,
    store,
    runs,
    artifacts,
    *,
    read_only=False,
    job_ids=None,
    reader=None,
    normalization=None,
    projection_loader: ProjectionLoader | None = None,
):
    documents = []
    reservations = {
        item.attempt_id: item for item in runs.reservations_for_run(request.run_id)
    }
    all_jobs = store.list_jobs(
        job_ids=job_ids, event_ids=tuple(event.event_id for event in binding.events)
    )
    facts = {
        item.get("item_key", item.get("document_id")): item
        for item in binding.source_facts
    }
    for event in binding.events:
        payload = SourceRevisionEventPayload.from_dict(json.loads(event.payload_json))
        ref = payload.source_ref
        key = payload.item_key
        projected = payload.subject.kind == "official_json"
        manifest = binding.generation_manifests.get(key)
        if manifest is not None and manifest.get("execution_versions", {}).get("selector") == "0.9.0":
            manifest = runs.final_generations(request.run_id).get(key, manifest)
        pin = binding.reused_artifact_pins.get(key)
        if pin is not None:
            if payload.subject.kind == "raw" and manifest is not None:
                version, _ = artifacts.read_exact(
                    artifact_version_id=pin["artifact_version_id"],
                    document_id=ref.document_id,
                    source_id=ref.source_id,
                    source_sha256=ref.content_sha256,
                    expected_sha256=pin["content_sha256"],
                    expected_size=pin["byte_size"],
                )
                _validate_published_generation(manifest, version)
            already_verified = (
                manifest is not None
                and manifest.get("execution_versions", {}).get("selector") == "0.9.0"
                and key in binding.verified_reuse_keys
            )
            if not already_verified and reader is None:
                raise BatchResumeError("BATCH_REUSE_ARTIFACT_INVALID")
            valid = already_verified or (
                _read_projected_pin(
                    artifacts,
                    reader,
                    payload,
                    pin,
                    manifest,
                    projection_loader=projection_loader,
                )
                if projected
                else read_reuse_pin(
                    artifacts,
                    reader,
                    payload,
                    pin,
                    facts[key],
                    manifest,
                    normalization=normalization,
                )
            )
            if not valid:
                raise BatchResumeError("BATCH_REUSE_ARTIFACT_INVALID")
            documents.append(
                _item_result(
                    request,
                    payload,
                    {
                        "document_id": key,
                        "status": "completed",
                        "artifact_ref": pin,
                        "errors": [],
                        "generation_status": "reused",
                    },
                )
            )
            continue
        jobs = tuple(
            job for job in all_jobs if job.created_from_event_id == event.event_id
        )
        verify = next(job for job in jobs if job.job_type == "source.narrative_verify")
        effect_ids = store.effect_ids_for_jobs(
            (verify.job_id,), effect_type=EFFECT_TYPE
        )
        artifact_ref = None
        accounting_errors = []
        document_status = verify.status.value
        if verify.status is JobStatus.SUCCEEDED and effect_ids:
            try:
                version = artifacts.visible_version_for_effect(effect_ids[0])
                _validate_published_generation(manifest, version)
                if projected:
                    if manifest is None:
                        raise BatchResumeError("BATCH_FROZEN_BINDING_INVALID")
                    digest = generation_sha256(manifest)
                    artifacts.read_current_subject(
                        artifact_version_id=version.artifact_version_id,
                        subject=payload.subject,
                        generation_sha256=digest,
                        expected_sha256=version.content_sha256,
                        expected_size=version.byte_size,
                    )
                    artifact_ref = {
                        "schema_version": "narrative-ref/2",
                        "artifact_version_id": version.artifact_version_id,
                        "artifact_sha256": version.content_sha256,
                        "byte_size": version.byte_size,
                        "subject_binding": payload.subject.to_dict(),
                        "generation_sha256": digest,
                    }
                    if read_only and (
                        reader is None
                        or not _read_projected_pin(
                            artifacts,
                            reader,
                            payload,
                            artifact_ref,
                            manifest,
                            projection_loader=projection_loader,
                        )
                    ):
                        raise BatchResumeError("BATCH_REUSE_ARTIFACT_INVALID")
                else:
                    artifacts.read_exact(
                        artifact_version_id=version.artifact_version_id,
                        document_id=ref.document_id,
                        source_id=ref.source_id,
                        source_sha256=ref.content_sha256,
                        expected_sha256=version.content_sha256,
                        expected_size=version.byte_size,
                    )
                    artifact_ref = {
                        "artifact_version_id": version.artifact_version_id,
                        "content_sha256": version.content_sha256,
                        "byte_size": version.byte_size,
                        "document_id": ref.document_id,
                        "source_id": ref.source_id,
                        "source_sha256": ref.content_sha256,
                    }
                    if (read_only and manifest is not None
                            and manifest.get("execution_versions", {}).get("selector") == "0.9.0"
                            and (reader is None or not read_reuse_pin(
                                artifacts, reader, payload, artifact_ref, facts[key],
                                manifest, normalization=normalization))):
                        raise BatchResumeError("BATCH_REUSE_ARTIFACT_INVALID")
                document_status = "completed"
                if not read_only:
                    summary = next(
                        job
                        for job in jobs
                        if job.job_type == "source.narrative_summarize"
                    )
                    final_pin = FinalArtifactPin(
                        version.effect_id,
                        version.artifact_version_id,
                        version.content_sha256,
                        version.byte_size,
                        ref.document_id,
                        ref.source_id,
                        ref.content_sha256,
                        **(
                            {
                                "subject_binding": payload.subject,
                                "generation_sha256": digest,
                            }
                            if projected
                            else {}
                        ),
                    )
                    runs.settle_published_summary_output(
                        run_id=request.run_id, summary_job_id=summary.job_id,
                        verify_job_id=verify.job_id, final_artifact=final_pin,
                        settled_at=_now(),
                    )
                    compact_terminal_narrative_jobs(
                        store,
                        artifacts,
                        job_ids=tuple(job.job_id for job in jobs),
                        final_artifact=final_pin,
                        compacted_at=_now(),
                        projection_loader=projection_loader if projected else None,
                    )
            except NarrativeArtifactNotVisibleError:
                document_status = "activation_pending"
            except FinalOutputOwnerUnresolved:
                # The published artifact stays readable. Do not invent an
                # output owner or overwrite a historical failed receipt.
                document_status = "output_accounting_unresolved"
                accounting_errors.append("LEGACY_FINAL_OUTPUT_OWNER_UNRESOLVED")
        document = {
            "document_id": key,
            "status": document_status,
            "artifact_ref": artifact_ref,
            "errors": [job.last_error_code for job in jobs if job.last_error_code] + accounting_errors,
        }
        summary_job = next(
            job for job in jobs if job.job_type == "source.narrative_summarize"
        )
        observations = _attempt_model_diagnostics(store, reservations, summary_job)
        if observations:
            document["model_diagnostics"] = observations
        documents.append(_item_result(request, payload, document))
    return documents


__all__ = ["BatchEvents", "BatchStorageBudget", "StorageSnapshot", "build_batch_events", "run_batch"]
