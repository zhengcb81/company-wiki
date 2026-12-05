"""Bounded owner-side lifecycle events, separate from F4 observations."""
from __future__ import annotations


from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import re
from typing import Any

from . import __version__
from .diagnostic_logging import append_diagnostic_routes
from .diagnostic_redaction import redact_text
from .file_mutex import win32_filesystem_path
from .runtime_feedback_values import OWNER, logical_observation_ref, observation_stem
from .wire_json import parse_json

_logger = logging.getLogger(__name__)

__all__ = [
    "default_state_root", "delivery_overrides", "diagnostic_paths", "implementation_digest", "input_reference",
    "read_trace", "subprocess_environment", "write_event",
]

_PREFIX = "runtime-event "
_ERROR_FRAME = re.compile(
    rb"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z ERROR company_wiki\.feedback_host operation outcome ([^ ]+) "
)
_DIAGNOSTIC = re.compile(r"feedback-[a-f0-9]{32}\.diagnostic\.json")
_REFERENCE_FIELDS = frozenset({
    "run_id", "attempt_id", "observation_attempt_id", "related_run_id", "input_ref", "source_id",
})


def delivery_overrides(root: Path | None = None) -> tuple[Path | None, Path | None]:
    """Resolve an invocation's sidecar and inbox without storing its scope."""
    if root is not None:
        return None, root / "observations"
    sidecar = os.getenv("RESEARCH_FEEDBACK_OUT")
    inbox = os.getenv("RESEARCH_FEEDBACK_DIR")
    return Path(sidecar) if sidecar else None, Path(inbox) if inbox else None


def subprocess_environment(root: Path | None = None) -> dict[str, str]:
    """Construct a child environment for an optional isolated diagnostic root."""
    environment = dict(os.environ)
    if root is not None:
        environment.update(
            LOCALAPPDATA=str(root), XDG_STATE_HOME=str(root),
            RESEARCH_FEEDBACK_DIR=str(root / "observations"),
        )
        environment.pop("RESEARCH_FEEDBACK_OUT", None)
    return environment


def default_state_root(root: Path | None = None) -> Path:
    if root is not None:
        return root / OWNER
    state = os.getenv("LOCALAPPDATA") if os.name == "nt" else os.getenv("XDG_STATE_HOME")
    return (Path(state) if state else Path.home() / ".local" / "state") / OWNER


def diagnostic_paths(filename: str, root: Path | None = None) -> tuple[Path, ...]:
    """Select the configured owner paths in write and cold-read order."""
    sidecar, inbox = delivery_overrides(root)
    roots: list[Path] = []
    if sidecar is not None:
        roots.append(sidecar.parent)
    if inbox is not None:
        roots.append(inbox if inbox.is_file() else inbox.parent)
    try:
        default_root: Path | None = default_state_root(root)
    except (OSError, RuntimeError, ValueError):
        default_root = None
    if default_root is not None:
        roots.append(default_root)
    return tuple(dict.fromkeys(win32_filesystem_path(root / "logs" / filename) for root in roots))


def _trace_paths(root: Path | None = None) -> tuple[Path, ...]:
    return diagnostic_paths("runtime_events.log", root)


@lru_cache(maxsize=128)
def implementation_digest(source_file: str) -> str | None:
    try:
        return sha256(Path(source_file).read_bytes()).hexdigest()
    except (OSError, ValueError):
        return None


def input_reference(value: Path) -> str | None:
    """Record a stable file reference without storing an input path or contents."""
    try:
        return "sha256:" + sha256(os.fsencode(value.absolute())).hexdigest()
    except (OSError, ValueError):
        return None


def write_event(
    operation: str, run: str, attempt: str, step: str, status: str, *,
    source_file: str,
    diagnostic_root: Path | None = None,
    input_ref: str | None = None,
    source_id: str | None = None,
    related_run_id: str | None = None,
    details_ref: str | None = None,
    observation_attempt_id: str | None = None,
    observation_step_id: str | None = None,
    exit_code: int | None = None,
    on_loss: Callable[[], None] | None = None,
) -> bool:
    """Append a safe owner event without projecting normal work into the F4 inbox."""
    event: dict[str, Any] = {
        "at_utc": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
        "owner": OWNER, "run_id": logical_observation_ref(run),
        "attempt_id": logical_observation_ref(attempt),
        "operation": operation, "step": step, "status": status,
        "package_version": __version__, "implementation_sha256": implementation_digest(source_file),
    }
    optional = {
        "input_ref": input_ref, "source_id": source_id,
        "related_run_id": related_run_id, "details_ref": details_ref,
        "observation_attempt_id": observation_attempt_id,
    }
    event.update({key: logical_observation_ref(value) for key, value in optional.items() if value})
    if observation_step_id:
        event["observation_step_id"] = redact_text(observation_step_id)
    if exit_code is not None:
        event["exit_code"] = exit_code
    text = _PREFIX + json.dumps(event, sort_keys=True, ensure_ascii=True)
    return append_diagnostic_routes(_trace_paths(diagnostic_root), text, on_loss=on_loss)


def _diagnostic_value(value: Any) -> Any:
    if isinstance(value, dict):
        return _safe_record(value)
    if isinstance(value, list):
        return [_diagnostic_value(item) for item in value]
    return redact_text(value)


def _safe_record(record: dict[str, Any]) -> dict[str, Any]:
    # Canonicalize the same coordinates used by new writers and by the
    # reader's selector. The historical file and its detail locator stay put.
    return {
        key: logical_observation_ref(value)
        if key in _REFERENCE_FIELDS and isinstance(value, str) else _diagnostic_value(value)
        for key, value in record.items()
    }


def _project_record(record: dict[str, Any]) -> dict[str, Any] | None:
    try:
        return _safe_record(record)
    except RecursionError:
        # A malformed retained record must not hide other verified evidence.
        return None


def _retained_events(path: Path) -> list[dict[str, Any]]:
    items = []
    with path.open(encoding="utf-8", errors="replace") as trace:
        for line in trace:
            _, marker, data = line.partition(_PREFIX)
            if not marker:
                continue
            try:
                event = json.loads(data)
            except (ValueError, RecursionError):
                continue
            if (isinstance(event, dict) and event.get("owner") == OWNER
                    and all(isinstance(event.get(key), str)
                            for key in ("at_utc", "run_id", "attempt_id", "operation", "step", "status"))):
                if (projected := _project_record(event)) is not None:
                    items.append(projected)
    return items


def _observation_folders() -> tuple[Path, ...]:
    sidecar, inbox = delivery_overrides()
    paths = [path for path in (sidecar.parent if sidecar else None, inbox) if path is not None]
    try:
        default_dir: Path | None = default_state_root() / "observations"
    except (OSError, RuntimeError, ValueError):
        default_dir = None
    if default_dir is not None:
        paths.append(default_dir)
    return tuple(dict.fromkeys(win32_filesystem_path(path) for path in paths))


def _record_object(data: bytes, *, encoding: str = "utf-8") -> dict[str, Any] | None:
    try:
        value = parse_json(data.decode(encoding))
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _read_object(path: Path, *, jsonl: bool = False) -> dict[str, Any] | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if jsonl and not data.endswith(b"\n"):
        return None
    return _record_object(data, encoding="utf-8" if jsonl else "utf-8-sig")


def _matches_owner_run(
    packet: dict[str, Any] | None, run_id: str, attempt_id: str | None,
) -> bool:
    return (packet is not None and packet.get("owner") == OWNER and packet.get("run_id") == run_id
            and isinstance(attempt := packet.get("attempt_id"), str) and bool(attempt)
            and (attempt_id is None or attempt == attempt_id))


def _detail_reference(detail: dict[str, Any], status: str) -> str | None:
    run, attempt, step = (detail.get(key) for key in ("run_id", "attempt_id", "step_id"))
    if (detail.get("owner") != OWNER or not isinstance(run, str) or not run
            or not isinstance(attempt, str) or not attempt or not isinstance(step, str) or not step
            or not isinstance(detail.get("reason"), str) or not isinstance(detail.get("exceptions"), list)):
        return None
    return observation_stem(run, attempt, step, status) + ".diagnostic.json"


def _read_bound_detail(
    path: Path, *, run_id: str, attempt_id: str | None, status: str, step_id: str | None = None,
    legacy_event: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    detail = _read_object(path)
    if detail is None or (reference := _detail_reference(detail, status)) is None:
        return None
    if (reference == path.name and _matches_owner_run(detail, run_id, attempt_id)
            and (step_id is None or detail["step_id"] == step_id)):
        return _project_record(detail)
    # Older invocation records can use their own caller coordinates and
    # opaque detail locator. Verify the original caller, attempt and step.
    if (legacy_event is not None
            and logical_observation_ref(detail["run_id"]) == legacy_event["run_id"]
            and logical_observation_ref(detail["attempt_id"]) == legacy_event["attempt_id"]
            and detail["step_id"] == legacy_event["operation"]):
        return _project_record(detail)
    return None


def _recover_observation(
    row: dict[str, Any] | None, folder: Path, run_id: str, attempt_id: str | None,
    known: dict[str, dict[str, Any]], *, marker_path: Path | None = None,
    marker: dict[str, Any] | None = None,
) -> None:
    if row is None or not _matches_owner_run(row, run_id, attempt_id):
        return
    if row.get("schema_version") != "feedback-observation/1" or row.get("check_id") != "operation-outcome":
        return
    step, status = row.get("step_id"), row.get("actual")
    if not isinstance(step, str) or not step or not isinstance(status, str) or not status:
        return
    stem = observation_stem(run_id, row["attempt_id"], step, status)
    ref = stem + ".diagnostic.json"
    if row.get("details_ref") != ref or ref in known:
        return
    identity = {key: row[key] for key in ("owner", "run_id", "attempt_id", "step_id")}
    if marker_path is not None and (
        marker_path.stem != stem or marker is None or "host_process" in marker
        or any(marker.get(key) != value for key, value in identity.items())
    ):
        return
    if (detail := _read_bound_detail(folder / ref, run_id=run_id, attempt_id=row["attempt_id"],
                                     status=status, step_id=step)) is not None:
        known[ref] = detail


def _event_binding(event: dict[str, Any]) -> tuple[str, str, str | None, str | None] | None:
    original_run = event.get("related_run_id", event["run_id"])
    if not isinstance(original_run, str):
        return None
    if "observation_attempt_id" in event or "observation_step_id" in event:
        attempt, step = event.get("observation_attempt_id"), event.get("observation_step_id")
        if not isinstance(attempt, str) or not attempt or not isinstance(step, str) or not step:
            return None
        # Independent occurrence coordinates can recover a missing or misdirected pointer.
        ref = observation_stem(original_run, attempt, step, event["status"]) + ".diagnostic.json"
        return ref, original_run, attempt, step

    # Older events can refer to a different business attempt. Their original
    # occurrence was kept in the stable sidecar locator, with no separate IDs.
    legacy_ref = event.get("details_ref")
    if isinstance(legacy_ref, str) and _DIAGNOSTIC.fullmatch(legacy_ref):
        return legacy_ref, original_run, None, None
    return None


def _native_error_records(path: Path) -> Iterator[tuple[str, dict[str, Any]]]:
    try:
        with path.open("rb") as stream:
            for line in stream:
                match = _ERROR_FRAME.match(line)
                if match is None or not line.endswith(b"\n"):
                    continue
                if (detail := _record_object(line[match.end():])) is not None:
                    status = match.group(1).decode("ascii", errors="replace")
                    if (ref := _detail_reference(detail, status)) is not None:
                        yield ref, detail
    except OSError:
        return


def _add_native_error_records(
    run_id: str, attempt_id: str | None, event_refs: set[str], known: dict[str, dict[str, Any]],
) -> None:
    for current in diagnostic_paths("runtime_errors.log"):
        for path in (current.with_name(current.name + ".1"), current):
            for ref, detail in _native_error_records(path):
                invocation_run = detail.pop("invocation_run_id", None)
                invocation_attempt = detail.pop("invocation_attempt_id", None)
                matches_invocation = invocation_run == run_id and (
                    attempt_id is None or invocation_attempt == attempt_id
                )
                if (ref not in known and (ref in event_refs or matches_invocation
                                          or _matches_owner_run(detail, run_id, attempt_id))
                        and (projected := _project_record(detail)) is not None):
                    known[ref] = projected


def _details(
    events: list[dict[str, Any]], run_id: str, attempt_id: str | None,
) -> list[dict[str, Any]]:
    folders = _observation_folders()
    known: dict[str, dict[str, Any]] = {}
    event_refs: set[str] = set()
    for event in events:
        binding = _event_binding(event)
        if binding is None:
            continue
        ref, original_run, original_attempt, original_step = binding
        event_refs.add(ref)
        if ref in known:
            continue
        for folder in folders:
            detail = _read_bound_detail(
                folder / ref, run_id=original_run, attempt_id=original_attempt,
                status=event["status"], step_id=original_step,
                legacy_event=event if original_attempt is None and original_step is None else None,
            )
            if detail is not None:
                known[ref] = detail
                break

    # A surviving owner observation is independent of the local event journal.
    # Read it without fabricating lifecycle events or acknowledging delivery.
    sidecar, _ = delivery_overrides()
    if sidecar is not None:
        sidecar = win32_filesystem_path(sidecar)
        try:
            with sidecar.open("rb") as stream:
                for line in stream:
                    if line.endswith(b"\n"):
                        _recover_observation(_record_object(line), sidecar.parent, run_id, attempt_id, known)
        except OSError as exc:
            _logger.debug("runtime_journal sidecar unreadable during trace recovery: %s", type(exc).__name__)
    for folder in folders:
        try:
            for path in folder.glob("feedback-*.ready"):
                marker = _read_object(path)
                if _matches_owner_run(marker, run_id, attempt_id):
                    row = _read_object(path.with_suffix(".jsonl"), jsonl=True)
                    _recover_observation(row, folder, run_id, attempt_id, known,
                                         marker_path=path, marker=marker)
        except OSError:
            continue
    _add_native_error_records(run_id, attempt_id, event_refs, known)
    return list(known.values())


def read_trace(run_id: str, *, attempt_id: str | None = None) -> dict[str, Any]:
    """Cold-read retained events by original correlation or related business run."""
    run_id = logical_observation_ref(run_id)
    attempt_id = logical_observation_ref(attempt_id) if attempt_id is not None else None
    records: list[dict[str, Any]] = []
    unreachable = 0
    for current in _trace_paths():
        for path in (current.with_name(current.name + ".1"), current):
            try:
                records.extend(_retained_events(path))
            except FileNotFoundError:
                continue
            except OSError:
                unreachable += 1
    related = {(record.get("run_id"), record.get("attempt_id")) for record in records
               if record.get("related_run_id") == run_id or record.get("run_id") == run_id}
    events = [record for record in records
              if (record.get("run_id"), record.get("attempt_id")) in related
              and (attempt_id is None or record.get("attempt_id") == attempt_id)]
    events.sort(key=lambda record: record["at_utc"])
    diagnostics = _details(events, run_id, attempt_id)
    return {
        "status": "available" if events or diagnostics else "unavailable" if unreachable else "not_found",
        "run_id": run_id, "attempt_id": attempt_id, "events": events, "diagnostics": diagnostics,
    }
