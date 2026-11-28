"""Compatibility entry point for the owner narrative application."""

from __future__ import annotations

from typing import Any, TYPE_CHECKING

from company_wiki.app.cli import narrative_read as main

if TYPE_CHECKING:
    from company_wiki.automation.narrative_evidence_view import NarrativeEvidenceViewQuery
    from company_wiki.automation.narrative_transport import NarrativeTransportReader

__all__ = ["main", "dispatch_transport_request"]


def dispatch_transport_request(
    operation: str, request: object, reader: NarrativeTransportReader, *,
    view_query: NarrativeEvidenceViewQuery | None = None,
) -> tuple[bytes, dict[str, Any]]:
    from .narrative_read_command import dispatch_transport_request as dispatch

    return dispatch(operation, request, reader, view_query=view_query)


if __name__ == "__main__":
    raise SystemExit(main())
