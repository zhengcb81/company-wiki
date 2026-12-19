"""Finite, request-owned IO accounting for one local preparation or evidence read."""

from dataclasses import asdict
import hashlib
import json
import logging
import os
from pathlib import Path
import time
from typing import Any, NoReturn

from company_wiki.source_contract import SourceReadError

from .filesystem_discovery import SKIP_DIRS
from .local_prepare_limits import LocalPrepareLimits as LocalPrepareLimits
from .models import DOCUMENT_EXTENSIONS
from .optional_sec_cache import read_optional_sec_cache
from .read_budget import ReadBudget
from .source_location import is_hydration_required


_logger = logging.getLogger(__name__)


class LocalReadBudget(ReadBudget):
    def __init__(self, limits: LocalPrepareLimits):
        super().__init__(
            max_candidates=limits.max_candidates, max_bytes=limits.max_bytes
        )
        self.limits = limits
        self.started_at = time.monotonic()
        self.deadline = self.started_at + limits.timeout_seconds
        self.phase = "preparation"
        self.triggered_bound: str | None = None
        self.observed_charge_bytes = 0
        self.max_discovery_groups = limits.max_discovery_groups
        self.max_discovery_entries = limits.max_discovery_entries
        self.discovery_groups = 0
        self.discovery_entries = 0
        self.skipped_unhydrated_placeholders = 0
        self.optional_metadata_diagnostics: list[dict[str, str]] = []

    def begin_request(self):
        """Keep this parent operation's account across nested Resolver calls."""
        self.check()

    def _stop(self, reason: str, bound: str) -> NoReturn:
        self.triggered_bound = bound
        raise SourceReadError("unavailable", reason)

    def check(self):
        if time.monotonic() >= self.deadline:
            self._stop("local_prepare_deadline", "timeout_seconds")
        if self.cancelled:
            self._stop("cancelled", "cancelled")

    def observation(self, *, reason: str) -> dict[str, Any]:
        """Read-only owner measurements, not network usage or a fee ledger.

        A rejected tail can already have been read when charge() is called.
        Keep it separate from bytes accepted into the existing budget. A
        generic refusal from another owner leaves triggered_bound unknown.
        """
        consumed: dict[str, Any] = {
            "candidates": self.candidates,
            "charged_read_bytes": self.bytes_read,
            "observed_charge_bytes": self.observed_charge_bytes,
            "discovery_groups": self.discovery_groups,
            "discovery_entries": self.discovery_entries,
            "elapsed_seconds": round(max(0.0, time.monotonic() - self.started_at), 6),
        }
        if self.skipped_unhydrated_placeholders > 0:
            consumed["skipped_unhydrated_placeholders"] = self.skipped_unhydrated_placeholders
        return {
            "schema_version": "local-read-budget/1",
            "operation": "local_read_budget",
            "usage_scope": "local_original_verification",
            "phase": self.phase,
            "reason": reason,
            "limits": asdict(self.limits),
            "consumed": consumed,
            "triggered_bound": self.triggered_bound,
        }

    def observe_group(self):
        self.phase = "source_group_discovery"
        self.check()
        self.discovery_groups += 1
        if self.max_discovery_groups is not None and self.discovery_groups > self.max_discovery_groups:
            self._stop("local_source_group_limit", "max_discovery_groups")

    def observe_entry(self):
        self.phase = "source_entry_discovery"
        self.check()
        self.discovery_entries += 1
        if self.max_discovery_entries is not None and self.discovery_entries > self.max_discovery_entries:
            self._stop("local_discovery_entry_limit", "max_discovery_entries")

    def read_metadata_observation(self, path, *, root):
        """Read one small JSON under the current aggregate byte/deadline ceiling."""
        self.phase = "metadata_read"
        self.check()
        resolved = Path(os.path.realpath(path))
        try:
            resolved.relative_to(root.resolve())
        except ValueError as original_error:
            raise SourceReadError("blocked", "metadata_path_outside_root") from original_error
        try:
            before = resolved.stat()
        except FileNotFoundError:
            return None
        if is_hydration_required(before):
            raise SourceReadError("unavailable", "placeholder_not_hydrated")
        if not resolved.is_file():
            raise SourceReadError("blocked", "local_metadata_unreadable")
        if before.st_size > self.max_bytes - self.bytes_read:
            self._stop("budget_exceeded", "max_bytes")
        chunks = []
        with resolved.open("rb") as stream:
            while True:
                self.check()
                # Chunk size is an IO implementation detail, not a document cap.
                chunk = stream.read(min(65536, self.max_bytes - self.bytes_read + 1))
                if not chunk:
                    break
                stop = self.charge(len(chunk))
                if stop:
                    raise SourceReadError("unavailable", stop)
                chunks.append(chunk)
        data = b"".join(chunks)
        after = resolved.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise SourceReadError("unavailable", "local_metadata_changed")
        try:
            value = json.loads(data)
        except (ValueError, UnicodeError, RecursionError) as original_error:
            raise SourceReadError("blocked", "local_metadata_unreadable") from original_error
        if not isinstance(value, dict):
            raise SourceReadError("blocked", "local_metadata_unreadable")
        return value, hashlib.sha256(data).hexdigest()

    def metadata_reader(self, root):
        """Read optional inventory hints through the same charged owner read."""
        observed: dict[Path, dict[str, Any]] = {}

        def read(path):
            self.check()
            if path not in observed:
                def record(reason: str) -> None:
                    reference = "sha256:" + hashlib.sha256(os.fsencode(path)).hexdigest()
                    diagnostic = {"reason": reason, "role": "optional_source_metadata", "metadata_ref": reference}
                    if diagnostic not in self.optional_metadata_diagnostics:
                        self.optional_metadata_diagnostics.append(diagnostic)
                        _logger.warning("Optional source metadata ignored: %s (%s)", reason, reference)

                observation = read_optional_sec_cache(
                    lambda: self.read_metadata_observation(path, root=root), on_invalid=record,
                )
                observed[path] = observation[0] if observation is not None else {}
            return dict(observed[path])
        return read

    def walk_files(self, root):
        """Only explicit registration groups; bounded recursive file enumeration."""
        stack = [root]
        real_root = root.resolve()
        seen_directories = set()
        while stack:
            directory = stack.pop()
            real_directory = directory.resolve()
            if real_directory in seen_directories or not real_directory.is_relative_to(real_root):
                continue
            seen_directories.add(real_directory)
            self.observe_group()
            with os.scandir(directory) as entries:
                for entry in entries:
                    self.observe_entry()
                    if entry.is_symlink():
                        continue
                    status = entry.stat(follow_symlinks=False)
                    if is_hydration_required(status):
                        self.skipped_unhydrated_placeholders += 1
                        continue
                    path = Path(entry.path)
                    if not path.resolve().is_relative_to(real_root):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name not in SKIP_DIRS:
                            stack.append(path)
                    elif path.suffix.lower() in DOCUMENT_EXTENSIONS:
                        yield path

    def hash_file(self, path, *, root, original=True):
        """Stream a registration SHA under the same remaining read budget."""
        self.phase = "original_read" if original else "auxiliary_read"
        self.check()
        resolved = Path(os.path.realpath(path))
        try:
            resolved.relative_to(root.resolve())
        except ValueError as original_error:
            raise SourceReadError("blocked", "artifact_path_outside_allowed_root") from original_error
        before = resolved.stat()
        if is_hydration_required(before):
            raise SourceReadError("unavailable", "placeholder_not_hydrated")
        if path.is_symlink():
            raise SourceReadError("blocked", "artifact_path_outside_allowed_root")
        if before.st_size > self.max_bytes - self.bytes_read:
            self._stop("budget_exceeded", "max_bytes")
        if original:
            stop = self.take_candidate()
            if stop:
                raise SourceReadError("unavailable", stop)
        digest = hashlib.sha256()
        size = 0
        with resolved.open("rb") as stream:
            while True:
                self.check()
                chunk = stream.read(min(65536, self.max_bytes - self.bytes_read + 1))
                if not chunk:
                    break
                stop = self.charge(len(chunk))
                if stop:
                    raise SourceReadError("unavailable", stop)
                digest.update(chunk)
                size += len(chunk)
        self.check()
        after = resolved.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or size != after.st_size:
            raise SourceReadError("unavailable", "local_source_changed")
        return digest.hexdigest(), size

    def take_candidate(self):
        self.phase = "original_read"
        self.check()
        stop = super().take_candidate()
        if stop:
            self.triggered_bound = "cancelled" if stop == "cancelled" else "max_candidates"
        return stop

    def charge(self, size):
        # Local storage calls this after reading a chunk. Observe even a chunk
        # rejected by deadline/cancellation/bytes without changing old decisions.
        if type(size) is int and size >= 0:
            self.observed_charge_bytes += size
        self.check()
        stop = super().charge(size)
        if stop:
            self.triggered_bound = "cancelled" if stop == "cancelled" else "max_bytes"
        return stop


__all__ = ["LocalPrepareLimits", "LocalReadBudget"]
