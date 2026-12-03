"""Prepare source-owned batch work without opening the runtime or its storage."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import time
from typing import Any, Protocol, TYPE_CHECKING, cast

from company_wiki.document_model import narrative_language_family
from company_wiki.document_normalization import HTML_MIME_TYPES, html_content_type
from company_wiki.narrative_subject import NarrativeSubjectRef
from company_wiki.source_catalog.narrative_carriers import source_class_for
from company_wiki.source_catalog.narrative_contracts import SourceRevisionEventPayload
from company_wiki.source_catalog.narrative_language import detect_narrative_language
from company_wiki.source_contract import SourceReadError, SourceRef

from .models import Event, canonical_json, canonical_json_hash
from .narrative_source_guard import (
    NarrativeSourceGuardError,
    NarrativeSourceReader,
    validate_opened_source,
)

if TYPE_CHECKING:
    from company_wiki.source_catalog.narrative_official_json import ProjectionLoader

    from .narrative_batch_request import NarrativeBatchRequest


class BatchSourceReader(NarrativeSourceReader, Protocol):
    """Source version and read policy observations needed to bind a batch."""

    def query_ref(self, document_id: str, source_id: str, expected_sha256: str) -> SourceRef: ...

    def read_policy_sha256(self, ref: SourceRef) -> str: ...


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


_SOURCE_FACT_FIELDS = ("canonical_entity_id", "market", "security_id", "fiscal_year", "fiscal_period",
                       "period_end", "published_date", "form_type")


class BatchPreparationDeadlineExceeded(TimeoutError):
    """The existing request time budget was spent before workers started."""


def check_preparation_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() >= deadline:
        raise BatchPreparationDeadlineExceeded("BATCH_PREPARATION_DEADLINE_EXCEEDED")


def prepare_batch_sources(
    request: NarrativeBatchRequest, reader: BatchSourceReader, *, deadline: float | None = None,
    normalization=None, projection_loader: ProjectionLoader | None = None
) -> tuple[list[SourceRevisionEventPayload], tuple[dict[str, Any], ...]]:
    """Read current identity/period and exact version admission without writing."""
    check_preparation_deadline(deadline)
    payloads = []
    source_facts = []
    for item in request.work_items:
        check_preparation_deadline(deadline)
        if item.kind == "official_json":
            if projection_loader is None:
                raise ValueError("PROJECTION_SOURCE_PORT_UNAVAILABLE")
            assert item.projection_id is not None and item.projection_sha256 is not None
            reference = NarrativeSubjectRef.for_official_json_projection(
                item_key=item.projection_id, subject_sha256=item.projection_sha256,
            )
            view = projection_loader(reference)
            check_preparation_deadline(deadline)
            descriptions = [
                reader.describe_version(SourceRef(**ref))
                for ref in view.subject.parent_source_refs
            ]
            kinds = {
                m.get("document_kind") for m in descriptions if m.get("document_kind")
            }
            titles = {m.get("title") for m in descriptions if m.get("title")}
            projection_metadata = {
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
                        "source_metadata": projection_metadata,
                    }
                )
            )
            source_facts.append(
                {
                    "item_key": view.subject.item_key,
                    "subject_binding": view.subject.to_dict(),
                    "document_kind": projection_metadata["document_kind"],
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
        check_preparation_deadline(deadline)
        kind = cast(str | None, metadata["document_kind"]) or "unknown"
        source_class = source_class_for(current.mime_type, kind)
        html_charset = None
        describe_parser_input = getattr(reader, "describe_processing_version", None)
        if source_class == "filing" and current.mime_type in HTML_MIME_TYPES and callable(describe_parser_input):
            try:
                html_charset = describe_parser_input(current).html_transport_charset
            except SourceReadError as exc:
                if exc.reason != "source_manifest_unavailable":
                    raise
                # Older catalogs can still open the exact source without
                # optional parser metadata. Keep their byte-only recipe.
        language = cast(str | None, metadata.get("language"))
        declared_language = language
        if language is None or language == "unknown":
            opened = reader.open_version(
                current,
                purpose="narrative_derivation",
                expected_read_policy_sha256=policy,
            )
            check_preparation_deadline(deadline)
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
                opened.data, html_content_type(current.mime_type, html_charset), normalization=normalization,
            )
            check_preparation_deadline(deadline)
        else:
            language = narrative_language_family(language)
        payloads.append(
            SourceRevisionEventPayload.from_dict(
                {
                    "schema_version": "source-revision-event/2.0",
                    "source_ref": ref.to_dict(),
                    "expected_read_policy_sha256": policy,
                    "source_metadata": {
                        "source_class": source_class,
                        **({"html_transport_charset": html_charset} if html_charset is not None else {}),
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
    check_preparation_deadline(deadline)
    return payloads, tuple(source_facts)


def build_batch_events(
    request: NarrativeBatchRequest,
    reader: BatchSourceReader,
    *,
    now: str,
    deadline: float | None = None,
    projection_loader: ProjectionLoader | None = None,
    normalization=None,
) -> BatchEvents:
    """Bind current source facts and execution settings before materializing jobs."""
    payloads, facts = prepare_batch_sources(
        request, reader, deadline=deadline, projection_loader=projection_loader,
        normalization=normalization
    )
    return events_from_prepared_sources(request, payloads, facts, now=now)


def events_from_prepared_sources(request, payloads, facts, *, now):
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
