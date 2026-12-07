"""Error type for official JSON issuer projections."""

from __future__ import annotations


class ProjectionError(ValueError):
    """A named projection refusal; the parent page stays untouched."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


__all__ = ["ProjectionError"]
