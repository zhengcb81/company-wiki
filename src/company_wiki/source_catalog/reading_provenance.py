"""Reading dependency provenance for a single resolved source carrier.

This owner binds installed implementation bytes. Active parser and selection
runtimes remain participants in the recipe without being entered by tracing.
"""

from __future__ import annotations

from importlib import import_module
from pathlib import Path

import company_wiki.document_understanding.geometry_intent.reading as geometry_reading
import company_wiki.source_catalog.narrative_native_ranges as native_ranges
import company_wiki.source_catalog.narrative_pdf_intent as pdf_intent
from company_wiki.document_normalization.reading_identity import (
    normalized_parser_sha256, normalized_replay_sha256, pdf_projection_feature_version,
)
from company_wiki.document_understanding.reading_identity import pdf_reading_algorithm_hashes
from company_wiki.implementation_identity import code_sha256, installed_source_sha256
from company_wiki.wire_json import canonical_json_hash

from .narrative_carriers import NORMALIZED_MIME_TYPES
from .narrative_pdf_candidates import pdf_candidate_algorithm_sha256


NORMALIZED_MATERIAL_MATCHER = "company_wiki.document_normalization.replay"
NARRATIVE_MATERIAL_MATCHER = "company_wiki.source_catalog.narrative_replay"
MATERIAL_MATCHERS = frozenset({NORMALIZED_MATERIAL_MATCHER, NARRATIVE_MATERIAL_MATCHER})


def source_usability_version(mime_type: str | None, material_matcher: str | None = None) -> str:
    """Bind the selector and the replay owner actually used for this carrier."""
    selection = "company_wiki.source_catalog.narrative_selection"
    if material_matcher is None:
        if mime_type in NORMALIZED_MIME_TYPES:
            material_matcher = NORMALIZED_MATERIAL_MATCHER
        elif mime_type in {"application/pdf", "text/plain", "application/json"}:
            material_matcher = NARRATIVE_MATERIAL_MATCHER
    hashes = {
        selection: installed_source_sha256(selection),
    }
    if material_matcher == NORMALIZED_MATERIAL_MATCHER:
        hashes[material_matcher] = normalized_replay_sha256()
        if mime_type in NORMALIZED_MIME_TYPES:
            hashes["normalized_carrier_parser"] = normalized_parser_sha256(mime_type)
    elif material_matcher == NARRATIVE_MATERIAL_MATCHER:
        hashes[material_matcher] = installed_source_sha256(material_matcher)
    elif material_matcher is not None:
        raise ValueError("unknown material matcher")
    return "source-usability/4+" + canonical_json_hash(hashes)


def pdf_dependency_versions() -> dict[str, str]:
    # A retained reading proves which features it used, not that the
    # corresponding optional owner is available for a new PDF dependency check.
    projection = pdf_projection_feature_version()
    frontend = import_module("company_wiki.source_catalog.narrative_pdf_layout")
    frontend_version, capture_strategy = frontend.pdf_layout_versions()
    # Capture remains historical. Recompute each owner identity before reuse.
    native_parser = "company_wiki.source_catalog.narrative_evidence"
    algorithms = pdf_reading_algorithm_hashes()
    algorithms.update({
        native_parser: installed_source_sha256(native_parser),
        "company_wiki.source_catalog.narrative_pdf_candidates": pdf_candidate_algorithm_sha256(),
        "company_wiki.source_catalog.narrative_pdf_intent": pdf_intent.pdf_intent_algorithm_sha256(),
    })
    # The budget owner is hashed from its file: a read never needs its config.
    algorithms["company_wiki.resource_budget"] = budget_source_sha256()
    return {
        "pdf_reading_bridge": geometry_reading.BRIDGE_VERSION,
        "pdf_reading_algorithms": canonical_json_hash(algorithms),
        "pdf_frontend": frontend_version,
        "pdf_native_prose": native_ranges.PDF_PROSE_LAYOUT_FEATURE_VERSION,
        "pdf_capture": capture_strategy,
        "pdf_projection": projection,
        "pdf_native_range": native_ranges.NATIVE_PAGE_VIEW_FEATURE_VERSION,
        "pdf_native_range_parser": native_ranges.NATIVE_RANGE_CURRENT_PARSER_VERSION,
        "pdf_page_intent": pdf_intent.PDF_INTENT_EXECUTION_VERSION,
    }


def budget_source_sha256() -> str:
    """Hash the budget owner's source without loading its policy file."""
    source = Path(__file__).resolve().parents[1] / "resource_budget.py"

    return code_sha256(source)


def reading_provenance_sha256() -> str:
    """Fingerprint trace composition independently of selection algorithms."""
    return code_sha256(__file__)


__all__ = [
    "MATERIAL_MATCHERS", "NARRATIVE_MATERIAL_MATCHER", "NORMALIZED_MATERIAL_MATCHER",
    "pdf_dependency_versions", "reading_provenance_sha256", "source_usability_version",
]
