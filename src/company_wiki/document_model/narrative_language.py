"""Pure locale and script interpretation of already-available source text."""

from __future__ import annotations

from collections import Counter
import re
import unicodedata


_LANGUAGE_REASON_CODES = frozenset({
    "SOURCE_LANGUAGE_TEXT_INVALID", "SOURCE_LANGUAGE_TEXT_EXTRACTION_FAILED",
    "SOURCE_LANGUAGE_PDF_UNAVAILABLE", "SOURCE_LANGUAGE_PDF_INVALID",
    "SOURCE_LANGUAGE_UNSUPPORTED_MIME", "SOURCE_LANGUAGE_UNSUPPORTED_SCRIPT",
    "SOURCE_LANGUAGE_UNDETERMINED",
    "SOURCE_LANGUAGE_UNSUPPORTED_TAG",
})


class NarrativeLanguageError(ValueError):
    """A source cannot be classified safely for narrative processing."""

    @property
    def code(self) -> str:
        reason = str(self)
        return reason if reason in _LANGUAGE_REASON_CODES else "SOURCE_LANGUAGE_FAILURE"


_MIN_CLASSIFIABLE_LETTERS = 20
_MIN_MIXED_SCRIPT_LETTERS = 12
_MIXED_SCRIPT_SHARE = 0.12
_UNSUPPORTED_SCRIPT_SHARE = 0.08
_IGNORED_TECHNICAL_SCRIPT_MARKERS = (
    "GREEK",
    "ROMAN NUMERAL",
    "KANGXI RADICAL",
    "CJK RADICAL",
    "MODIFIER LETTER",
)
_BOILERPLATE_LINES = {
    "annual report",
    "conference call transcript",
    "earnings call transcript",
    "full conference call transcript",
    "investor relations",
    "quarterly report",
    "semi-annual report",
    "transcript",
}

_LOCALE_TAG = re.compile(r"(zh|en)(?:-(Hans|Hant|Latn))?(?:-([a-z]{2}|[0-9]{3}))?\Z", re.IGNORECASE)


def narrative_language_family(declared: str) -> str:
    """Adapt supported catalog locale tags to worker families; never infer identity."""
    if not isinstance(declared, str) or declared != declared.strip():
        raise NarrativeLanguageError("SOURCE_LANGUAGE_UNSUPPORTED_TAG")
    if declared in {"zh", "en", "mixed"}:
        return declared
    match = _LOCALE_TAG.fullmatch(declared)
    if match is None:
        raise NarrativeLanguageError("SOURCE_LANGUAGE_UNSUPPORTED_TAG")
    family, script, _region = match.groups()
    family = family.lower()
    if script and script.lower() not in ({"hans", "hant"} if family == "zh" else {"latn"}):
        raise NarrativeLanguageError("SOURCE_LANGUAGE_UNSUPPORTED_TAG")
    return family


def _script_counts(text: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    usable_lines = (
        line for line in text.splitlines()
        if line.strip().casefold() not in _BOILERPLATE_LINES
    )
    for char in "\n".join(usable_lines):
        if not char.isalpha():
            continue
        name = unicodedata.name(char, "")
        if "LATIN" in name:
            counts["en"] += 1
        elif "CJK UNIFIED IDEOGRAPH" in name or "CJK COMPATIBILITY IDEOGRAPH" in name:
            counts["zh"] += 1
        elif any(marker in name for marker in _IGNORED_TECHNICAL_SCRIPT_MARKERS):
            # Scientific/financial notation (e.g. Greek μ/α/β, Roman numerals
            # Ⅰ/Ⅱ, PDF font CJK radicals) never indicates an unsupported language.
            continue
        else:
            counts["unsupported"] += 1
    supported = counts["zh"] + counts["en"]
    unsupported = counts["unsupported"]
    total = supported + unsupported
    if unsupported and (
        (supported < _MIN_CLASSIFIABLE_LETTERS)
        or (
            unsupported >= _MIN_MIXED_SCRIPT_LETTERS
            and unsupported / total >= _UNSUPPORTED_SCRIPT_SHARE
        )
    ):
        raise NarrativeLanguageError("SOURCE_LANGUAGE_UNSUPPORTED_SCRIPT")
    return counts


def detect_narrative_text_language(text: str) -> str:
    """Classify a bounded actual native/OCR sample, without entity guesses."""
    counts = _script_counts(text)
    chinese = counts["zh"]
    english = counts["en"]
    total = chinese + english
    if total < _MIN_CLASSIFIABLE_LETTERS:
        raise NarrativeLanguageError("SOURCE_LANGUAGE_UNDETERMINED")
    minority = min(chinese, english)
    if minority >= _MIN_MIXED_SCRIPT_LETTERS and minority / total >= _MIXED_SCRIPT_SHARE:
        return "mixed"
    return "zh" if chinese > english else "en"


__all__ = [
    "NarrativeLanguageError",
    "detect_narrative_text_language",
    "narrative_language_family",
]
