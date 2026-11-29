"""A timed-out gate owns descendants before its scratch root is removed."""
import json
import os
import sys
import time

import pytest

from company_wiki._bounded_process import pid_is_alive
from tools import pre_push_gate as gate


@pytest.mark.windows_native
@pytest.mark.skipif(os.name != "nt", reason="Windows Job descendant lifetime regression")
def test_timeout_stops_the_owned_grandchild_before_return(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(gate, "PROJECT_ROOT", tmp_path)
    record, stop = tmp_path / "pid.json", tmp_path / "stop"
    # The descendant has no inherited output pipes, so waiting for EOF cannot
    # accidentally hide a leaked process. Its stop file also bounds RED cleanup.
    child = ("import os,time,pathlib; "
             f"record=pathlib.Path({str(record)!r}); "
             "pending=record.with_suffix('.pending'); pending.write_text(str(os.getpid())); "
             "os.replace(pending,record); "
             f"stop=pathlib.Path({str(stop)!r}); "
             "deadline=time.monotonic()+12; "
             "exec('while not stop.exists() and time.monotonic()<deadline: time.sleep(.02)')")
    parent = ("import subprocess,sys,time,pathlib; "
              f"p=subprocess.Popen([sys.executable,'-c',{child!r}],"
              "stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,"
              "creationflags=subprocess.CREATE_NO_WINDOW); "
              f"record=pathlib.Path({str(record)!r}); "
              "exec('while not record.exists(): time.sleep(.01)'); "
              "print('owned grandchild ready',flush=True); time.sleep(12)")
    # Use the installed interpreter directly for the outer parent; the child is
    # still a real additional process, independent of the venv launcher layer.
    executable = getattr(sys, "_base_executable", sys.executable)
    started = time.monotonic()
    try:
        # Cold Windows interpreter startup is part of the bound; leave enough
        # room to exercise an actual ready descendant, rather than timing out
        # before the fixture exists. Its own 12s lifetime must not mask a leak.
        assert gate._run([executable, "-c", parent], "owned timeout", timeout=8) == 124
        assert record.exists(), "the descendant must have started before timeout"
        pid = json.loads(record.read_text())
        assert not pid_is_alive(pid), "gate returned while its owned descendant was alive"
        assert time.monotonic() - started < 13
        output = capsys.readouterr().out
        assert "owned grandchild ready" in output and "timeout" in output
    finally:
        stop.write_text("stop")
        if record.exists():
            pid = json.loads(record.read_text())
            until = time.monotonic() + 3
            while pid_is_alive(pid) and time.monotonic() < until:
                time.sleep(.02)


def test_child_failure_keeps_actual_exit_code_and_diagnostic(capsys):
    assert gate._run([sys.executable, "-c",
                      "import sys;print('before failure');sys.stderr.write('failure detail');sys.exit(7)"],
                     "actual failure") == 7
    output = capsys.readouterr().out
    assert "before failure" in output and "failure detail" in output


@pytest.mark.parametrize("pipe", ["stdout", "stderr"])
def test_noisy_success_retains_tail_without_changing_actual_exit(monkeypatch, capsys, pipe):
    monkeypatch.setattr(gate, "STDOUT_LOG_TAIL_BYTES", 4096)
    monkeypatch.setattr(gate, "STDERR_LOG_TAIL_BYTES", 4096)
    code = (f"import sys;stream=sys.{pipe};stream.write('x'*8192);"
            "stream.write('final progress\\n');stream.flush()")
    assert gate._run([sys.executable, "-c", code], "noisy success", timeout=4) == 0
    assert "FAILED" not in capsys.readouterr().out


@pytest.mark.windows_native
@pytest.mark.skipif(os.name != "nt", reason="Windows launcher and open-file deletion regression")
def test_venv_timeout_releases_descendant_file_before_scratch_cleanup(tmp_path, monkeypatch):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    record = tmp_path / "owned.pid"
    stop = tmp_path / "stop"
    monkeypatch.setattr(gate, "PROJECT_ROOT", checkout)
    run = gate._run
    monkeypatch.setattr(gate, "_run", lambda cmd, label, **kwargs:
                        run(cmd, label, **{**kwargs, "timeout": 8}))
    child = ("import os,pathlib,time,sys; "
             "held=open(sys.argv[1],'w'); "
             f"record=pathlib.Path({str(record)!r}); "
             "pending=record.with_suffix('.pending'); pending.write_text(str(os.getpid())); "
             "os.replace(pending,record); "
             f"stop=pathlib.Path({str(stop)!r}); "
             "deadline=time.monotonic()+12; "
             "exec('while not stop.exists() and time.monotonic()<deadline: time.sleep(.02)')")
    parent = ("import pathlib,subprocess,sys,time; "
              "scratch=pathlib.Path(sys.argv[sys.argv.index('--basetemp')+1]); "
              f"p=subprocess.Popen([sys.executable,'-c',{child!r},str(scratch/'held.txt')],"
              "creationflags=subprocess.CREATE_NO_WINDOW); "
              "p.wait()")
    try:
        assert gate._run_pytest_gate([sys.executable, "-c", parent], "scratch timeout") == 124
        assert record.exists()
        assert not pid_is_alive(int(record.read_text()))
        assert not list(checkout.iterdir())
    finally:
        stop.write_text("stop")
        if record.exists():
            until = time.monotonic() + 3
            while pid_is_alive(int(record.read_text())) and time.monotonic() < until:
                time.sleep(.02)


def test_cleanup_waits_for_removed_job_member_handles_before_return(monkeypatch):
    """The kernel can remove a member before its process handle signals exit."""
    from types import SimpleNamespace

    from company_wiki import _bounded_process, _process_tree

    job_handle = 50
    child_pid, child_handle = 123, 150
    trace = []
    exit_requested = False

    def query_job(handle, info_class, buffer, _size, _written):
        assert handle == job_handle and info_class == 3
        members = buffer._obj
        members.assigned = members.used = int(not exit_requested)
        if not exit_requested:
            members.identifiers[0] = child_pid
        return True

    def open_process(access, inherit, pid):
        assert access & 0x00100000 and not inherit
        assert pid == child_pid
        trace.append(("opened", child_handle))
        return child_handle

    def in_job(handle, job, result):
        assert handle == child_handle and job == job_handle
        result._obj.value = True
        return True

    def terminate(handle, _code):
        nonlocal exit_requested
        assert handle == job_handle
        trace.append(("terminated", handle))
        exit_requested = True
        return True

    def wait_handle(handle, milliseconds):
        assert handle == child_handle and 0 < milliseconds <= 2500
        assert exit_requested
        trace.append(("wait", handle))
        return 0  # WAIT_OBJECT_0

    def close(handle):
        trace.append(("closed", handle))
        return True

    kernel = SimpleNamespace(
        CreateJobObjectW=lambda *_: job_handle,
        SetInformationJobObject=lambda *_: True,
        AssignProcessToJobObject=lambda *_: True,
        QueryInformationJobObject=query_job,
        OpenProcess=open_process,
        IsProcessInJob=in_job,
        TerminateJobObject=terminate,
        WaitForSingleObject=wait_handle,
        CloseHandle=close,
    )
    monkeypatch.setattr(_process_tree, "_kernel", lambda: kernel)
    job = _process_tree.WindowsJob(41)
    root = SimpleNamespace(poll=lambda: 0, wait=lambda **_: 0, stdin=None, stdout=None, stderr=None)

    _bounded_process._cleanup(root, job, SimpleNamespace(threads=()))

    assert trace[:3] == [
        ("opened", child_handle),
        ("terminated", job_handle),
        ("wait", child_handle),
    ]
    assert set(trace[3:]) == {("closed", child_handle), ("closed", job_handle)}
