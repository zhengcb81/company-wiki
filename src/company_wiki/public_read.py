"""Versioned read-only public facade for company-wiki owner data.

Trusted local callers (Dashboard, StockWiki cross-owner reads) may use this
module in-process instead of starting a fresh ``company_wiki.source_catalog``
CLI subprocess for every read.  This facade is strictly read-only:

* documents are browsed/reopened through the existing public document and
  canonical browsers; a canonical browse consumes a caller-supplied,
  already-verified ``verified_issuer_proof`` (never a spawned proof process);
* an exact source-ref lookup is an indexed catalog lookup, not a full scan;
* an inclusive original byte range is read with one ``seek(start)`` and a
  bounded ``read(end - start + 1)`` after the registered location and path
  containment checks;
* extraction returns the owner's raw persisted narrative bundle and receipts
  for the caller's existing projection/validation;
* statements are served only with ``intent == "reuse_only"`` so no network,
  provider or writable-store path is reachable from this module.

There is no write, download, OCR, LLM, import, refresh or registration method
here, no module-level mutable state and no shared connection: each call opens
and closes the owner's own read-only catalog handle.  Write work keeps its
isolated owner process boundary.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from company_wiki.automation.narrative_transport_contracts import (
    NarrativeTransportError,
)
from company_wiki.source_catalog.catalog_facade import SourceCatalog
from company_wiki.source_catalog.config import CatalogConfigError, load_catalog_config
from company_wiki.source_catalog.document_browse_projection import (
    document_version_id as build_document_version_id,
    version_item,
)
from company_wiki.source_catalog.financial_statements.contracts import (
    RequestValidationError,
    StatementsRequest,
)
from company_wiki.source_catalog.financial_statements.service import (
    handle_reuse_only_request,
)
from company_wiki.source_catalog.public_canonical_browser import (
    REQUEST_SCHEMA as CANONICAL_BROWSE_REQUEST_SCHEMA,
    CanonicalBrowseError,
    PublicCanonicalBrowser,
)
from company_wiki.source_catalog.public_document_browser import (
    BROWSE_REQUEST_SCHEMA,
    REOPEN_REQUEST_SCHEMA,
    PublicBrowseError,
    PublicDocumentBrowser,
)
from company_wiki.source_catalog.reader import CatalogReaderUnavailable
from company_wiki.source_catalog.source_reader import (
    SourceReadError,
    SourceVersionReader,
)
from company_wiki.source_contract import SourceRef

__all__ = ["BY_SOURCE_REF_REQUEST_SCHEMA", "CatalogReadClient", "CatalogReadError"]

#: Additive public CLI request for an indexed exact SourceRef triple lookup.
BY_SOURCE_REF_REQUEST_SCHEMA = "company-wiki-public-document-version-source-ref-request/1"
_VERSION_ID_RE = re.compile(r"cwpdv1-[A-Za-z0-9_-]{43}\Z")


class CatalogReadError(RuntimeError):
    """A stable pathless refusal from the public read facade."""

    def __init__(self, status: str, reason: str):
        self.status = status
        self.reason = reason
        super().__init__(f"{status}: {reason}")


@contextmanager
def _read_errors() -> Iterator[None]:
    try:
        yield
    except CatalogReadError:
        raise
    except (CanonicalBrowseError, PublicBrowseError) as exc:
        raise CatalogReadError("blocked", exc.reason) from exc
    except SourceReadError as exc:
        raise CatalogReadError(exc.status, exc.reason) from exc
    except NarrativeTransportError as exc:
        raise CatalogReadError(exc.status, exc.reason) from exc
    except RequestValidationError as exc:
        code = exc.code if isinstance(exc.code, str) and re.fullmatch(
            r"[a-z0-9_]{1,64}", exc.code
        ) else "request_error"
        raise CatalogReadError("blocked", code) from exc
    except (CatalogConfigError, CatalogReaderUnavailable, sqlite3.Error, OSError) as exc:
        raise CatalogReadError("unavailable", "catalog_unavailable") from exc
    except (TypeError, UnicodeError, ValueError, RecursionError) as exc:
        raise CatalogReadError("blocked", "invalid_request") from exc


def _reference_parts(
    document_id: Any, source_id: Any, content_sha256: Any,
) -> tuple[str, str, str]:
    if isinstance(document_id, Mapping):
        value = document_id
        document_id = value.get("document_id")
        source_id = value.get("source_id")
        content_sha256 = value.get("content_sha256")
    if not all(
        isinstance(part, str) and part
        for part in (document_id, source_id, content_sha256)
    ):
        raise CatalogReadError("blocked", "invalid_source_ref")
    return document_id, source_id, content_sha256


class CatalogReadClient:
    """Stateless read-only facade over one loaded catalog configuration."""

    __slots__ = ("_config",)

    def __init__(self, config_path: str | Path) -> None:
        if not isinstance(config_path, (str, Path)) or not str(config_path).strip():
            raise CatalogReadError("blocked", "invalid_config_path")
        try:
            self._config = load_catalog_config(Path(config_path))
        except (CatalogConfigError, OSError, TypeError, ValueError) as exc:
            raise CatalogReadError("unavailable", "catalog_config_invalid") from exc

    @contextmanager
    def _catalog(self) -> Iterator[SourceCatalog]:
        catalog = SourceCatalog(self._config)
        try:
            yield catalog
        finally:
            catalog.close()

    # -- documents ----------------------------------------------------------

    def browse_documents(
        self,
        request: Mapping[str, Any],
        verified_issuer_proof: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Serve one public/canonical document page (or reopen) envelope."""
        if not isinstance(request, Mapping):
            raise CatalogReadError("blocked", "invalid_request")
        payload = dict(request)
        schema = payload.get("schema_version")
        with _read_errors(), self._catalog() as catalog:
            if schema == BROWSE_REQUEST_SCHEMA:
                return PublicDocumentBrowser(catalog).browse(payload)
            if schema == REOPEN_REQUEST_SCHEMA:
                return PublicDocumentBrowser(catalog).reopen_document_version(payload)
            if schema == CANONICAL_BROWSE_REQUEST_SCHEMA:
                proof = (
                    verified_issuer_proof
                    if verified_issuer_proof is not None
                    else payload.get("verified_issuer_proof")
                )
                return PublicCanonicalBrowser(
                    catalog, verified_issuer_proof=dict(proof) if isinstance(proof, Mapping) else proof,
                ).browse(payload)
            raise CatalogReadError("blocked", "unsupported_request_version")

    def get_document(self, document_version_id: str) -> dict[str, Any]:
        """Reopen one opaque ``cwpdv1-...`` version to its exact SourceRef."""
        if not isinstance(document_version_id, str) \
                or not _VERSION_ID_RE.fullmatch(document_version_id):
            raise CatalogReadError("blocked", "invalid_document_version_id")
        with _read_errors(), self._catalog() as catalog:
            return PublicDocumentBrowser(catalog).reopen_document_version(
                document_version_id,
            )

    def find_version_by_source_ref(
        self,
        document_id: str | Mapping[str, Any],
        source_id: str | None = None,
        content_sha256: str | None = None,
    ) -> dict[str, Any]:
        """O(1) catalog lookup of one exact (document, source, sha) version.

        Accepts either the three SourceRef fields or the whole SourceRef mapping.
        Returns the same pathless item projection as a public browse item.
        """
        doc, sid, sha = _reference_parts(document_id, source_id, content_sha256)
        with _read_errors(), self._catalog() as catalog:
            reader = SourceVersionReader(catalog)
            ref = reader.query_exact_pair_ref(doc, sid, sha)
            records = catalog.browse_document_records(ref.document_id)
            match = next(
                (
                    record for record in records
                    if record.source_id == ref.source_id
                    and record.content_sha256 == ref.content_sha256
                ),
                None,
            )
            if match is None:
                raise CatalogReadError("unavailable", "source_version_not_projected")
            return version_item(match)

    # -- original bytes -----------------------------------------------------

    def open_original_range(
        self,
        document_version_id: str | Mapping[str, Any],
        start: int,
        end: int,
    ) -> bytes:
        """Read the inclusive byte range ``[start, end]`` in O(range).

        Accepts either the opaque ``cwpdv1-...`` version ID or a complete
        SourceRef mapping.  The registered location re-checks the current
        catalog pair, root admission and realpath containment, then seeks
        directly to ``start`` and reads ``end - start + 1`` bytes.  It never
        re-streams the whole original for a range request.
        """
        if type(start) is not int or type(end) is not int \
                or start < 0 or end < start:
            raise CatalogReadError("blocked", "invalid_range")
        with _read_errors(), self._catalog() as catalog:
            reader = SourceVersionReader(catalog)
            if isinstance(document_version_id, Mapping):
                doc, sid, sha = _reference_parts(document_version_id, None, None)
                ref: SourceRef = reader.query_exact_pair_ref(doc, sid, sha)
                return reader.open_original_range(
                    ref, start=start, end=end, verify_pair=False,
                )
            if not isinstance(document_version_id, str) \
                    or not _VERSION_ID_RE.fullmatch(document_version_id):
                raise CatalogReadError("blocked", "invalid_document_version_id")
            identity = catalog.resolve_original_version_identity(
                document_version_id,
            )
            if identity is None:
                raise CatalogReadError("not_found", "document_version_not_indexed")
            verified: SourceRef = reader.query_exact_pair_ref(
                identity.document_id, identity.source_id,
                identity.content_sha256,
            )
            return reader.open_original_range(
                verified, start=start, end=end, verify_pair=False,
            )

    # -- extraction ---------------------------------------------------------

    def get_extraction(self, document_version_id: str) -> dict[str, Any]:
        """Read the persisted narrative bundle and receipts for one version.

        The payload is the owner's raw protocol (narrative reference, bundle,
        byte size and receipts) for the caller's existing pathless projection
        and validation; this facade does not reinterpret evidence spans.
        """
        if not isinstance(document_version_id, str) \
                or not _VERSION_ID_RE.fullmatch(document_version_id):
            raise CatalogReadError("blocked", "invalid_document_version_id")
        with _read_errors(), self._catalog() as catalog:
            identity = catalog.resolve_original_version_identity(
                document_version_id,
            )
            if identity is None:
                raise CatalogReadError("not_found", "document_version_not_indexed")
            reader = SourceVersionReader(catalog)
            ref = reader.query_exact_pair_ref(
                identity.document_id, identity.source_id,
                identity.content_sha256,
            )
            try:
                from company_wiki.automation.narrative_read_command import (
                    dispatch_transport_request,
                )
                from company_wiki.automation.narrative_transport import (
                    NarrativeTransportReader,
                )
                from company_wiki.source_catalog.narrative_normalization import (
                    NarrativeNormalization,
                )
            except ImportError as exc:
                raise CatalogReadError(
                    "unavailable", "narrative_support_unavailable",
                ) from exc
            artifacts = catalog.open_narrative_artifact_reader()
            try:
                transport_reader = NarrativeTransportReader(
                    artifacts,
                    reader,
                    normalization=NarrativeNormalization.deferred_from_project(
                        self._config.project_root,
                    ),
                )
                reference_data, reference_receipt = dispatch_transport_request(
                    "reference",
                    {
                        "schema_version": "narrative-reference-request/1",
                        "source_ref": ref.to_dict(),
                    },
                    transport_reader,
                )
                narrative = json.loads(reference_data.decode("utf-8"))
                data, receipt = dispatch_transport_request(
                    "read",
                    {
                        "schema_version": "narrative-read-request/1",
                        "narrative_ref": narrative,
                        "as_of_date": None,
                        "expected_source": {
                            "canonical_entity_id": None,
                            "market": None,
                            "security_id": None,
                            "document_kind": None,
                            "fiscal_year": None,
                            "fiscal_period": None,
                        },
                    },
                    transport_reader,
                )
                bundle = json.loads(data.decode("utf-8"))
            finally:
                close = getattr(artifacts, "close", None)
                if callable(close):
                    close()
            return {
                "schema_version": "company-wiki-public-extraction/1",
                "document_version_id": document_version_id,
                "source_ref": ref.to_dict(),
                "narrative": narrative,
                "reference_receipt": reference_receipt,
                "bundle": bundle,
                "bundle_byte_size": len(data),
                "receipt": receipt,
            }

    # -- statements ---------------------------------------------------------

    def query_statements(self, request: Mapping[str, Any]) -> dict[str, Any]:
        """Read existing reused financial statements (never fetch/download)."""
        if not isinstance(request, Mapping):
            raise CatalogReadError("blocked", "invalid_request")
        with _read_errors():
            parsed = StatementsRequest.from_payload(dict(request))
            if parsed.intent != "reuse_only":
                raise CatalogReadError("blocked", "read_only_request_required")
            return handle_reuse_only_request(parsed, self._config)

    # -- helpers ------------------------------------------------------------

    def version_id_for_source_ref(
        self,
        document_id: str | Mapping[str, Any],
        source_id: str | None = None,
        content_sha256: str | None = None,
    ) -> str:
        """Return the deterministic opaque version token after exact lookup."""
        doc, sid, sha = _reference_parts(document_id, source_id, content_sha256)
        with _read_errors(), self._catalog() as catalog:
            reader = SourceVersionReader(catalog)
            reader.query_exact_pair_ref(doc, sid, sha)
            return build_document_version_id(
                doc, sid, sha,
            )
