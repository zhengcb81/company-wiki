"""Crash-isolated PDF parsing subprocess and inline parser/selector dispatch.

PDFs run in a short-lived bounded child process (``python -m company_wiki.automation.parse_worker``)
so a PyMuPDF C-extension crash or runaway layout page cannot crash or wedge the
summary worker. HTML, XHTML, Markdown, TXT, and JSON run inline with zero
subprocess startup overhead.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

from company_wiki.bounded_process import run_json_process
from company_wiki.document_model.narrative import NarrativeEvidencePackage, NarrativeParseResult
from company_wiki.source_catalog.catalog_facade import SourceCatalog
from company_wiki.source_catalog.config import load_catalog_config
from company_wiki.source_catalog.narrative_evidence import NARRATIVE_SELECTOR_NAME
from company_wiki.source_catalog.narrative_formats import parser_component
from company_wiki.source_catalog.narrative_normalization import NarrativeNormalization
from company_wiki.source_catalog.narrative_pdf_reading import PdfReading
from company_wiki.source_catalog.narrative_selection import (
    NarrativeMaterialError,
    RawNarrativeSelection,
    RawNarrativeSelector,
    transcript_byte_bindings,
    verify_selected_material,
)
from company_wiki.source_catalog.narrative_selector_binding import bind_narrative_selector
from company_wiki.source_catalog.source_reader import SourceVersionReader
from company_wiki.source_contract import SourceRef, VerifiedContent

from .narrative_contracts import (
    NarrativeSelectResult,
    PromptReviewValue,
    SELECT_RESULT_SCHEMA,
    SelectionValue,
    SourceMetadataValue,
    SourceRefValue,
    TranscriptLineageValue,
    select_material_verification_sha256,
)

__all__ = [
    "ParseWorkerError",
    "parse_and_select_source",
    "prompt_review_from_content",
]

_DEFAULT_PDF_PARSE_TIMEOUT_SECONDS = 180.0


class ParseWorkerError(RuntimeError):
    """Structured failure raised when crash-isolated PDF parsing fails."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        super().__init__(detail or code)


def prompt_review_from_content(opened: VerifiedContent) -> PromptReviewValue:
    review = opened.review
    if review is None:
        return PromptReviewValue.from_dict(
            {
                "status": "not_reviewed",
                "source_sha256": None,
                "evidence_sha256": None,
                "policy_hash": None,
                "reviewed_at": None,
            }
        )
    return PromptReviewValue.from_dict(
        {
            "status": review.status,
            "source_sha256": review.source_sha256,
            "evidence_sha256": review.evidence_sha256,
            "policy_hash": review.policy_hash,
            "reviewed_at": review.reviewed_at,
        }
    )


def _selection_value(
    parsed: NarrativeParseResult, package: NarrativeEvidencePackage
) -> SelectionValue:
    table_pages_total = len(parsed.table_scan_pages) + len(parsed.deferred_table_pages)
    return SelectionValue.from_dict(
        {
            "status": package.status,
            "coverage_complete": package.coverage_complete,
            "source_units": package.source_units,
            "candidate_count": package.candidate_count,
            "selected_count": len(package.evidence_spans),
            "omitted_candidate_count": package.omitted_candidate_count,
            "dropped_financial_count": package.dropped_financial_count,
            "pages_total": parsed.page_count,
            "pages_read": parsed.pages_read,
            "lines_total": parsed.line_count,
            "tables_total": table_pages_total,
            "tables_scanned": len(parsed.table_scan_pages),
        }
    )


def _build_select_result(
    *,
    source_ref: SourceRefValue,
    expected_read_policy_sha256: str,
    source_metadata: SourceMetadataValue,
    review: PromptReviewValue,
    work: RawNarrativeSelection,
    selector_version: str,
) -> NarrativeSelectResult:
    material = work.material
    bindings = (
        transcript_byte_bindings(material, work.package.evidence_spans)
        if material is not None
        else ()
    )
    parser_name, parser_version = work.parser_identity or parser_component(
        source_ref.mime_type, source_metadata.source_class
    )
    raw: dict[str, Any] = {
        "schema_version": SELECT_RESULT_SCHEMA,
        "source_ref": source_ref.to_dict(),
        "expected_read_policy_sha256": expected_read_policy_sha256,
        "source_metadata": source_metadata.to_dict(),
        "parser": {"name": parser_name, "version": parser_version},
        "selector": {"name": NARRATIVE_SELECTOR_NAME, "version": selector_version},
        "selection": _selection_value(work.parsed, work.package).to_dict(),
        "evidence_spans": [span.to_dict() for span in work.package.evidence_spans],
        "prompt_review": review.to_dict(),
        "transcript_lineage": (
            TranscriptLineageValue.from_dict(material.lineage_dict()).to_dict()
            if material is not None
            else None
        ),
        "transcript_byte_bindings": [item.to_dict() for item in bindings],
        "summary_scope": "selected_evidence_only",
    }
    if work.package.reading_context is not None:
        raw["reading_context"] = work.package.reading_context
    elif work.package.selection_diagnostics:
        raw["selection_diagnostics"] = list(work.package.selection_diagnostics)
    result = NarrativeSelectResult.from_dict(raw)
    return replace(result, material_verification_sha256=select_material_verification_sha256(result))


def _select_inline(
    *,
    opened: VerifiedContent,
    source_ref: SourceRefValue,
    expected_read_policy_sha256: str,
    source_metadata: SourceMetadataValue,
    selector_version: str | None,
    normalization: NarrativeNormalization | None,
    pdf_reading: PdfReading | None,
    checkpoint: Callable[[], None],
) -> NarrativeSelectResult:
    bound_selector = bind_narrative_selector(selector_version=selector_version)
    reading = pdf_reading or PdfReading()
    raw_selector = RawNarrativeSelector(
        pdf_reading=reading,
        normalization=normalization,
        selector=bound_selector,
    )
    work = raw_selector.select(
        opened,
        source_ref=source_ref,
        source_metadata=source_metadata,
        checkpoint=checkpoint,
    )
    verify_selected_material(
        work.parsed,
        work.package,
        mime_type=source_ref.mime_type,
        pdf_reading=reading,
    )
    return _build_select_result(
        source_ref=source_ref,
        expected_read_policy_sha256=expected_read_policy_sha256,
        source_metadata=source_metadata,
        review=prompt_review_from_content(opened),
        work=work,
        selector_version=bound_selector.selector_version,
    )


def _select_pdf_subprocess(
    *,
    catalog_config_path: Path,
    project_root: Path,
    source_ref: SourceRefValue,
    expected_read_policy_sha256: str,
    source_metadata: SourceMetadataValue,
    selector_version: str | None,
    timeout_seconds: float,
) -> NarrativeSelectResult:
    payload = json.dumps(
        {
            "catalog_config": str(catalog_config_path.resolve()),
            "project_root": str(project_root.resolve()),
            "source_ref": source_ref.to_dict(),
            "expected_read_policy_sha256": expected_read_policy_sha256,
            "source_metadata": source_metadata.to_dict(),
            "selector_version": selector_version,
            "timeout_seconds": timeout_seconds,
        },
        ensure_ascii=False,
    )
    env = dict(os.environ)
    src_path = str(Path(__file__).resolve().parents[2])
    existing_py = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = src_path + (os.pathsep + existing_py if existing_py else "")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    command = [sys.executable, "-B", "-X", "utf8", "-m", "company_wiki.automation.parse_worker"]
    try:
        completed = run_json_process(
            command,
            input=payload,
            cwd=str(project_root.resolve()),
            env=env,
            timeout_seconds=max(5.0, float(timeout_seconds)),
        )
    except subprocess.TimeoutExpired as exc:
        raise ParseWorkerError("PDF_PARSE_TIMEOUT", "PDF parse subprocess timed out") from exc
    except Exception as exc:
        raise ParseWorkerError("PDF_PARSE_CRASHED", f"PDF parse subprocess failed: {type(exc).__name__}") from exc

    if completed.returncode != 0:
        detail = ""
        code = "PDF_PARSE_CRASHED"
        try:
            err_obj = json.loads(completed.stdout.strip() or "{}")
            if isinstance(err_obj, dict) and err_obj.get("error_code"):
                code = str(err_obj["error_code"])
                detail = str(err_obj.get("detail") or "")
        except ValueError:
            detail = (completed.stderr or "").strip()[:300]
        raise ParseWorkerError(code, detail or f"parse worker exited with code {completed.returncode}")

    try:
        parsed_out = json.loads(completed.stdout)
    except ValueError as exc:
        raise ParseWorkerError("PDF_PARSE_INVALID_OUTPUT", "parse worker emitted invalid JSON") from exc
    if not isinstance(parsed_out, dict) or parsed_out.get("status") != "ok":
        raise ParseWorkerError(
            str(parsed_out.get("error_code") or "PARSER_INCOMPLETE") if isinstance(parsed_out, dict) else "PARSER_INCOMPLETE",
            str(parsed_out.get("detail") or "") if isinstance(parsed_out, dict) else "",
        )
    return NarrativeSelectResult.from_dict(parsed_out["select_result"])


def parse_and_select_source(
    *,
    opened: VerifiedContent | None,
    source_ref: SourceRefValue,
    expected_read_policy_sha256: str,
    source_metadata: SourceMetadataValue,
    selector_version: str | None = None,
    normalization: NarrativeNormalization | None = None,
    pdf_reading: PdfReading | None = None,
    catalog_config_path: Path | None = None,
    project_root: Path | None = None,
    isolate_pdf: bool = True,
    timeout_seconds: float = _DEFAULT_PDF_PARSE_TIMEOUT_SECONDS,
    checkpoint: Callable[[], None] | None = None,
) -> NarrativeSelectResult:
    """Parse and select evidence spans, isolating PDFs in a short-lived subprocess."""
    check = checkpoint or (lambda: None)
    use_subprocess = (
        isolate_pdf
        and source_ref.mime_type == "application/pdf"
        and pdf_reading is None
        and catalog_config_path is not None
        and project_root is not None
    )
    if use_subprocess:
        assert catalog_config_path is not None and project_root is not None
        return _select_pdf_subprocess(
            catalog_config_path=catalog_config_path,
            project_root=project_root,
            source_ref=source_ref,
            expected_read_policy_sha256=expected_read_policy_sha256,
            source_metadata=source_metadata,
            selector_version=selector_version,
            timeout_seconds=timeout_seconds,
        )
    if opened is None:
        raise ParseWorkerError("SOURCE_UNAVAILABLE", "opened content is required for inline parse")
    return _select_inline(
        opened=opened,
        source_ref=source_ref,
        expected_read_policy_sha256=expected_read_policy_sha256,
        source_metadata=source_metadata,
        selector_version=selector_version,
        normalization=normalization,
        pdf_reading=pdf_reading,
        checkpoint=check,
    )


def _write_json_stdout(payload: dict[str, Any]) -> None:
    """Emit UTF-8 JSON bytes regardless of Windows/locale stdout text encoding."""
    text = json.dumps(payload, ensure_ascii=False)
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is not None:
        buffer.write(text.encode("utf-8"))
        buffer.flush()
    else:
        sys.stdout.write(text)
        sys.stdout.flush()


def _child_main() -> int:
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="strict")
        req = json.loads(raw)
        catalog_config_path = Path(req["catalog_config"])
        project_root = Path(req["project_root"])
        source_ref = SourceRefValue.from_dict(req["source_ref"])
        expected_policy = str(req["expected_read_policy_sha256"])
        source_metadata = SourceMetadataValue.from_dict(req["source_metadata"])
        selector_version = req.get("selector_version")
        timeout = float(req.get("timeout_seconds") or _DEFAULT_PDF_PARSE_TIMEOUT_SECONDS)
        deadline = time.monotonic() + timeout

        def checkpoint() -> None:
            if time.monotonic() >= deadline:
                raise TimeoutError("PDF_PARSE_TIMEOUT")

        config = load_catalog_config(catalog_config_path, project_root=project_root)
        catalog = SourceCatalog(config)
        try:
            reader = SourceVersionReader(catalog)
            ref = SourceRef(
                document_id=source_ref.document_id,
                source_id=source_ref.source_id,
                content_sha256=source_ref.content_sha256,
                byte_size=source_ref.byte_size,
                mime_type=source_ref.mime_type,
                schema_version=source_ref.schema_version,
            )
            opened = reader.open_version(
                ref,
                purpose="narrative_derivation",
            )
            normalization = NarrativeNormalization.deferred_from_project(project_root)
            selected = _select_inline(
                opened=opened,
                source_ref=source_ref,
                expected_read_policy_sha256=expected_policy,
                source_metadata=source_metadata,
                selector_version=selector_version,
                normalization=normalization,
                pdf_reading=None,
                checkpoint=checkpoint,
            )
        finally:
            catalog.close()

        _write_json_stdout({"status": "ok", "select_result": selected.to_dict()})
        return 0
    except NarrativeMaterialError as exc:
        _write_json_stdout({"status": "error", "error_code": exc.code, "detail": exc.detail})
        return 2
    except TimeoutError as exc:
        _write_json_stdout({"status": "error", "error_code": "PDF_PARSE_TIMEOUT", "detail": str(exc)})
        return 2
    except Exception as exc:  # noqa: BLE001
        _write_json_stdout(
            {"status": "error", "error_code": "PARSER_INCOMPLETE", "detail": f"{type(exc).__name__}: {exc}"}
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(_child_main())
