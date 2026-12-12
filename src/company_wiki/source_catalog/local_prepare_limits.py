"""Resource limits owned by local source preparation."""

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class LocalPrepareLimits:
    max_candidates: int | None = None
    max_bytes: int = 536870912
    timeout_seconds: float = 120.0
    max_discovery_groups: int | None = None
    max_discovery_entries: int | None = None

    def __post_init__(self):
        for label, value in (
            ("candidate", self.max_candidates),
            ("discovery group", self.max_discovery_groups),
            ("discovery entry", self.max_discovery_entries),
        ):
            if value is not None and (type(value) is not int or value <= 0):
                raise ValueError(f"invalid local {label} limit")
        if type(self.max_bytes) is not int or self.max_bytes <= 0:
            raise ValueError("invalid local byte limit")
        if (
            isinstance(self.timeout_seconds, bool)
            or not isinstance(self.timeout_seconds, (int, float))
            or not math.isfinite(self.timeout_seconds)
            or self.timeout_seconds <= 0
        ):
            raise ValueError("invalid local deadline")
