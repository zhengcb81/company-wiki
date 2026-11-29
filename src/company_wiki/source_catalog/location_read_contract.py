"""Pathless contracts shared by registered-location byte readers."""

from dataclasses import dataclass
from typing import Any, Mapping

from company_wiki.source_contract import SourceRef, VerifiedVersionReceipt
from company_wiki.source_contract.source_version import SourceByteObservation

from .models import RankedSourceLocation


@dataclass(frozen=True)
class RegisteredLocationBinding:
    """Opaque identity binding one catalog location to one source version."""

    location_id: str
    binding_sha256: str


@dataclass(frozen=True)
class SourceLocationReadResult:
    """Result of verifying one current registered location for a SourceRef."""

    location: RankedSourceLocation
    observation: SourceByteObservation | None
    status: str
    reason: str
    detail: str
    binding: RegisteredLocationBinding | None = None

    @property
    def ok(self) -> bool:
        return self.observation is not None and not self.status


@dataclass(frozen=True)
class RegisteredLocationDescriptor:
    """Current mapping for an earlier opaque registered-location binding."""

    location: RankedSourceLocation
    binding: RegisteredLocationBinding | None
    status: str
    reason: str
    detail: str

    @property
    def ok(self) -> bool:
        return self.binding is not None and not self.status


@dataclass(frozen=True, init=False)
class FilingReuseObservation:
    """The exact filing verified for one local acquisition decision."""

    source_ref: SourceRef
    receipt: VerifiedVersionReceipt
    admitted_copy: Mapping[str, Any]
    request_id: str

    def __init__(self) -> None:
        raise TypeError("observe filing reuse through SourceVersionReader")

    @property
    def location_id(self) -> str:
        return str(self.admitted_copy["location_id"])


__all__ = [
    "FilingReuseObservation",
    "RegisteredLocationBinding",
    "RegisteredLocationDescriptor",
    "SourceLocationReadResult",
]
