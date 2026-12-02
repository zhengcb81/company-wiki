"""Interpret failures at the optional SEC provider metadata boundary."""

from __future__ import annotations

from collections.abc import Callable
import json
from typing import TypeVar

from company_wiki.source_contract.source_version import SourceReadError


_Value = TypeVar("_Value")

_CACHE_REJECTIONS = frozenset({
    "local_metadata_unreadable",
    "local_metadata_changed",
    "placeholder_not_hydrated",
    "metadata_path_outside_root",
    "provider_cache_identity_conflict",
    "provider_cache_byte_binding_conflict",
    "provider_cache_url_conflict",
    "provider_cache_publication_conflict",
    "publication_date_invalid",
})


def read_optional_sec_cache(
    read: Callable[[], _Value | None], *, on_invalid: Callable[[str], None],
) -> _Value | None:
    """Keep a cache miss local while propagating original and budget errors.

    Wrap the physical auxiliary read or its cache-only validation. Catalog
    binding and original verification belong outside that scope.
    """
    try:
        return read()
    except SourceReadError as exc:
        if exc.reason not in _CACHE_REJECTIONS:
            raise
        reason = exc.reason
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError):
        reason = "local_metadata_unreadable"
    on_invalid(reason)
    return None