"""Canonical source identity tokens shared by qualification and storage."""

import unicodedata


def normalize_identity_text(value: str) -> str:
    """Apply NFKC, case folding and alphanumeric filtering to identity text."""
    if not isinstance(value, str):
        raise TypeError("identity text must be a string")
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return "".join(character for character in normalized if character.isalnum())


__all__ = ["normalize_identity_text"]
