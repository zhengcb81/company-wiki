"""Spawn-safe automation worker process entry point and runtime boundary."""

from __future__ import annotations

import importlib
import io
import json
import logging
import multiprocessing
import os
import threading
import time
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol, cast

from company_wiki import runtime_feedback, runtime_journal
from company_wiki.diagnostic_redaction import format_diagnostic_exception
from company_wiki.diagnostic_stream import RedactedTextStream
from company_wiki.id_scope import normalize_id_scope

from .models import ClaimedWork
from .registry import HandlerRegistry
from .store import AutomationStore
from .worker import HandlerExecutor, Worker


def no_resources_to_close() -> None:
    pass


@dataclass(frozen=True)
class WorkerRuntime:
    """Objects constructed inside one child process by an importable factory."""

    registry: HandlerRegistry
    executor: HandlerExecutor
    model_client: object | None = None
    lifecycle_callback: Callable[[str, ClaimedWork], None] | None = None
    close: Callable[[], None] = no_resources_to_close


class StopEvent(Protocol):
    def is_set(self) -> bool: ...

    def wait(self, timeout: float | None = None) -> bool: ...


@dataclass(frozen=True)
class WorkerProcessSpec:
    worker_id: str
    role: str
    db_path: str
    log_dir: str
    runtime_factory_path: str
    runtime_options_json: str
    allowed_job_types: tuple[str, ...]
    lease_seconds: float
    heartbeat_interval_seconds: float
    idle_sleep_seconds: float
    child_log_max_bytes: int
    allowed_job_ids: tuple[str, ...] | None = None
    run_id: str = ""
    attempt_id: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "allowed_job_ids", normalize_id_scope(
            self.allowed_job_ids, name="allowed_job_ids",
        ))
        if self.role not in {"mixed", "compute", "model"}:
            raise ValueError(f"unknown worker role: {self.role}")
        if not self.worker_id or not self.runtime_factory_path:
            raise ValueError("worker_id and runtime_factory_path are required")
        if not self.allowed_job_types:
            raise ValueError("allowed_job_types must not be empty")
        parsed = json.loads(self.runtime_options_json)
        if not isinstance(parsed, dict):
            raise ValueError("runtime_options_json must contain a JSON object")
        if self.lease_seconds <= self.heartbeat_interval_seconds:
            raise ValueError("lease_seconds must exceed heartbeat_interval_seconds")
        if self.idle_sleep_seconds <= 0 or self.child_log_max_bytes <= 0:
            raise ValueError("sleep and log limits must be positive")


def _utf8_tail_bytes(data: bytes, max_bytes: int) -> bytes:
    """Return at most ``max_bytes`` trailing UTF-8 bytes without splitting a code point."""
    if len(data) <= max_bytes:
        return data
    tail = data[-max_bytes:]
    offset = 0
    while offset < len(tail) and (tail[offset] & 0xC0) == 0x80:
        offset += 1
    return tail[offset:]


class BoundedLogWriter(io.TextIOBase):
    """Append-only UTF-8 log with size-based single-generation rotation.

    Normal writes append in O(len(incoming)) without reading or rewriting the
    existing file.  When an append would exceed ``max_bytes``, the active file
    rotates atomically to ``<name>.1`` (replacing any older backup) and the new
    entry is written to a fresh active file bounded to ``max_bytes``.
    """

    def __init__(self, path: Path, *, max_bytes: int) -> None:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        self._path = path
        self._rotated_path = path.with_name(path.name + ".1")
        self._max_bytes = max_bytes
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > max_bytes:
            os.replace(path, self._rotated_path)
        path.touch(exist_ok=True)

    def writable(self) -> bool:
        return True

    def write(self, value: str) -> int:
        if not isinstance(value, str):
            raise TypeError("log value must be text")
        incoming = value.encode("utf-8", errors="replace")
        with self._lock:
            size = self._path.stat().st_size if self._path.exists() else 0
            if size + len(incoming) <= self._max_bytes:
                with self._path.open("ab") as stream:
                    stream.write(incoming)
                return len(value)
            if size > 0:
                os.replace(self._path, self._rotated_path)
            payload = _utf8_tail_bytes(incoming, self._max_bytes)
            with self._path.open("wb") as stream:
                stream.write(payload)
        return len(value)

    def flush(self) -> None:
        return None


def validate_runtime(
    runtime: WorkerRuntime, *, role: str, allowed_job_types: tuple[str, ...]
) -> None:
    """Enforce the process-level LLM isolation contract before claiming work."""

    specs = tuple(runtime.registry.get(job_type) for job_type in allowed_job_types)
    if role == "compute":
        if runtime.model_client is not None:
            raise ValueError("compute worker must not hold a model client")
        if any(spec.llm for spec in specs):
            raise ValueError("compute worker cannot accept an LLM job type")
    elif role == "model":
        if runtime.model_client is None:
            raise ValueError("model worker requires a child-local model client")
        if any(not spec.llm for spec in specs):
            raise ValueError("model worker cannot accept a non-LLM job type")
    elif role != "mixed":
        raise ValueError(f"unknown worker role: {role}")


_logger = logging.getLogger(__name__)


def _worker_event(spec: WorkerProcessSpec, step: str, status: str, *, exit_code: int | None = None) -> None:
    if not runtime_journal.write_event(
        "worker-process", spec.run_id, spec.attempt_id, step, status,
        source_file=__file__, exit_code=exit_code,
    ):
        _logger.warning("worker process %s could not persist journal event step=%s status=%s", spec.worker_id, step, status)


def _child_stream(spec: WorkerProcessSpec, name: str) -> RedactedTextStream:
    path = Path(spec.log_dir) / f"{spec.worker_id}.{name}.log"
    sink: BoundedLogWriter | None = None
    warn = True

    def persist(text: str) -> None:
        nonlocal sink, warn
        try:
            if sink is None:
                sink = BoundedLogWriter(path, max_bytes=spec.child_log_max_bytes)
            sink.write(text)
        except OSError:
            if warn:
                _worker_event(spec, f"{name}-log", "unavailable")
                warn = False

    return RedactedTextStream(persist)


def _job_lifecycle(spec: WorkerProcessSpec, runtime: WorkerRuntime) -> Callable[[str, ClaimedWork], None]:
    def observe(phase: str, claimed: ClaimedWork) -> None:
        if not runtime_journal.write_event(
            "worker-job", claimed.job.job_id, claimed.attempt.attempt_id, phase, "observed",
            source_file=__file__, input_ref=claimed.job.input_hash, related_run_id=spec.run_id,
        ):
            _logger.warning("worker process %s could not persist job lifecycle event phase=%s", spec.worker_id, phase)
        if runtime.lifecycle_callback is not None:
            runtime.lifecycle_callback(phase, claimed)
    return observe


def run_worker_process(
    spec: WorkerProcessSpec, stop_event: StopEvent, parent_pid: int
) -> None:
    """Build child-local dependencies and poll the shared database for work."""
    stdout = _child_stream(spec, "stdout")
    stderr = _child_stream(spec, "stderr")
    with redirect_stdout(stdout), redirect_stderr(stderr):
        runtime = None
        try:
            watchdog = _start_parent_watchdog(parent_pid, spec)
            _worker_event(spec, "factory", "started")
            factory = _resolve_factory(spec.runtime_factory_path)
            built = factory(spec)
            if not isinstance(built, WorkerRuntime):
                raise TypeError("runtime factory must return WorkerRuntime")
            runtime = built
            validate_runtime(
                runtime, role=spec.role, allowed_job_types=spec.allowed_job_types
            )
            store = AutomationStore(Path(spec.db_path))
            worker = Worker(
                store,
                runtime.registry,
                runtime.executor,
                worker_id=spec.worker_id,
                lease_seconds=spec.lease_seconds,
                heartbeat_interval_seconds=spec.heartbeat_interval_seconds,
                allowed_job_types=spec.allowed_job_types,
                allowed_job_ids=spec.allowed_job_ids,
                lifecycle_callback=_job_lifecycle(spec, runtime),
            )
            _worker_event(spec, "poll", "started")
            while not stop_event.is_set() and _parent_is_alive(parent_pid):
                if not worker.process_one():
                    stop_event.wait(spec.idle_sleep_seconds)
            if not _parent_is_alive(parent_pid):
                # Stop claiming immediately. The watchdog owns the terminal
                # interruption event and exits even if an active job is stuck.
                watchdog.join()
        except BaseException as exc:
            status = "interrupted" if isinstance(exc, KeyboardInterrupt) else "failed"
            runtime_feedback.record("worker-process", status, error=exc,
                                    run=spec.run_id, attempt=spec.attempt_id)
            stderr.write(format_diagnostic_exception(exc) + "\n")
            # multiprocessing otherwise renders the original exception outside
            # the captured streams at the inherited terminal boundary.
            code = exc.code if isinstance(exc, SystemExit) and isinstance(exc.code, int) else 1
            raise SystemExit(code or 1) from exc
        finally:
            if runtime is not None:
                try:
                    runtime.close()
                except Exception as exc:
                    # Cleanup diagnostics do not replace the worker outcome.
                    runtime_feedback.record("worker-cleanup", "failed", error=exc,
                                            run=spec.run_id, attempt=spec.attempt_id)
                    stderr.write(format_diagnostic_exception(exc) + "\n")
            stdout.finish()
            stderr.finish()


def _start_parent_watchdog(parent_pid: int, spec: WorkerProcessSpec) -> threading.Thread:
    thread = threading.Thread(
        target=_watch_parent,
        args=(parent_pid, spec),
        name="automation-parent-watchdog",
        daemon=True,
    )
    thread.start()
    return thread


def _parent_is_alive(parent_pid: int) -> bool:
    if os.getppid() != parent_pid:
        return False
    parent = multiprocessing.parent_process()
    return parent is None or parent.is_alive()


def _watch_parent(parent_pid: int, spec: WorkerProcessSpec) -> None:
    while True:
        # Do not wait on the multiprocessing stop Event here.  A hard-killed
        # worker could otherwise die while holding the Event semaphore and
        # wedge the parent's bounded shutdown path.
        time.sleep(0.1)
        if not _parent_is_alive(parent_pid):
            try:
                runtime_feedback.record(
                    "worker-process", "interrupted", reason="supervisor_lost",
                    run=spec.run_id, attempt=spec.attempt_id,
                )
                _worker_event(spec, "exit", "interrupted", exit_code=73)
            finally:
                os._exit(73)


def _resolve_factory(path: str) -> Callable[[WorkerProcessSpec], WorkerRuntime]:
    module_name, separator, attribute = path.partition(":")
    if not separator or not module_name or not attribute:
        raise ValueError("runtime factory path must use 'module:callable'")
    module = importlib.import_module(module_name)
    factory = getattr(module, attribute)
    if not callable(factory):
        raise TypeError(f"runtime factory is not callable: {path}")
    return cast(Callable[[WorkerProcessSpec], WorkerRuntime], factory)


__all__ = [
    "BoundedLogWriter",
    "WorkerProcessSpec",
    "WorkerRuntime",
    "run_worker_process",
    "validate_runtime",
]

