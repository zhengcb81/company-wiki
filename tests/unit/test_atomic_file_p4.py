"""Phase-4 atomic file guarantees: fsync ordering, retry bounds, directory fast-fail, cleanup."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from company_wiki.atomic_file import atomic_output, atomic_replace


def test_atomic_output_fsyncs_before_replace(tmp_path, monkeypatch):
    target = tmp_path / "durable.json"
    events: list[str] = []
    real_fsync = os.fsync
    real_replace = os.replace

    def tracked_fsync(fd: int) -> None:
        events.append("fsync")
        real_fsync(fd)

    def tracked_replace(src: str, dst: str) -> None:
        events.append("replace")
        real_replace(src, dst)

    monkeypatch.setattr(os, "fsync", tracked_fsync)
    monkeypatch.setattr(os, "replace", tracked_replace)

    with atomic_output(target, mode="w", encoding="utf-8", sync=True) as stream:
        stream.write('{"ok":true}\n')

    assert events == ["fsync", "replace"]
    assert target.read_text(encoding="utf-8") == '{"ok":true}\n'
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize("winerror", [5, 32, 33])
def test_atomic_replace_retries_transient_winerror_codes(tmp_path, monkeypatch, winerror):
    stage = tmp_path / "stage.tmp"
    stage.write_bytes(b"payload")
    target = tmp_path / "target.bin"
    target.write_bytes(b"previous")
    attempts: list[tuple[str, str]] = []
    sleeps: list[float] = []
    real_replace = os.replace

    def flaky_replace(src: str, dst: str) -> None:
        attempts.append((src, dst))
        if len(attempts) < 3:
            err = PermissionError("transient lock")
            err.winerror = winerror
            raise err
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", flaky_replace)
    monkeypatch.setattr("company_wiki._atomic_file.time.sleep", sleeps.append)

    atomic_replace(stage, target)

    assert len(attempts) == 3
    assert sleeps == [0.005, 0.010]
    assert target.read_bytes() == b"payload"
    assert not stage.exists()


def test_winerror_5_on_existing_directory_fails_immediately_without_sleeping(tmp_path, monkeypatch):
    target_dir = tmp_path / "existing-dir"
    target_dir.mkdir()
    attempts: list[int] = []
    sleeps: list[float] = []

    def access_denied(src: str, dst: str) -> None:
        attempts.append(1)
        err = PermissionError("access denied on directory target")
        err.winerror = 5
        raise err

    monkeypatch.setattr(os, "replace", access_denied)
    monkeypatch.setattr("company_wiki._atomic_file.time.sleep", sleeps.append)

    with pytest.raises(PermissionError, match="access denied on directory target"):
        with atomic_output(target_dir, mode="wb", sync=True) as stream:
            stream.write(b"cannot overwrite dir")

    assert len(attempts) == 1
    assert sleeps == []
    assert list(tmp_path.iterdir()) == [target_dir]


@pytest.mark.parametrize("winerror", [None, 2, 13, 183])
def test_non_transient_or_posix_permission_error_fails_immediately(tmp_path, monkeypatch, winerror):
    target = tmp_path / "target.bin"
    attempts: list[int] = []
    sleeps: list[float] = []

    def denied(src: str, dst: str) -> None:
        attempts.append(1)
        err = PermissionError("permanent denial")
        if winerror is not None:
            err.winerror = winerror
        raise err

    monkeypatch.setattr(os, "replace", denied)
    monkeypatch.setattr("company_wiki._atomic_file.time.sleep", sleeps.append)

    with pytest.raises(PermissionError, match="permanent denial"):
        with atomic_output(target, mode="wb", sync=True) as stream:
            stream.write(b"data")

    assert len(attempts) == 1
    assert sleeps == []
    assert list(tmp_path.iterdir()) == []


def test_mid_write_exception_cleans_stage_and_preserves_existing_target(tmp_path):
    target = tmp_path / "existing.txt"
    target.write_text("original", encoding="utf-8")

    with pytest.raises(RuntimeError, match="abort mid-write"):
        with atomic_output(target, mode="w", encoding="utf-8", sync=True) as stream:
            stream.write("partial")
            raise RuntimeError("abort mid-write")

    assert target.read_text(encoding="utf-8") == "original"
    assert list(tmp_path.iterdir()) == [target]


def test_atomic_output_fails_fast_on_permission_error_even_when_os_access_writable(
    tmp_path, monkeypatch
):
    import time

    target = tmp_path / "obs.json"
    attempts: list[str] = []

    def deny_open(path, flags, mode=0o777):
        attempts.append(str(path))
        err = PermissionError("low-IL access denied")
        err.winerror = 5
        raise err

    with monkeypatch.context() as mp:
        mp.setattr(os, "open", deny_open)
        mp.setattr(os, "access", lambda path, mode: True)
        started = time.monotonic()
        with pytest.raises(PermissionError, match="low-IL access denied"):
            with atomic_output(target, mode="wb", sync=True) as stream:
                stream.write(b"never reached")
        elapsed = time.monotonic() - started

    assert len(attempts) == 1
    assert elapsed < 1.0
    assert list(tmp_path.iterdir()) == []


def test_atomic_output_retries_stage_file_exists_collision_and_succeeds(
    tmp_path, monkeypatch
):
    target = tmp_path / "retried.json"
    attempts: list[str] = []
    real_open = os.open

    def collide_once(path, flags, mode=0o777):
        attempts.append(str(path))
        if len(attempts) == 1:
            raise FileExistsError("stage collision")
        return real_open(path, flags, mode)

    with monkeypatch.context() as mp:
        mp.setattr(os, "open", collide_once)
        with atomic_output(target, mode="w", encoding="utf-8", sync=True) as stream:
            stream.write('{"retried":true}\n')

    assert len(attempts) == 2
    assert attempts[0] != attempts[1]
    assert target.read_text(encoding="utf-8") == '{"retried":true}\n'
    assert list(tmp_path.iterdir()) == [target]


def test_atomic_output_retries_permission_error_only_for_existing_directory_collision(
    tmp_path, monkeypatch
):
    target = tmp_path / "dir-collision.bin"
    attempts: list[str] = []
    real_open = os.open
    real_isdir = os.path.isdir

    def collide_with_dir_once(path, flags, mode=0o777):
        attempts.append(str(path))
        if len(attempts) == 1:
            raise PermissionError("collided with directory")
        return real_open(path, flags, mode)

    with monkeypatch.context() as mp:
        mp.setattr(os, "open", collide_with_dir_once)
        mp.setattr(
            os.path,
            "isdir",
            lambda p: True if attempts and str(p) == attempts[0] else real_isdir(p),
        )
        with atomic_output(target, mode="wb", sync=True) as stream:
            stream.write(b"after-dir-collision")

    assert len(attempts) == 2
    assert target.read_bytes() == b"after-dir-collision"
    assert list(tmp_path.iterdir()) == [target]


def test_atomic_output_closes_fd_and_unlinks_stage_when_fdopen_fails(
    tmp_path, monkeypatch
):
    target = tmp_path / "fdopen-fail.bin"
    opened_fds: list[int] = []
    closed_fds: list[int] = []
    real_open = os.open
    real_close = os.close

    def tracked_open(path, flags, mode=0o777):
        fd = real_open(path, flags, mode)
        opened_fds.append(fd)
        return fd

    def tracked_close(fd):
        closed_fds.append(fd)
        return real_close(fd)

    def broken_fdopen(fd, *args, **kwargs):
        raise RuntimeError("fdopen exploded")

    with monkeypatch.context() as mp:
        mp.setattr(os, "open", tracked_open)
        mp.setattr(os, "close", tracked_close)
        mp.setattr(os, "fdopen", broken_fdopen)
        with pytest.raises(RuntimeError, match="fdopen exploded"):
            with atomic_output(target, mode="wb") as stream:
                stream.write(b"never reached")

    assert len(opened_fds) == 1
    assert opened_fds[0] in closed_fds
    assert list(tmp_path.iterdir()) == []


def test_config_local_ocr_resolves_model_dir_without_importing_rapidocr(tmp_path, monkeypatch):
    import importlib.util
    import json
    import sys

    from company_wiki.source_catalog.narrative_normalization import (
        NarrativeNormalization,
        resolve_local_ocr_snapshot,
    )

    repo_ocr = Path(__file__).resolve().parents[2] / "config" / "local_ocr.json"
    raw_text = repo_ocr.read_text(encoding="utf-8")
    assert "Miniconda" not in raw_text
    assert "${CWP_OCR_MODEL_DIR}" in raw_text

    payload = json.loads(raw_text)
    override_dir = tmp_path / "custom-models"
    monkeypatch.setenv("CWP_OCR_MODEL_DIR", str(override_dir))
    resolved = resolve_local_ocr_snapshot(payload)
    for role in ("det", "cls", "rec"):
        model_path = Path(resolved["models"][role]["path"])
        assert model_path.parent == override_dir
        assert model_path.suffix == ".onnx"

    monkeypatch.delenv("CWP_OCR_MODEL_DIR", raising=False)
    fake_pkg = tmp_path / "pkg_rapidocr"
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name: importlib.util.spec_from_loader(
            "rapidocr",
            loader=None,
            origin=str(fake_pkg / "__init__.py"),
        )
        if name == "rapidocr"
        else None,
    )
    # Auto-discovery via module spec never imports rapidocr itself.
    monkeypatch.delitem(sys.modules, "rapidocr", raising=False)
    auto_resolved = resolve_local_ocr_snapshot(payload)
    assert "rapidocr" not in sys.modules
    assert Path(auto_resolved["models"]["det"]["path"]).parent == fake_pkg / "models"

    # Project loader resolves from config/local_ocr.json and keeps pathless identity.
    project = tmp_path / "proj"
    (project / "config").mkdir(parents=True)
    (project / "config" / "local_ocr.json").write_text(raw_text, encoding="utf-8")
    port = NarrativeNormalization.from_project(project, enabled=True)
    assert port.config is not None
    assert Path(port.config.det.path).parent == fake_pkg / "models"
