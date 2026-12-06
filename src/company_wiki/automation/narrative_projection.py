"""Durable publication and pathless reading of verified narrative bundles."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
import json
import logging
import sqlite3
import uuid

from company_wiki import runtime_feedback
from company_wiki.diagnostic_logging import log_exception
from company_wiki.id_scope import normalize_id_scope
from company_wiki.narrative_subject import NarrativeSubject, publication_target

from company_wiki.source_catalog.lock import (
    CatalogOperationLockedError,
)
from company_wiki.source_catalog.narrative_artifact_store import (
    NarrativeArtifactDraft,
    NarrativeArtifactError,
    NarrativeArtifactStore,
    NarrativeSourceNotCurrentError,
)

from company_wiki.source_catalog.narrative_bundle_reader import (
    NarrativeArtifactRead,
    NarrativeBundleReader,
    NarrativeProjectionError,
    replay_projected_bundle,
    validate_projection_manifest,
)

from .migrations import AutomationMigrationError
from .models import (
    Effect,
    EffectStatus,
    HandlerOutcome,
    RuntimeState,
    canonical_json,
    canonical_json_hash,
    make_effect_key,
    require_utc_timestamp,
)
from .narrative_contracts import NarrativeBundle, NarrativeContractError
from .narrative_generation_binding import paid_reuse_scope_sha256
from .narrative_batch_ports import BatchNarrativeRunStore
from .narrative_run_store import NarrativeRunError, NarrativeRunStore, StorageBudgetExceeded
from .narrative_verify import EFFECT_TYPE
from company_wiki.source_catalog.narrative_official_json import VerifiedProjectionView
from .store import (
    AutomationStoreError,
    IntegrityViolationError,
    LeaseLostError,
    RecordNotFoundError,
)
from .store_port import AutomationStorePort

_logger = logging.getLogger(__name__)


MAX_OUTBOX_ATTEMPTS = 5
OUTBOX_LEASE_SECONDS = 120
RETRY_MAX_SECONDS = 300


@dataclass(frozen=True)
class NarrativeProjectionReceipt:
    effect_id: str | None
    status: str
    artifact_version_id: str | None = None


class NarrativeEffectDispatcher:
    """Dispatch only narrative bundle effects; the general outbox stays untouched."""

    def __init__(
        self,
        automation: AutomationStorePort,
        artifacts: NarrativeArtifactStore,
        *,
        allowed_job_ids: tuple[str, ...] | None = None,
        generation_manifests: dict | None = None,
        projection_loader: Callable[[NarrativeSubject], VerifiedProjectionView] | None = None,
        runs: BatchNarrativeRunStore | None = None,
    ) -> None:
        self._allowed_job_ids = normalize_id_scope(allowed_job_ids, name="allowed_job_ids")
        self._generation_manifests = generation_manifests or {}
        self._projection_loader = projection_loader
        self._automation = automation
        self._artifacts = artifacts
        self._runs = runs

    def dispatch_next(
        self,
        *,
        worker_id: str,
        now: str,
        lease_until: str,
        expected_generation: int,
    ) -> NarrativeProjectionReceipt:
        require_utc_timestamp(now)
        require_utc_timestamp(lease_until)
        if self._allowed_job_ids == ():
            return NarrativeProjectionReceipt(None, "empty")
        lease = self._automation.claim_next_outbox(
            worker_id=worker_id,
            lease_token=f"narrative-outbox-{uuid.uuid4().hex}",
            now=now,
            lease_until=lease_until,
            expected_generation=expected_generation,
            allowed_effect_types=(EFFECT_TYPE,),
            allowed_job_ids=self._allowed_job_ids,
        )
        if lease is None:
            return NarrativeProjectionReceipt(None, "empty")

        try:
            effect, bundle, payload = self._prepare_effect(lease.effect_id)
            manifest = self._publication_manifest(effect, bundle)
            draft = self._draft(effect, bundle, generation_manifest=manifest)
            if manifest is not None:
                metadata = json.loads(draft.metadata_json)
                metadata.update(generation_manifest=manifest,
                                generation_sha256=canonical_json_hash(manifest))
                if "selection_generation" in manifest:
                    base = {key: value for key, value in manifest.items()
                            if key not in {"selection_generation", "reading_dependencies"}}
                    metadata["base_generation_sha256"] = canonical_json_hash(base)
                paid_reuse = self._paid_reuse_proof(effect, bundle, manifest)
                if paid_reuse is not None:
                    metadata["paid_model_reuse"] = paid_reuse
                draft = replace(draft, metadata_json=canonical_json(metadata))
            version = self._artifacts.prepare(draft, payload)
        except StorageBudgetExceeded as exc:
            self._retry_or_fail(lease, now=now, permanent=False, error=exc)
            raise
        except (
            IntegrityViolationError,
            NarrativeArtifactError,
            NarrativeContractError,
            NarrativeProjectionError,
            RecordNotFoundError,
            TypeError,
            ValueError,
        ) as exc:
            return self._retry_or_fail(lease, now=now, permanent=True, error=exc)
        except (OSError, sqlite3.Error, AutomationStoreError) as exc:
            return self._retry_or_fail(lease, now=now, permanent=False, error=exc)

        try:
            self._automation.ack_outbox(
                outbox_id=lease.outbox_id,
                lease_token=lease.lease_token,
                runtime_generation=lease.runtime_generation,
                verified_at=now,
                actual_after_hash=version.content_sha256,
            )
        except Exception as exc:
            _logger.debug("narrative projection verification failed; checking stored effect", exc_info=True)
            current = self._automation.get_effect(effect.effect_id)
            if (
                current is not None
                and current.status is EffectStatus.VERIFIED
                and current.actual_after_hash == version.content_sha256
            ):
                return NarrativeProjectionReceipt(
                    effect.effect_id, "activation_pending", version.artifact_version_id
                )
            return self._retry_or_fail(
                lease, now=now, permanent=False, error=exc
            )

        try:
            # Pause/enable uses this same catalog operation lock. If pause wins
            # after AUTO ACK, keep the prepared object invisible until a later
            # enabled generation reconciles it. If publication wins, pause cannot
            # cross the visibility transaction.
            with self._artifacts.operation_lock(operation="narrative-bundle-activate"):
                gate = self._automation.read_runtime_gate()
                if (
                    gate.desired_state is not RuntimeState.ENABLED
                    or gate.control_generation != lease.runtime_generation
                ):
                    return NarrativeProjectionReceipt(
                        effect.effect_id,
                        "activation_pending",
                        version.artifact_version_id,
                    )
                verified = self._automation.get_effect(effect.effect_id)
                if (
                    verified is None
                    or verified.status is not EffectStatus.VERIFIED
                    or verified.actual_after_hash != version.content_sha256
                ):
                    return NarrativeProjectionReceipt(
                        effect.effect_id,
                        "activation_pending",
                        version.artifact_version_id,
                    )
                # Prepared bytes are invisible. ACK is only an internal durable
                # state transition; one fresh source export at visibility is enough.
                replay_projected_bundle(bundle, self._projection_loader)
                visible = self._artifacts.activate(
                    effect.effect_id,
                    verified_after_hash=version.content_sha256,
                    activated_at=now,
                )
        except (
            AutomationStoreError,
            CatalogOperationLockedError,
            NarrativeArtifactError,
            ValueError,
            RuntimeError,
            OSError,
            sqlite3.Error,
        ) as exc:
            # AUTO ACK is durable. A later enabled reconciliation completes this
            # short second-store transition without claiming or replaying effects.
            runtime_feedback.record(
                "narrative-projection/activate", "activation_pending",
                reason="projection_activation_failed", error=exc,
                item=effect.effect_id, expected=isinstance(exc, CatalogOperationLockedError),
                include_error_messages=False, explains_invocation=False,
            )
            return NarrativeProjectionReceipt(
                effect.effect_id, "activation_pending", version.artifact_version_id
            )
        return NarrativeProjectionReceipt(
            effect.effect_id, "visible", visible.artifact_version_id
        )

    def reconcile_prepared(
        self, *, activated_at: str, limit: int = 100
    ) -> tuple[str, ...]:
        require_utc_timestamp(activated_at)
        if type(limit) is not int or limit < 1:
            raise ValueError("limit must be a positive integer")
        if self._allowed_job_ids == ():
            return ()
        effect_ids = None
        if self._allowed_job_ids is not None:
            effect_ids = self._automation.effect_ids_for_jobs(
                self._allowed_job_ids, effect_type=EFFECT_TYPE,
            )
            if not effect_ids:
                return ()
        activated: list[str] = []
        for artifact in self._artifacts.prepared_effects(
            limit=limit, allowed_effect_ids=effect_ids,
        ):
            try:
                with self._artifacts.operation_lock(operation="narrative-bundle-reconcile"):
                    gate = self._automation.read_runtime_gate()
                    if gate.desired_state is not RuntimeState.ENABLED:
                        continue
                    effect = self._automation.get_effect(artifact.effect_id)
                    if (
                        effect is None
                        or (self._allowed_job_ids is not None and effect.job_id not in self._allowed_job_ids)
                        or effect.status is not EffectStatus.VERIFIED
                        or effect.actual_after_hash != artifact.content_sha256
                    ):
                        continue
                    metadata = json.loads(artifact.metadata_json)
                    if isinstance(metadata.get("subject_binding"), Mapping) and metadata["subject_binding"].get("kind") == "official_json":
                        result = self._automation.result_for_effect(artifact.effect_id)
                        bundle = NarrativeBundle.from_dict(result.to_dict()["result"])
                        _, generation_sha = validate_projection_manifest(bundle, metadata.get("generation_manifest"))
                        if (metadata.get("subject_binding") != bundle.subject.to_dict()
                                or metadata.get("generation_sha256") != generation_sha
                                or effect.target != publication_target(bundle.subject, generation_sha)
                                or canonical_json_hash(bundle.to_dict()) != artifact.content_sha256):
                            raise NarrativeProjectionError("prepared projection differs from acknowledged bundle")
                        replay_projected_bundle(bundle, self._projection_loader)
                    self._artifacts.activate(
                        artifact.effect_id,
                        verified_after_hash=effect.actual_after_hash,
                        activated_at=activated_at,
                    )
            except (CatalogOperationLockedError, NarrativeSourceNotCurrentError,
                    NarrativeArtifactError, ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
                log_exception(
                    _logger, logging.ERROR,
                    f"Skipped narrative artifact activation for effect_id={artifact.effect_id}", exc,
                )
                continue
            activated.append(artifact.effect_id)
        return tuple(activated)

    def _prepare_effect(
        self, effect_id: str
    ) -> tuple[Effect, NarrativeBundle, bytes]:
        effect = self._automation.get_effect(effect_id)
        if effect is None:
            raise RecordNotFoundError(f"effect {effect_id!r} not found")
        if effect.effect_type != EFFECT_TYPE:
            raise NarrativeProjectionError("outbox effect type is not narrative bundle")
        if effect.status not in {EffectStatus.PLANNED, EffectStatus.PENDING}:
            raise NarrativeProjectionError("outbox effect is not pending publication")
        result = self._automation.result_for_effect(effect_id)
        if result.outcome is not HandlerOutcome.SUCCEEDED or len(result.effects) != 1:
            raise NarrativeProjectionError("effect has no unique successful handler result")
        if result.effects[0] != effect:
            raise NarrativeProjectionError("handler result emitted a different effect")
        bundle = NarrativeBundle.from_dict(result.to_dict()["result"])
        bundle_hash = canonical_json_hash(bundle.to_dict())
        generation_sha = None
        if bundle.subject.kind == "official_json":
            _, generation_sha = validate_projection_manifest(bundle, self._publication_manifest(effect, bundle))
        expected_target = publication_target(bundle.subject, generation_sha)
        if (
            effect.target != expected_target
            or effect.intended_after_hash != bundle_hash
        ):
            raise NarrativeProjectionError("effect hash or target differs from bundle")
        payload = canonical_json(bundle.to_dict()).encode("utf-8")
        if not payload or canonical_json_hash(bundle.to_dict()) != effect.intended_after_hash:
            raise NarrativeProjectionError("bundle bytes do not match intended effect hash")
        return effect, bundle, payload

    def _run_store(self) -> BatchNarrativeRunStore:
        if self._runs is not None:
            return self._runs
        return NarrativeRunStore(self._automation.db_path)

    def _publication_manifest(self, effect: Effect, bundle: NarrativeBundle) -> dict | None:
        if bundle.versions.selector == "0.9.0":
            manifest = self._run_store().final_generation_for_job(effect.job_id)
            if manifest is None:
                raise NarrativeProjectionError("publication selection generation is not frozen")
            return manifest
        return self._generation_manifests.get(bundle.item_key)

    def _paid_reuse_proof(self, effect: Effect, bundle: NarrativeBundle, manifest: dict) -> dict | None:
        model = bundle.summary.model
        scope = paid_reuse_scope_sha256(manifest)
        if scope is None or model is None or bundle.summary.status != "completed":
            return None
        try:
            request_digest = self._run_store().published_model_request_sha256(
                effect.job_id, model.response_sha256,
            )
        except (NarrativeRunError, ValueError, OSError, sqlite3.Error, AutomationMigrationError) as exc:
            # Optional cache evidence must not prevent publication of a verified result.
            runtime_feedback.record_optional_failure("PAID_REUSE_PROOF_UNAVAILABLE", exc)
            return None
        if request_digest is None:
            return None
        return {
            "scope_sha256": scope,
            "request_sha256": request_digest,
            "response_sha256": model.response_sha256,
            "effect_id": effect.effect_id,
        }

    @staticmethod
    def _draft(effect: Effect, bundle: NarrativeBundle, *,
               generation_manifest: dict | None = None) -> NarrativeArtifactDraft:
        producer_name = "company_wiki.narrative_bundle"
        producer_version = bundle.versions.bundle_producer
        artifact_role = "narrative_bundle"
        if bundle.subject.kind == "official_json":
            manifest, generation_sha = validate_projection_manifest(bundle, generation_manifest)
            anchor = bundle.subject.anchor_ref
            metadata = {"bundle_schema": bundle.schema_version, "summary_status": bundle.summary.status,
                        "subject_binding": bundle.subject.to_dict(), "generation_manifest": manifest,
                        "generation_sha256": generation_sha}
            work_key = canonical_json_hash({"schema_version": "narrative-work-key/3.0",
                "subject_binding": bundle.subject.to_dict(), "generation_sha256": generation_sha,
                "artifact_role": artifact_role, "producer_name": producer_name,
                "producer_version": producer_version, "publication_effect_key": effect.effect_key})
            return NarrativeArtifactDraft(effect_id=effect.effect_id, work_key=work_key,
                document_id=anchor["document_id"], source_id=anchor["source_id"],
                source_sha256=anchor["content_sha256"], producer_name=producer_name,
                producer_version=producer_version, policy_sha256=generation_sha,
                selection_status=bundle.selection.status, quality_status=bundle.quality_status,
                metadata_json=canonical_json(metadata), created_at=effect.created_at,
                artifact_role=artifact_role)
        raw_policy_sha256 = bundle.expected_read_policy_sha256
        if raw_policy_sha256 is None:
            raise NarrativeProjectionError("raw narrative bundle has no read policy SHA")
        # Previously emitted outbox effects can finish their immutable prepared
        # versions. New effects bind a verification job and use a scoped key.
        legacy = effect.effect_key == make_effect_key(
            effect.effect_type, effect.target, canonical_json_hash(bundle.to_dict()),
            producer_version,
        )
        identity = {
                "schema_version": "narrative-work-key/1.0" if legacy else "narrative-work-key/2.0",
                "document_id": bundle.source_ref.document_id,
                "source_id": bundle.source_ref.source_id,
                "source_sha256": bundle.source_ref.content_sha256,
                "artifact_role": artifact_role,
                "producer_name": producer_name,
                "producer_version": producer_version,
                "policy_sha256": raw_policy_sha256,
            }
        if not legacy:
            identity["publication_effect_key"] = effect.effect_key
        work_key = canonical_json_hash(identity)
        return NarrativeArtifactDraft(
            effect_id=effect.effect_id,
            work_key=work_key,
            document_id=bundle.source_ref.document_id,
            source_id=bundle.source_ref.source_id,
            source_sha256=bundle.source_ref.content_sha256,
            producer_name=producer_name,
            producer_version=producer_version,
            policy_sha256=raw_policy_sha256,
            selection_status=bundle.selection.status,
            quality_status=bundle.quality_status,
            metadata_json=canonical_json(
                {
                    "bundle_schema": bundle.schema_version,
                    "summary_status": bundle.summary.status,
                }
            ),
            created_at=effect.created_at,
            artifact_role=artifact_role,
        )

    def _retry_or_fail(
        self,
        lease,
        *,
        now: str,
        permanent: bool,
        error: Exception,
    ) -> NarrativeProjectionReceipt:
        budget = 1 if permanent else MAX_OUTBOX_ATTEMPTS
        retry_at = self._retry_at(now, lease.attempt_count)
        try:
            outcome = self._automation.retry_outbox(
                outbox_id=lease.outbox_id,
                lease_token=lease.lease_token,
                runtime_generation=lease.runtime_generation,
                now=now,
                not_before=retry_at,
                error=f"NARRATIVE_PROJECTION_{type(error).__name__}",
                max_attempts=budget,
            )
        except LeaseLostError:
            return NarrativeProjectionReceipt(lease.effect_id, "lease_lost")
        status = "failed" if outcome["status"] == "failed" else "retry_scheduled"
        return NarrativeProjectionReceipt(lease.effect_id, status)

    @staticmethod
    def _retry_at(now: str, attempt_count: int) -> str:
        seconds = min(2 ** min(attempt_count, 8), RETRY_MAX_SECONDS)
        instant = datetime.fromisoformat(now.replace("Z", "+00:00")) + timedelta(
            seconds=seconds
        )
        return instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


__all__ = [
    "NarrativeArtifactRead",
    "NarrativeBundleReader",
    "NarrativeEffectDispatcher",
    "NarrativeProjectionError",
    "NarrativeProjectionReceipt",
]
