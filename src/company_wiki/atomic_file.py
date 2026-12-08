"""Public atomic file-output interface for source and artifact owners."""

from ._atomic_file import atomic_output, atomic_replace

__all__ = ["atomic_output", "atomic_replace"]
