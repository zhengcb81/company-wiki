"""One bounded lifetime for JSON children: bytes, deadline, exit and owned-tree cleanup."""

from __future__ import annotations

import logging
import math
from collections import deque
import os
import subprocess
import sys
import threading
import time
from typing import BinaryIO, Callable, cast, Any

from ._process_tree import (
    WindowsJob,
    assign_windows_job,
    kill_owned_group,
    pid_is_alive as pid_is_alive,
)

_logger = logging.getLogger(__name__)

MAX_JSON_OUTPUT_BYTES = 32 * 1024 * 1024
_DEFAULT_STDOUT_CAP = MAX_JSON_OUTPUT_BYTES
_DEFAULT_STDERR_CAP = 64 * 1024
_CLEANUP_GRACE_SECONDS = 2.5

# Waiting bootstrap: no user code executes before job assignment succeeds.
# os.read avoids prefetching request bytes. Keep this parent alive and propagate
# the actual child's exit status; Windows os.execv would lose that guarantee.
WINDOWS_WAIT_BOOTSTRAP = (
    "import os,subprocess,sys\n"
    "if os.read(0,1)!=b'\\x00': sys.exit(125)\n"
    "p=subprocess.Popen(sys.argv[1:],stdin=sys.stdin,stdout=sys.stdout,stderr=sys.stderr,close_fds=True,"
    "creationflags=subprocess.CREATE_NO_WINDOW)\n"
    "sys.exit(p.wait())\n"
)


class TransportError(Exception):
    """A bounded transport failed; payloads are never included in its message."""

    provider_started: bool | None = None


class OutputLimitExceeded(TransportError):
    """A pipe exceeded its exact byte cap."""


class ChildTimeout(TransportError):
    """The complete child lifetime exceeded the single deadline."""


class ChildFailed(TransportError):
    """Nonzero exit / incomplete input; caller owns structured error classification."""

    def __init__(
        self, message: str, *, returncode: int, stdout: bytes = b"", stderr: bytes = b""
    ) -> None:
        super().__init__(message)
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr
        self.stdout_bytes_read, self.stderr_bytes_read = len(stdout), len(stderr)
        self.stderr_observation_complete = True


def _assign_windows_job(proc: subprocess.Popen) -> WindowsJob:
    return assign_windows_job(proc)


def _kill_tree(job: WindowsJob | None, proc: subprocess.Popen, deadline: float) -> None:
    try:
        if job is not None:
            job.request_stop(deadline)
        else:
            kill_owned_group(proc.pid)
    finally:
        if proc.poll() is None:
            proc.kill()


def _close_pipes(proc: subprocess.Popen) -> None:
    for pipe in (proc.stdin, proc.stdout, proc.stderr):
        if pipe is not None:
            pipe.close()


def _spawn(command, input_bytes, cwd, env):
    windows = os.name == "nt"
    argv = [sys.executable, "-B", "-S", "-c", WINDOWS_WAIT_BOOTSTRAP, *command] if windows else command
    proc = subprocess.Popen(
        argv,
        stdin=subprocess.PIPE if windows or input_bytes is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=cwd,
        env=env,
        shell=False,
        bufsize=0,
        start_new_session=not windows,
        creationflags=cast(Any, subprocess).CREATE_NO_WINDOW if windows else 0,
    )
    try:
        job = _assign_windows_job(proc) if windows else None
    except BaseException as original_error:
        # Bootstrap cannot create target children before the barrier release.
        error = TransportError("could not establish owned process tree")
        error.provider_started = False
        try:
            proc.kill()
            proc.wait(timeout=_CLEANUP_GRACE_SECONDS)
            _close_pipes(proc)
        except Exception as cleanup_error:
            _logger.debug("bounded process bootstrap cleanup failed", exc_info=True)
            error.add_note(f"bootstrap cleanup failed: {type(cleanup_error).__name__}")
        raise error from original_error
    return proc, job


class _IOState:
    """Only reader threads own their streams; controller owns the lifecycle."""

    def __init__(self, *, log_tail: bool = False, stderr_log_tail: bool = False,
                 stderr_observer: Callable[[bytes], None] | None = None) -> None:
        self.wake = threading.Event()
        self.lock = threading.Lock()
        self.chunks: dict[str, deque[bytes]] = {"stdout": deque(), "stderr": deque()}
        self.counts = {"stdout": 0, "stderr": 0}
        self.retained = {"stdout": 0, "stderr": 0}
        self.log_tail = log_tail
        self.stderr_log_tail = stderr_log_tail
        self.stderr_observer = stderr_observer
        self.stderr_observation_complete = True
        self.finished: set[str] = set()
        self.error: TransportError | None = None
        self.write_error = False
        self.threads: list[threading.Thread] = []

    def finish(self, kind: str, error: TransportError | None = None) -> None:
        with self.lock:
            self.finished.add(kind)
            if self.error is None:
                self.error = error
        self.wake.set()

    def read(self, stream: BinaryIO, kind: str, cap: int | None) -> None:
        error: TransportError | None = None
        tail = self.log_tail or (kind == 'stderr' and self.stderr_log_tail)
        try:
            while True:
                # At cap still read ONE probe byte: EOF is valid; cap+1 is not.
                piece = stream.read(65536 if tail or cap is None
                                    else min(65536, cap - self.counts[kind] + 1))
                if not piece:
                    break
                if kind == 'stderr' and self.stderr_observer is not None and self.stderr_observation_complete:
                    try:
                        self.stderr_observer(piece)
                    except Exception:
                        # An optional observer cannot alter the child lifetime
                        # or turn its real outcome into a retry.
                        _logger.debug("bounded process stderr observer failed", exc_info=True)
                        self.stderr_observation_complete = False
                self.chunks[kind].append(piece)
                self.counts[kind] += len(piece)
                if tail and cap is not None:
                    self.retained[kind] += len(piece)
                    while self.retained[kind] > cap:
                        first = self.chunks[kind].popleft()
                        excess = self.retained[kind] - cap
                        removed = min(len(first), excess)
                        if removed < len(first):
                            self.chunks[kind].appendleft(first[removed:])
                        self.retained[kind] -= removed
                elif cap is not None and self.counts[kind] > cap:
                    error = OutputLimitExceeded(f"{kind} exceeded its byte cap")
                    break
        except (OSError, ValueError):
            error = TransportError(f"could not read child {kind}")
        finally:
            stream.close()
            self.finish(kind, error)

    def write(self, stream: BinaryIO, data: bytes) -> None:
        try:
            view = memoryview(data)
            while view:
                size = stream.write(view)
                if not size:
                    raise OSError("incomplete stdin write")
                view = view[size:]
        except (OSError, ValueError):
            self.write_error = True
        finally:
            stream.close()
            self.finish("stdin")

    def start(
        self, proc: subprocess.Popen, payload: bytes | None, stdout_cap: int | None, stderr_cap: int
    ) -> None:
        for kind, stream, cap in (
            ("stdout", proc.stdout, stdout_cap),
            ("stderr", proc.stderr, stderr_cap),
        ):
            self.launch(self.read, (stream, kind, cap), f"{kind}-reader")
        if proc.stdin is None:
            self.finish("stdin")
        else:
            data = (b"\0" if os.name == "nt" else b"") + (payload or b"")
            self.launch(self.write, (proc.stdin, data), "stdin-writer")

    def launch(self, target, args, kind: str) -> None:
        thread = threading.Thread(target=target, args=args, name=f"cwp-process-{kind}", daemon=False)
        self.threads.append(thread)
        thread.start()

    def snapshot(self) -> tuple[bool, TransportError | None]:
        with self.lock:
            return len(self.finished) == 3, self.error


def _validate_timeout(value) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("timeout must be a finite number")
    if not math.isfinite(value):
        raise ValueError("timeout must be finite")
    if value <= 0:
        error = ChildTimeout("deadline expired before the child started")
        error.provider_started = False
        raise error


def _validate_caps(*caps) -> None:
    for cap in caps:
        if isinstance(cap, bool) or not isinstance(cap, int) or cap <= 0:
            raise ValueError("output caps must be positive integer byte counts")


def _validate_input(command, input_bytes) -> None:
    if not command or not command[0] or not all(isinstance(arg, str) for arg in command):
        raise ValueError("command must contain string arguments and an executable")
    if input_bytes is not None and not isinstance(input_bytes, bytes):
        raise ValueError("stdin must be bytes")


def _validate(timeout_seconds, stdout_cap, stderr_cap, command, input_bytes) -> None:
    _validate_timeout(timeout_seconds)
    _validate_caps(stderr_cap)
    if stdout_cap is not None:
        _validate_caps(stdout_cap)
    _validate_input(command, input_bytes)


def _await_lifetime(proc, job, state: _IOState, deadline: float,
                    stop_when: Callable[[], bool] | None) -> bool:
    tree_stopped = False
    next_check = 0.0
    while True:
        state.wake.clear()
        complete, error = state.snapshot()
        if error is not None:
            raise error
        code = proc.poll()
        if complete and code is not None:
            return False
        now = time.monotonic()
        if now >= deadline:
            raise ChildTimeout("child exceeded the shared deadline")
        if code is not None and not tree_stopped:
            _kill_tree(job, proc, deadline)  # Orphans may hold pipes even after root exit.
            tree_stopped = True
        if code is None and stop_when is not None and now >= next_check:
            if stop_when():
                return True
            next_check = time.monotonic() + 0.25
        state.wake.wait(min(0.02, max(0.0, deadline - time.monotonic())))


def _cleanup(proc, job, state: _IOState) -> None:
    deadline = time.monotonic() + _CLEANUP_GRACE_SECONDS
    try:
        _kill_tree(job, proc, deadline)
        if job is not None:
            job.wait_stopped(deadline)
    finally:
        if job is not None:
            job.close()  # Also kills descendants if explicit termination failed.
    proc.wait(timeout=max(0.001, deadline - time.monotonic()))
    for thread in state.threads:
        thread.join(timeout=max(0.0, deadline - time.monotonic()))
    if any(thread.is_alive() for thread in state.threads):
        raise TransportError("owned process cleanup exceeded its grace period")
    _close_pipes(proc)


def _result(proc, state: _IOState, *, stopped: bool) -> dict[str, object]:
    stdout, stderr = b"".join(state.chunks["stdout"]), b"".join(state.chunks["stderr"])
    if not stopped and (proc.returncode != 0 or state.write_error):
        error = ChildFailed(
            "child closed stdin early" if state.write_error else f"child exited {proc.returncode}",
            returncode=proc.returncode,
            stdout=stdout,
            stderr=stderr,
        )
        error.stdout_bytes_read = state.counts['stdout']
        error.stderr_bytes_read = state.counts['stderr']
        error.stderr_observation_complete = state.stderr_observation_complete
        raise error
    return dict(
        stdout=stdout,
        stderr=stderr,
        stdout_bytes_read=state.counts["stdout"],
        stderr_bytes_read=state.counts["stderr"],
        returncode=proc.returncode,
        stderr_observation_complete=state.stderr_observation_complete,
    )


def run_bounded(
    command: list[str],
    *,
    timeout_seconds: float,
    input_bytes: bytes | None = None,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    stdout_cap_bytes: int | None = _DEFAULT_STDOUT_CAP,
    stderr_cap_bytes: int = _DEFAULT_STDERR_CAP,
    log_tail: bool = False,
    stderr_log_tail: bool = False,
    stderr_observer: Callable[[bytes], None] | None = None,
    stop_when: Callable[[], bool] | None = None,
) -> dict[str, object]:
    """Bound stdin, both output pipes and process exit by one absolute deadline.

    Success returns bytes/counts/returncode; nonzero exit raises ChildFailed with
    captured bytes. Cleanup has one separate 2.5s maximum, never a renewed request.
    ``log_tail`` is for diagnostic logs only: drain all bytes and retain the last
    cap bytes without changing the child's outcome. JSON/payload callers retain
    the default exact-cap failure behavior and must not use this mode.
    ``stderr_log_tail`` drains only diagnostic stderr, preserving protocol stdout.
    Explicit ``stdout_cap_bytes=None`` retains the complete protocol when its
    payload is already governed by the caller's native resource owner. It adds
    no second representation cap; the single deadline/tree lifetime still holds.
    An optional stderr observer sees chunks before tail trimming. Its failure is
    reported separately and never changes the child's native return code.
    For file-based protocols, an optional nonblocking ``stop_when`` checks
    whether the caller has already verified the result. Returning true stops
    the owned tree immediately and returns its actual (possibly nonzero) code.
    """
    _validate(timeout_seconds, stdout_cap_bytes, stderr_cap_bytes, command, input_bytes)
    if type(log_tail) is not bool:
        raise ValueError("log_tail must be a boolean")
    if type(stderr_log_tail) is not bool:
        raise ValueError("stderr_log_tail must be a boolean")
    if stderr_observer is not None and not callable(stderr_observer):
        raise ValueError('stderr_observer must be callable')
    deadline = time.monotonic() + timeout_seconds
    proc, job = _spawn(command, input_bytes, cwd, env)
    state = _IOState(log_tail=log_tail, stderr_log_tail=stderr_log_tail, stderr_observer=stderr_observer)
    failure = None
    stopped = False
    try:
        if time.monotonic() >= deadline:
            raise ChildTimeout("deadline expired during spawn")
        state.start(proc, input_bytes, stdout_cap_bytes, stderr_cap_bytes)
        stopped = _await_lifetime(proc, job, state, deadline, stop_when)
    except Exception as error:
        _logger.debug("bounded process execution raised %s", type(error).__name__, exc_info=True)
        failure = error
    finally:
        try:
            _cleanup(proc, job, state)
        except Exception as cleanup_error:
            _logger.debug("owned process cleanup failed", exc_info=True)
            if failure is None:
                failure = TransportError("owned process cleanup failed")
            failure.add_note(f"owned process cleanup failed: {type(cleanup_error).__name__}")
    if failure is not None:
        setattr(failure, "stdout", b"".join(state.chunks["stdout"]))
        setattr(failure, "stderr", b"".join(state.chunks["stderr"]))
        setattr(failure, "stdout_bytes_read", state.counts['stdout'])
        setattr(failure, "stderr_bytes_read", state.counts['stderr'])
        setattr(failure, 'stderr_observation_complete', state.stderr_observation_complete)
        raise failure
    return _result(proc, state, stopped=stopped)


def run_bounded_json(
    command: list[str],
    *,
    timeout_seconds: float,
    input_bytes: bytes | None = None,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    stdout_cap_bytes: int = _DEFAULT_STDOUT_CAP,
    stderr_cap_bytes: int = _DEFAULT_STDERR_CAP,
) -> tuple[bytes, bytes, int]:
    """Success bytes are strict UTF-8. ChildFailed retains caller-owned error bytes."""
    result = run_bounded(
        command,
        timeout_seconds=timeout_seconds,
        input_bytes=input_bytes,
        cwd=cwd,
        env=env,
        stdout_cap_bytes=stdout_cap_bytes,
        stderr_cap_bytes=stderr_cap_bytes,
    )
    stdout, stderr = cast(bytes, result["stdout"]), cast(bytes, result["stderr"])
    try:
        stdout.decode("utf-8", errors="strict")
        stderr.decode("utf-8", errors="strict")
    except UnicodeError as error:
        raise TransportError("child output was not valid UTF-8") from error
    return stdout, stderr, cast(int, result["returncode"])


def run_json_process(command, *, input, cwd, env, timeout_seconds):
    """CompletedProcess-compatible boundary with bounded pipes and owned tree.

    Uses the same proven OS ownership/barrier mechanisms as FF's process
    runtime; CWP owns its module and never imports a neighbor repository.
    Timeout stderr retains progress for accounting, never a zero-usage claim.
    """
    try:
        result = run_bounded(list(command), input_bytes=input.encode("utf-8"),
            cwd=str(cwd), env=env, timeout_seconds=timeout_seconds,
            stderr_cap_bytes=1024 * 1024)
        stdout, stderr, code = result["stdout"], result["stderr"], result["returncode"]
    except ChildFailed as error:
        stdout, stderr, code = error.stdout, error.stderr, error.returncode
    except ChildTimeout as error:
        timeout = subprocess.TimeoutExpired(command, timeout_seconds,
            output=getattr(error, "stdout", b""), stderr=getattr(error, "stderr", b""))
        setattr(timeout, "provider_started", error.provider_started)
        raise timeout from error
    return subprocess.CompletedProcess(
        command,
        int(code) if isinstance(code, int) else 0,
        stdout=(stdout.decode("utf-8", errors="strict") if isinstance(stdout, (bytes, bytearray))
                else str(stdout)),
        stderr=(stderr.decode("utf-8", errors="replace") if isinstance(stderr, (bytes, bytearray))
                else str(stderr)),
    )
