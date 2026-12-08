"""Own persisted official capture bytes, descriptors and receipts."""

from __future__ import annotations

import logging
import os
import uuid

from company_wiki.atomic_file import atomic_replace
from company_wiki.catalog_storage import canonical_json

from .acquisition_journal import AcquisitionJournal, record_acquisition_observation
from .canonical_writer import CanonicalSourceWriter
from .official_capture_contract import CAPTURE_SUFFIXES, OfficialSourceError, attach_capture_http_observation

_logger = logging.getLogger(__name__)


def official_staging_root(catalog):
    configured = catalog.config.catalog_dir / "staging"
    if configured.is_symlink():
        raise OfficialSourceError("unsafe_staging_root")
    writer = CanonicalSourceWriter(catalog)
    if len(str(writer.staging_root).encode("utf-16-le")) // 2 + 1 + 45 > 259:
        raise OfficialSourceError("staging_root_path_limit")
    writer.staging_root.mkdir(parents=True, exist_ok=True)
    if writer.staging_root.is_symlink():
        raise OfficialSourceError("unsafe_staging_root")
    return writer.staging_root


def persist_capture(catalog, original, request, *, complete=True, html_charset=None):
    """Persist bytes and their immutable actual observation before import.

    These two staging objects are recovery material, not another task queue.
    Failed outcomes are discoverable in the existing AcquisitionJournal; a
    crash before journaling is still discoverable from the capture sidecar.
    """
    root = official_staging_root(catalog)
    capture_id = uuid.uuid4().hex
    suffix = CAPTURE_SUFFIXES[request["mime_type"]]
    staged = root / (capture_id + suffix)
    descriptor = root / (capture_id + ".capture.json")
    state = {"schema_version": "official-source-retained-capture/1",
             "capture_id": capture_id, "staged_name": staged.name, "request": request,
             "complete": complete}
    if html_charset is not None:
        state["html_transport_charset"] = html_charset
    if len(str(descriptor).encode("utf-16-le")) // 2 > 259:
        raise OfficialSourceError("staging_root_path_limit")
    # Write-once names avoid adoption/cleanup of another call's originals.
    try:
        with staged.open("xb") as stream:
            stream.write(original)
            stream.flush()
            os.fsync(stream.fileno())
        with descriptor.open("x", encoding="utf-8") as stream:
            stream.write(canonical_json(state) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
    except Exception as primary:
        # If the receipt's own storage fails, retain the raw bytes and expose
        # the named incomplete recovery material; never pretend it is replayable.
        receipt = dict(request["capture_receipt"])
        setattr(primary, "capture_id", capture_id)
        setattr(primary, "capture_receipt", receipt)
        attach_capture_http_observation(primary, receipt)
        try:
            journal_capture(catalog, state, outcome="failed", reason="capture_persistence_failed",
                     error_type=type(primary).__name__, canonical_path=str(staged.resolve()),
                     error=canonical_json({"capture_id": capture_id,
                                           "capture_receipt": request["capture_receipt"]}))
        except Exception as journal_error:
            _logger.debug("capture journal failed", exc_info=True)
            primary.add_note("capture journal failed: " + type(journal_error).__name__)
        raise
    return staged, descriptor, state


def journal_capture(catalog, state, *, outcome, reason=None, error_type=None, canonical_path=None, error=None):
    request = state["request"]
    source = request.get("source") or {}
    return AcquisitionJournal(catalog.config.catalog_dir).record(
        request_id=request["request_id"], outcome=outcome,
        adapter_name="official-original-import", provider="official",
        provider_document_id=source.get("provider_document_id"),
        source_url=source.get("source_url"),
        content_sha256=request["content_sha256"],
        canonical_path=canonical_path, reason=reason, error_type=error_type, error=error,
    )


def persist_completed_capture(catalog, state, out, *, outcome, canonical_path):
    """Durable capture-output projection with an optional journal observation.

    No body, paths, queue or permission is copied here. Persistence occurs
    before deleting recoverable raw; a failed result write retains the input.
    Same-ID recovery uses the existing OS file mutex around result lookup/import.
    """
    attempt = record_acquisition_observation(
        lambda: journal_capture(catalog, state, outcome=outcome, canonical_path=canonical_path),
        request_id=state["request"]["request_id"],
    )
    root = official_staging_root(catalog)
    record = {"schema_version": "official-source-completed-capture/1",
              "capture_id": state["capture_id"], "journal_attempt_id": attempt.attempt_id if attempt else None,
              "source_ref": out["source_ref"], "status": out["status"],
              "max_bytes": state["request"]["max_bytes"],
              "capture_receipt": out["capture_receipt"]}
    if out.get("schema_version") == "official-source-import-result/2":
        record["import_schema_version"] = "official-source-import-request/2"
        record["source_subject"] = out.get("source_subject")
        record["layout"] = out.get("layout")
    encoded = canonical_json(record).encode("utf-8")
    temporary = root / (uuid.uuid4().hex + ".result.tmp")
    completed = root / (state["capture_id"] + ".result.json")
    created = False
    try:
        with temporary.open("xb") as stream:
            created = True
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        atomic_replace(temporary, completed)
    except Exception as primary:
        if created:
            try:
                temporary.unlink(missing_ok=True)
            except OSError as cleanup_error:
                primary.add_note("completion projection cleanup failed: " + type(cleanup_error).__name__)
        raise
