"""Reprove a published paid reading after model software implementation drift."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
import json
from pathlib import Path
import re
import sqlite3

from company_wiki import runtime_feedback

from .migrations import AutomationMigrationError
from .models import require_sha256
from .narrative_run_binding import NarrativeRunError
from .narrative_contracts import NarrativeContractError
from .narrative_generation import (
    discovered_cache_read,
    invalid_cache_candidate,
    reading_candidate_manifest,
    verify_reading_bundle_generation,
)
from .narrative_generation_binding import generation_sha256, paid_reuse_scope_sha256
from .narrative_http_model import NarrativeHTTPModel, metered_request_sha256
from .narrative_model import ModelResponseError
from .narrative_model_runtime import build_model_request
from .narrative_run_reader import NarrativeRunReader


@dataclass(frozen=True)
class GenerationOwner:
    database: Path
    run_id: str

    @classmethod
    def from_pointer(cls, path: Path) -> GenerationOwner:
        owner = json.loads(path.read_text(encoding="utf-8"))
        if (
            not isinstance(owner, dict)
            or set(owner) != {"schema_version", "automation_db", "run_id"}
            or owner["schema_version"] != "narrative-generation-recovery/1"
            or not isinstance(owner["run_id"], str)
            or not owner["run_id"].strip()
        ):
            raise ValueError("invalid recovery pointer")
        return cls(Path(owner["automation_db"]), owner["run_id"])


@dataclass(frozen=True)
class PaidGenerationMatch:
    pointer: Path
    owner: GenerationOwner
    base_generation: dict
    request_sha256: str


_OWNER_READ_ERRORS = (OSError, sqlite3.Error, KeyError, TypeError, ValueError,
                      NarrativeRunError, AutomationMigrationError)
_LEGACY_POINTER = re.compile(r"[0-9a-f]{64}[.]json")


def legacy_generation_owners(
    directory: Path, manifests: dict, *, checkpoint: Callable[[], None],
) -> dict[str, list[Path]]:
    """Adopt accessible v1 owners via their own frozen source, never by filename alone."""
    interested = {item: scope for item, manifest in manifests.items()
                  if (scope := paid_reuse_scope_sha256(manifest)) is not None}
    if not interested:
        return {}
    current = {generation_sha256(manifest) + ".json" for manifest in manifests.values()}

    @cache
    def frozen_run(owner: GenerationOwner):
        if not owner.database.is_file():
            raise FileNotFoundError("original AUTO database is unavailable")
        with NarrativeRunReader.open(owner.database) as reader:
            run = reader.get_run(owner.run_id)
            if run is None:
                raise ValueError("original AUTO run is unavailable")
            return run

    matches: dict[str, list[Path]] = {}
    for path in directory.glob("*.json"):
        checkpoint()
        if path.name in current or _LEGACY_POINTER.fullmatch(path.name) is None:
            continue
        try:
            run = frozen_run(GenerationOwner.from_pointer(path))
            for item_key, scope in interested.items():
                original = NarrativeRunReader.bound_item_generation(run, item_key)
                if (
                    original is not None
                    and generation_sha256(original) == path.stem
                    and paid_reuse_scope_sha256(original) == scope
                ):
                    matches.setdefault(item_key, []).append(path)
        except FileNotFoundError as exc:
            # A concurrently released locator is normal. A retained locator
            # without its original AUTO needs investigation but cannot define
            # the scope for unrelated sources.
            if path.is_file():
                runtime_feedback.record_optional_failure("LEGACY_PAID_OWNER_UNPROVEN", exc)
        except _OWNER_READ_ERRORS as exc:
            runtime_feedback.record_optional_failure("LEGACY_PAID_OWNER_UNPROVEN", exc)
    return matches


def matching_legacy_owner(
    path: Path, item_key: str, manifest: dict, request_sha256: str,
) -> PaidGenerationMatch | None:
    """Under the owner locks, bind the old address and its actual request again."""
    try:
        owner = GenerationOwner.from_pointer(path)
        with NarrativeRunReader.open(owner.database) as reader:
            run = reader.get_run(owner.run_id)
            if run is None:
                raise ValueError("original AUTO run is unavailable")
            original = reader.bound_item_generation(run, item_key)
            if (original is None or generation_sha256(original) != path.stem
                    or paid_reuse_scope_sha256(original) != paid_reuse_scope_sha256(manifest)):
                return None
            if reader.has_metered_request(run_id=owner.run_id, item_key=item_key,
                                          request_sha256=request_sha256):
                return PaidGenerationMatch(path, owner, original, request_sha256)
    except _OWNER_READ_ERRORS as exc:
        if path.is_file():
            runtime_feedback.record_optional_failure("LEGACY_PAID_OWNER_UNPROVEN", exc)
    return None


def selected_metered_request_sha256(selected, manifest, model_options):
    """Render with the same owner and verify exact outbound and citation identities."""
    try:
        request = build_model_request(
            selected, reading_projection_version=manifest["reading_model_projection"],
        )
        model = NarrativeHTTPModel(**model_options)
        return metered_request_sha256(request, model.encode_wire(request))
    except (NarrativeContractError, ModelResponseError, KeyError, TypeError, ValueError) as exc:
        invalid_cache_candidate(exc)
        return None


def find_paid_reading_reuse(artifacts, subject, manifest, *, reselect, request_digest, read):
    """Return the verified original pin and base without buying another response.

    The lookup scope ignores model code checksums. Authorization to reuse an
    artifact instead comes from the current selection, exact newly rendered
    wire/citation binding, original publisher evidence and public cold read.
    """
    scope = paid_reuse_scope_sha256(manifest)
    if scope is None or not artifacts.has_visible_paid_reuse_scope(subject=subject, scope_sha256=scope):
        return None
    digest = request_digest()
    if digest is None:
        return None
    versions = artifacts.visible_paid_reuse_candidates(
        subject=subject, scope_sha256=scope, request_sha256=digest,
    )
    for version in versions:
        try:
            metadata = json.loads(version.metadata_json)
            published = metadata["generation_manifest"]
            base = {key: value for key, value in published.items()
                    if key not in {"selection_generation", "reading_dependencies"}}
            if base == manifest:
                continue  # Already considered by the strict-generation reader.
            effective = reading_candidate_manifest(version, base)
            proof = metadata["paid_model_reuse"]
            response_sha256 = proof["response_sha256"]
            require_sha256(response_sha256, field_name="response_sha256")
            if (
                paid_reuse_scope_sha256(base) != scope
                or proof["scope_sha256"] != scope
                or proof["request_sha256"] != digest
                or proof["effect_id"] != version.effect_id
            ):
                raise ValueError("BATCH_REUSE_PAID_ORIGIN_MISMATCH")
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            invalid_cache_candidate(exc)
            continue
        selected = reselect()
        try:
            verify_reading_bundle_generation(selected, effective)
        except ValueError as exc:
            invalid_cache_candidate(exc)
            continue
        if pin := discovered_cache_read(lambda: read(version, effective, response_sha256)):
            return pin, base
    return None

def find_local_auto_publication(artifacts, subject, manifest, *, runs, reselect, request_digest, read):
    """Recover a historical effect using only the AUTO already selected for this batch."""
    scope = paid_reuse_scope_sha256(manifest)
    if runs is None or scope is None:
        return None
    try:
        publications = runs.verified_model_publications(subject.item_key)
    except _OWNER_READ_ERRORS as exc:
        runtime_feedback.record_optional_failure("LEGACY_PAID_PUBLICATION_UNPROVEN", exc)
        return None
    if not publications or (digest := request_digest()) is None:
        return None
    for receipt in publications:
        try:
            require_sha256(receipt.request_sha256, field_name="request_sha256")
            if receipt.request_sha256 != digest:
                continue
            run = runs.get_run(receipt.run_id)
            if run is None:
                raise ValueError("original AUTO publication has no matching run")
            base = runs.bound_item_generation(run, subject.item_key)
            if base is None or paid_reuse_scope_sha256(base) != scope:
                continue
            version, effective = _verified_publication_material(artifacts, receipt, base, reselect)
        except _OWNER_READ_ERRORS as exc:
            runtime_feedback.record_optional_failure("LEGACY_PAID_PUBLICATION_UNPROVEN", exc)
            continue
        if pin := discovered_cache_read(lambda: read(version, effective, receipt.response_sha256)):
            return pin, base
    return None


def _verified_publication_material(artifacts, receipt, base, reselect):
    version = artifacts.visible_version_for_effect(receipt.effect_id)
    if version.content_sha256 != receipt.artifact_sha256:
        raise ValueError("BATCH_REUSE_PAID_ORIGIN_MISMATCH")
    require_sha256(receipt.response_sha256, field_name="response_sha256")
    effective = reading_candidate_manifest(version, base)
    verify_reading_bundle_generation(reselect(), effective)
    return version, effective


def find_legacy_publication(artifacts, subject, *, matches, reselect, read):
    """Recover an artifact from the original ledger's verified effect and response."""
    for match in matches:
        base = match.base_generation
        try:
            with NarrativeRunReader.open(match.owner.database) as reader:
                publications = reader.model_publications(
                    run_id=match.owner.run_id, item_key=subject.item_key, request_sha256=match.request_sha256,
                )
        except _OWNER_READ_ERRORS as exc:
            runtime_feedback.record_optional_failure("LEGACY_PAID_PUBLICATION_UNPROVEN", exc)
            continue
        for receipt in publications:
            try:
                version, effective = _verified_publication_material(artifacts, receipt, base, reselect)
            except _OWNER_READ_ERRORS as exc:
                runtime_feedback.record_optional_failure("LEGACY_PAID_PUBLICATION_UNPROVEN", exc)
                continue
            # The public reader still owns real source failures. Only an
            # invalid derived cache candidate may be discarded here.
            if pin := discovered_cache_read(lambda: read(version, effective, receipt.response_sha256)):
                return pin, base
    return None
