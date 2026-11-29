"""Source carrier routing shared by parser composition and reading identity."""

NORMALIZED_MIME_TYPES = frozenset({
    "text/html", "application/xhtml+xml",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
})


def source_class_for(mime_type: str, document_kind: str) -> str:
    """Route source bytes to the parser family without changing document kind."""
    if mime_type in {"text/plain", "application/json"}:
        return "transcript"
    if document_kind == "investor_call_transcript" and mime_type in {"text/html", "application/xhtml+xml"}:
        return "transcript"
    return "filing"


__all__ = ["NORMALIZED_MIME_TYPES", "source_class_for"]
