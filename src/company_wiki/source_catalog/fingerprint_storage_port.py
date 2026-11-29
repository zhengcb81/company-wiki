"""The persisted facts and operations needed by text fingerprint backfill."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class FingerprintSourceLocation:
    absolute_path: str
    root_path: str
    manifest_json: Any


class FingerprintLocationReadError(RuntimeError):
    """An unavailable location lookup with the actual storage error type."""

    def __init__(self, message: str, *, error_type: str) -> None:
        super().__init__(message)
        self.error_type = error_type


class FingerprintBatchRow(Protocol):
    def __getitem__(self, key: str, /) -> Any: ...


class FingerprintStoragePort(Protocol):
    """Backfill receives detached source locations and writes settled outcomes."""

    def fingerprint_status(self, *, now_iso: str) -> dict[str, int]: ...

    def select_fingerprint_batch(
        self, *, limit: int | None, now_iso: str,
    ) -> Sequence[FingerprintBatchRow]: ...

    def read_fingerprint_location(
        self, *, document_id: str, source_id: str,
    ) -> FingerprintSourceLocation | None: ...

    def record_fingerprint_outcome(
        self, *,
        document_id: str,
        source_id: str,
        source_sha256: str,
        fingerprint: str | None,
        status: str,
        attempt_count: int,
        terminal_reason: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
        next_retry_at: str | None = None,
        updated_at: str | None = None,
    ) -> None: ...


__all__ = [
    "FingerprintBatchRow", "FingerprintLocationReadError", "FingerprintSourceLocation",
    "FingerprintStoragePort",
]
