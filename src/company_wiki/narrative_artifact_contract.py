"""Value and failure contracts for recorded narrative artifacts."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re

from company_wiki.document_model import NARRATIVE_BUNDLE_ROLE, NARRATIVE_READ_RESULT_ROLE
from company_wiki.narrative_subject import NarrativeSubject


_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
#: The bundle is the narrative product: a selection plus its summary.  A read
#: result is the local reading tier: a selection without any model summary.
#: They are different products in different tables and never shadow each other.
_ARTIFACT_ROLES = frozenset({NARRATIVE_BUNDLE_ROLE, NARRATIVE_READ_RESULT_ROLE})
_SELECTION_STATUSES = frozenset(
    {"selected", "partial", "skipped_no_narrative", "needs_review", "blocked"}
)
_QUALITY_STATUSES = frozenset(
    {"verified", "needs_review", "skipped_no_narrative"}
)


class NarrativeArtifactError(ValueError):
    """Base error for narrative artifact persistence."""


class NarrativeArtifactConflictError(NarrativeArtifactError):
    """A durable work/effect identity is already bound to different content."""


class NarrativeObjectIntegrityError(NarrativeArtifactError):
    """An object key or stored object does not match its content hash."""


class NarrativeSourceNotCurrentError(NarrativeArtifactError):
    """The requested source is not the document's current active primary."""


class NarrativeArtifactNotVisibleError(NarrativeArtifactError):
    """No visible artifact version is available for the exact source identity."""


@dataclass(frozen=True)
class NarrativeArtifactDraft:
    effect_id: str
    work_key: str
    document_id: str
    source_id: str
    source_sha256: str
    producer_name: str
    producer_version: str
    policy_sha256: str
    selection_status: str
    quality_status: str
    metadata_json: str
    created_at: str
    artifact_role: str = NARRATIVE_BUNDLE_ROLE

    def __post_init__(self) -> None:
        if self.artifact_role not in _ARTIFACT_ROLES:
            raise ValueError("artifact_role must be a known narrative artifact role")
        for name in (
            "effect_id", "document_id", "source_id", "producer_name",
            "producer_version", "created_at",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value or value != value.strip():
                raise ValueError(f"{name} must be non-empty trimmed text")
        if not _SHA256.fullmatch(self.work_key):
            raise ValueError("work_key must be lowercase SHA-256")
        if not _SHA256.fullmatch(self.source_sha256):
            raise ValueError("source_sha256 must be lowercase SHA-256")
        if not _SHA256.fullmatch(self.policy_sha256):
            raise ValueError("policy_sha256 must be lowercase SHA-256")
        if self.selection_status not in _SELECTION_STATUSES:
            raise ValueError("selection_status is invalid")
        if self.quality_status not in _QUALITY_STATUSES:
            raise ValueError("quality_status is invalid")
        try:
            metadata = json.loads(self.metadata_json)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError("metadata_json must be valid JSON") from exc
        if not isinstance(metadata, dict):
            raise ValueError("metadata_json must encode an object")


def artifact_metadata_binding(metadata_json: str) -> tuple[NarrativeSubject | None, object]:
    try:
        metadata = json.loads(metadata_json)
        if not isinstance(metadata, dict):
            raise ValueError("artifact metadata is not an object")
        binding = metadata.get("subject_binding")
        subject = None if binding is None else NarrativeSubject.from_dict(binding)
        generation = metadata.get("generation_sha256")
        if subject is not None and subject.kind == "official_json":
            require_generation_sha(generation)
    except (TypeError, ValueError, RecursionError) as exc:
        raise NarrativeArtifactConflictError("artifact subject binding is inconsistent") from exc
    return subject, generation


def require_generation_sha(value: object) -> None:
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise ValueError("generation SHA must be lowercase SHA-256")


__all__ = [
    "NarrativeArtifactConflictError",
    "NarrativeArtifactDraft",
    "NarrativeArtifactError",
    "NarrativeArtifactNotVisibleError",
    "NarrativeObjectIntegrityError",
    "NarrativeSourceNotCurrentError",
    "artifact_metadata_binding",
    "require_generation_sha",
]
