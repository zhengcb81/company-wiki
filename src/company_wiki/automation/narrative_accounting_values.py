"""Durable accounting values and bounds shared by narrative repositories."""

from __future__ import annotations

from dataclasses import dataclass

from .narrative_run_binding import NarrativeRunError


_MAX_INT = (1 << 63) - 1


class ReservationConflictError(NarrativeRunError):
    code = "reservation_conflict"


class FinalOutputOwnerUnresolved(NarrativeRunError):
    code = "LEGACY_FINAL_OUTPUT_OWNER_UNRESOLVED"


class RunBudgetExceededError(NarrativeRunError):
    code = "run_budget_exceeded"


class StorageBudgetExceeded(ValueError):
    """An actual write or configured response capacity exceeds the storage limit."""

    CODES = frozenset({
        "PERSISTENT_BYTES_EXCEEDED", "SCRATCH_BYTES_EXCEEDED", "FINAL_BYTES_EXCEEDED",
    })


class RunOwnershipError(NarrativeRunError):
    code = "run_ownership_conflict"


def require_sqlite_integer(value: int, name: str) -> None:
    if type(value) is not int or not 0 <= value <= _MAX_INT:
        raise ValueError(f"{name} must be a nonnegative SQLite integer")


@dataclass(frozen=True)
class ModelUsage:
    input_tokens: int
    output_tokens: int

    def __post_init__(self) -> None:
        require_sqlite_integer(self.input_tokens, "input_tokens")
        require_sqlite_integer(self.output_tokens, "output_tokens")
        require_sqlite_integer(self.total_tokens, "total_tokens")

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True)
class RunRecord:
    run_id: str
    input_hash: str
    scope_sha256: str
    model_id: str
    prompt_version: str
    pricing_version: str
    input_micro_usd_per_million_tokens: int
    output_micro_usd_per_million_tokens: int
    max_tokens: int
    max_micro_usd: int
    max_output_bytes: int
    state: str
    block_reason: str | None
    created_at: str
    updated_at: str
    job_ids: tuple[str, ...]
    last_runtime_generation: int | None = None
    binding_json: str | None = None

    def __post_init__(self) -> None:
        try:
            for name in (
                "input_micro_usd_per_million_tokens", "output_micro_usd_per_million_tokens",
                "max_tokens", "max_micro_usd", "max_output_bytes",
            ):
                require_sqlite_integer(getattr(self, name), name)
        except ValueError as exc:
            raise NarrativeRunError("invalid stored run accounting") from exc

    @property
    def blocked(self) -> bool:
        return self.state == "blocked"


@dataclass(frozen=True)
class ReservationRecord:
    attempt_id: str
    run_id: str
    job_id: str
    request_sha256: str
    input_tokens_bound: int
    max_output_tokens: int
    output_bytes_bound: int
    reserved_micro_usd: int
    usage_status: str
    input_tokens: int | None
    output_tokens: int | None
    estimated_micro_usd: int | None
    response_sha256: str | None
    error_code: str | None
    output_bytes: int | None
    output_sha256: str | None
    reserved_at: str
    usage_settled_at: str | None
    output_settled_at: str | None
    paid_response_json: str | None = None

    def __post_init__(self) -> None:
        try:
            for name in (
                "input_tokens_bound", "max_output_tokens", "output_bytes_bound",
                "reserved_micro_usd",
            ):
                require_sqlite_integer(getattr(self, name), name)
            for name in ("input_tokens", "output_tokens", "estimated_micro_usd", "output_bytes"):
                value = getattr(self, name)
                if value is not None:
                    require_sqlite_integer(value, name)
            if self.usage_status not in {"reserved", "unknown", "known"}:
                raise ValueError("invalid usage status")
            if self.usage_status == "known" and any(
                value is None for value in (self.input_tokens, self.output_tokens, self.estimated_micro_usd)
            ):
                raise ValueError("known usage lacks actual accounting")
        except ValueError as exc:
            raise NarrativeRunError("invalid stored reservation accounting") from exc

    @property
    def reserved_tokens(self) -> int:
        return self.input_tokens_bound + self.max_output_tokens

    @property
    def charged_tokens(self) -> int:
        if self.usage_status == "known":
            assert self.input_tokens is not None and self.output_tokens is not None
            return self.input_tokens + self.output_tokens
        return self.reserved_tokens

    @property
    def charged_micro_usd(self) -> int:
        return (
            self.reserved_micro_usd
            if self.estimated_micro_usd is None
            else self.estimated_micro_usd
        )

    @property
    def reserved_output_bytes(self) -> int:
        return self.output_bytes_bound

    @property
    def charged_output_bytes(self) -> int:
        return (
            self.output_bytes_bound if self.output_bytes is None else self.output_bytes
        )


@dataclass(frozen=True)
class VerifiedModelPublication:
    """An existing AUTO verify effect bound to its original charged response."""

    run_id: str
    effect_id: str
    artifact_sha256: str
    request_sha256: str
    response_sha256: str


@dataclass(frozen=True)
class ReservationAdmission:
    record: ReservationRecord
    created: bool
    may_send_http: bool


@dataclass(frozen=True)
class RunBudgetSnapshot:
    run_id: str
    charged_tokens: int
    charged_micro_usd: int
    charged_output_bytes: int
    unknown_reservations: int
    unsettled_reservations: int
