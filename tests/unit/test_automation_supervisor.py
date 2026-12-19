"""RED-first contracts for process topology, role isolation and bounded logs."""

from __future__ import annotations

from pathlib import Path

import pytest


def _modules():
    from company_wiki.automation import supervisor, worker_process

    return supervisor, worker_process


def test_profiles_have_exactly_one_model_slot_and_bounded_total_workers() -> None:
    supervisor, _ = _modules()

    assert [(slot.role, slot.ordinal) for slot in supervisor.profile_slots("P1")] == [
        ("mixed", 1)
    ]
    assert [(slot.role, slot.ordinal) for slot in supervisor.profile_slots("P2")] == [
        ("compute", 1),
        ("model", 1),
    ]
    assert [(slot.role, slot.ordinal) for slot in supervisor.profile_slots("P4")] == [
        ("compute", 1),
        ("compute", 2),
        ("compute", 3),
        ("model", 1),
    ]
    for profile in ("P1", "P2", "P4"):
        slots = supervisor.profile_slots(profile)
        assert sum(slot.role in {"model", "mixed"} for slot in slots) == 1
        assert len(slots) == int(profile[1:])


def test_compute_runtime_rejects_model_client_and_model_job_types() -> None:
    _, worker_process = _modules()
    from company_wiki.automation.registry import create_default_registry
    from company_wiki.automation.worker import HandlerExecutor

    runtime = worker_process.WorkerRuntime(
        registry=create_default_registry(),
        executor=HandlerExecutor(),
        model_client=object(),
    )
    with pytest.raises(ValueError, match="compute.*model client"):
        worker_process.validate_runtime(
            runtime, role="compute", allowed_job_types=("timer.execute_step",)
        )

    runtime = worker_process.WorkerRuntime(
        registry=create_default_registry(), executor=HandlerExecutor()
    )
    with pytest.raises(ValueError, match="compute.*LLM"):
        worker_process.validate_runtime(
            runtime,
            role="compute",
            allowed_job_types=("source.narrative_summarize",),
        )


def test_model_runtime_rejects_compute_job_types() -> None:
    _, worker_process = _modules()
    from company_wiki.automation.registry import create_default_registry
    from company_wiki.automation.worker import HandlerExecutor

    runtime = worker_process.WorkerRuntime(
        registry=create_default_registry(),
        executor=HandlerExecutor(),
        model_client=object(),
    )
    with pytest.raises(ValueError, match="model.*non-LLM"):
        worker_process.validate_runtime(
            runtime, role="model", allowed_job_types=("timer.execute_step",)
        )


def test_bounded_log_writer_never_exceeds_cap(tmp_path: Path) -> None:
    _, worker_process = _modules()
    path = tmp_path / "worker.stdout.log"
    writer = worker_process.BoundedLogWriter(path, max_bytes=64)

    writer.write("a" * 40)
    writer.write("b" * 80)
    writer.flush()

    assert path.stat().st_size == 64
    assert path.read_bytes() == b"b" * 64


def test_bounded_log_writer_preserves_bounded_tail_across_worker_restart(
    tmp_path: Path,
) -> None:
    _, worker_process = _modules()
    path = tmp_path / "worker.stderr.log"
    first = worker_process.BoundedLogWriter(path, max_bytes=32)
    first.write("first-crash\n")

    restarted = worker_process.BoundedLogWriter(path, max_bytes=32)
    restarted.write("second-start\n")

    assert path.read_text(encoding="utf-8") == "first-crash\nsecond-start\n"


def test_bounded_log_writer_appends_and_rotates_without_full_file_rewrite(
    tmp_path: Path,
) -> None:
    _, worker_process = _modules()
    path = tmp_path / "worker.stdout.log"
    rotated = tmp_path / "worker.stdout.log.1"
    writer = worker_process.BoundedLogWriter(path, max_bytes=32)

    writer.write("line-1\n")
    writer.write("line-2\n")
    assert not rotated.exists()
    assert path.read_text(encoding="utf-8") == "line-1\nline-2\n"

    # Next write overflows 32 bytes -> rotates active file to .1 and starts fresh active log.
    writer.write("line-3-overflow-trigger!\n")
    assert rotated.exists()
    assert rotated.read_text(encoding="utf-8") == "line-1\nline-2\n"
    assert path.read_text(encoding="utf-8") == "line-3-overflow-trigger!\n"
    assert path.stat().st_size <= 32

    # Multi-byte UTF-8 truncation on single oversized write never splits a code point.
    writer.write("中文日志" * 10)
    decoded = path.read_bytes().decode("utf-8")
    assert decoded.endswith("中文日志")
    assert path.stat().st_size <= 32

