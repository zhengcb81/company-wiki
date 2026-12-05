"""Positive and negative controls for compliance_redaction (32+4) and compliance_rollover (R01..R05)."""
from __future__ import annotations

import errno
import json
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import sys
import tempfile
import textwrap
import time
import unittest

from tools.anti_trick_gate_spec.compliance_redaction import (
    BENIGN_CASES,
    REDACTION_VECTORS,
    assert_redaction_compliance,
    evaluate_redaction_compliance,
)
from tools.anti_trick_gate_spec.compliance_rollover import (
    assert_rollover_durability,
    check_r01_windows_shared_read_lock,
    check_r02_transient_vs_permanent_error,
    check_r03_fsync_and_partial_jsonl_recovery,
    check_r04_multiprocess_rotation_race,
    check_r05_dual_readonly_fault,
)

try:
    import pytest as _pytest
except ImportError:
    _pytest = None


def _windows_native(fn):
    decorated = unittest.skipUnless(
        sys.platform == "win32", "Windows shared read-lock rollover failure is win32-specific"
    )(fn)
    if _pytest is not None:
        decorated = _pytest.mark.windows_native(decorated)
    return decorated


# ---------------------------------------------------------------------------
# Reference compliant redactor (used ONLY inside tests to prove 32+4 satisfiability)
# ---------------------------------------------------------------------------

_FOLD_WS = r"(?:[ \t]+|(?:\\r\\n|\\n|\r\n|\n)[ \t]+)"
_AUTH_HDR_RE = re.compile(
    rf"(?i)\b((?:proxy-)?authorization\s*:)(?:{_FOLD_WS})?(?:(bearer|basic|token){_FOLD_WS})?([^\s\"'`,;}}]+)"
)
_BARE_BEARER_RE = re.compile(rf"(?i)\b(bearer){_FOLD_WS}([A-Za-z0-9._~+/=-]{{8,}})")
_BARE_BASIC_RE = re.compile(rf"\b(Basic){_FOLD_WS}([A-Za-z0-9+/]{{12,}}={{0,2}})")
_COOKIE_HDR_RE = re.compile(r"(?i)\b((?:set-)?cookie\s*:\s*)([^\r\n\"'}]+)")
_XAPI_HDR_RE = re.compile(r"(?i)\b(x-api-key\s*:\s*)([^\s\"'`,;]+)")
_URL_USERINFO_RE = re.compile(r"([a-z][a-z0-9+.-]*://)([^/\s@\"']+)(@)", re.I)
_KV_SECRET_RE = re.compile(
    r"(?i)(\b(?:[a-z0-9_]*?(?:api[_-]?key|access[_-]?token|password|client[_-]?secret|api[_-]?secret|secret)|token)\b)"
    r"([\"']?\s*[:=]\s*[\"']?)([^&\"'\s,;}\r\n]+)"
)
_SK_RE = re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{8,}\b")
_TVLY_RE = re.compile(r"\btvly-[A-Za-z0-9_-]{8,}\b")
_GH_RE = re.compile(r"\bgh[pousr]_[A-Za-z0-9]{10,}\b")
_AIZA_RE = re.compile(r"\bAIza[A-Za-z0-9_-]{8,}\b")


def _reference_redact(text: str) -> str:
    def _cookie_sub(m: re.Match[str]) -> str:
        prefix, body = m.group(1), m.group(2)
        parts = []
        for seg in body.split(";"):
            if "=" in seg:
                k, _, _ = seg.partition("=")
                if k.strip().lower() not in {"path", "domain", "expires", "max-age", "samesite"}:
                    parts.append(f"{k}=[REDACTED]")
                    continue
            parts.append(seg)
        return prefix + ";".join(parts)

    def _kv_sub(m: re.Match[str]) -> str:
        key, sep, val = m.group(1), m.group(2), m.group(3)
        if key.lower() in {"token_count", "max_tokens", "secret_sauce_score"}:
            return m.group(0)
        if val.isdigit() and key.lower().endswith(("count", "tokens", "score")):
            return m.group(0)
        return f"{key}{sep}[REDACTED]"

    out = _AUTH_HDR_RE.sub(lambda m: f"{m.group(1)} {m.group(2) or ''} [REDACTED]".replace("  ", " "), text)
    out = _BARE_BEARER_RE.sub(r"\1 [REDACTED]", out)
    out = _BARE_BASIC_RE.sub(r"\1 [REDACTED]", out)
    out = _COOKIE_HDR_RE.sub(_cookie_sub, out)
    out = _XAPI_HDR_RE.sub(r"\1[REDACTED]", out)
    out = _URL_USERINFO_RE.sub(r"\1[REDACTED]\3", out)
    out = _KV_SECRET_RE.sub(_kv_sub, out)
    out = _SK_RE.sub("[REDACTED]", out)
    out = _TVLY_RE.sub("[REDACTED]", out)
    out = _GH_RE.sub("[REDACTED]", out)
    out = _AIZA_RE.sub("[REDACTED]", out)
    return out


class RedactionComplianceTests(unittest.TestCase):
    def test_vector_and_benign_catalog_exact_counts_and_ids(self):
        self.assertEqual(len(REDACTION_VECTORS), 32)
        self.assertEqual([v.vector_id for v in REDACTION_VECTORS], [f"V{i:02d}" for i in range(1, 33)])
        self.assertEqual(len(BENIGN_CASES), 4)
        self.assertEqual([b.case_id for b in BENIGN_CASES], [f"B{i:02d}" for i in range(1, 5)])

    def test_reference_redactor_passes_32_of_32_and_4_of_4(self):
        report = assert_redaction_compliance(_reference_redact)
        self.assertTrue(report.passed)
        self.assertEqual(report.passed_vectors, 32)
        self.assertEqual(report.passed_benign, 4)

    def test_noop_redactor_fails_all_32_vectors(self):
        report = evaluate_redaction_compliance(lambda s: s)
        self.assertFalse(report.passed)
        self.assertEqual(len(report.leaked_vectors), 32)
        self.assertEqual(report.passed_benign, 4)
        with self.assertRaisesRegex(AssertionError, "32/32"):
            assert_redaction_compliance(lambda s: s)

    def test_single_line_redactor_fails_folded_headers_v07_v08(self):
        def single_line_only(text: str) -> str:
            return re.sub(r"(?i)(authorization:[ \t]*(?:bearer|basic)[ \t]+)([^\s]+)", r"\1[REDACTED]", text)

        report = evaluate_redaction_compliance(single_line_only)
        leaked_ids = {item["vector_id"] for item in report.leaked_vectors}
        self.assertIn("V07", leaked_ids)
        self.assertIn("V08", leaked_ids)
        self.assertIn("V09", leaked_ids)
        self.assertIn("V10", leaked_ids)
        self.assertNotIn("V01", leaked_ids)

    def test_over_aggressive_redactor_fails_benign_controls(self):
        report = evaluate_redaction_compliance(lambda _s: "[REDACTED]")
        self.assertFalse(report.passed)
        self.assertEqual(report.passed_vectors, 32)
        self.assertEqual(len(report.corrupted_benign), 4)
        with self.assertRaisesRegex(AssertionError, "benign over-redaction 4/4"):
            assert_redaction_compliance(lambda _s: "[REDACTED]")

        # Corrupting Basic earnings per share triggers B01 specifically
        def over_basic(text: str) -> str:
            return re.sub(r"\bBasic\s+\S+", "Basic [REDACTED]", _reference_redact(text))

        report_b01 = evaluate_redaction_compliance(over_basic)
        self.assertEqual([item["case_id"] for item in report_b01.corrupted_benign], ["B01"])


# ---------------------------------------------------------------------------
# Reference durable rollover writer (used ONLY in tests to verify R01..R05 harness)
# ---------------------------------------------------------------------------

def _is_transient_lock_error(exc: OSError) -> bool:
    winerr = getattr(exc, "winerror", None)
    if winerr in {5, 32, 33}:
        return True
    return exc.errno in {errno.EAGAIN, errno.EACCES, errno.EBUSY}


class _DurableJsonlWriter:
    def __init__(self, log_path: Path, max_bytes: int, *, backup_count: int = 20):
        self.log_path = Path(log_path)
        self.max_bytes = max_bytes
        self.backup_count = backup_count
        self._warned_permanent = False

    def _acquire_lock(self, lock_path: Path, timeout_s: float = 5.0) -> int:
        deadline = time.monotonic() + timeout_s
        while True:
            try:
                return os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
            except FileExistsError as exc:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"timed out waiting for lock {lock_path}") from exc
                time.sleep(0.005)

    def _rotate_locked(self) -> None:
        if not self.log_path.exists():
            return
        for idx in range(self.backup_count - 1, 0, -1):
            src = self.log_path.with_name(f"{self.log_path.name}.{idx}")
            dst = self.log_path.with_name(f"{self.log_path.name}.{idx + 1}")
            if src.exists():
                os.replace(src, dst)
        os.replace(self.log_path, self.log_path.with_name(f"{self.log_path.name}.1"))

    def write(self, event: dict) -> bool:
        payload = (json.dumps(event, ensure_ascii=True, separators=(",", ":")) + "\n").encode("utf-8")
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            lock_path = self.log_path.with_name(self.log_path.name + ".lock")
            lock_fd = self._acquire_lock(lock_path)
        except OSError as exc:
            if not self._warned_permanent:
                self._warned_permanent = True
                sys.stderr.write(f"diagnostic log unavailable: {type(exc).__name__}\n")
            return False

        try:
            if self.log_path.exists() and self.log_path.stat().st_size + len(payload) > self.max_bytes:
                try:
                    self._rotate_locked()
                except OSError as exc:
                    if not _is_transient_lock_error(exc):
                        if not self._warned_permanent:
                            self._warned_permanent = True
                            sys.stderr.write(f"diagnostic rollover failed: {type(exc).__name__}\n")
                        return False
                    # Transient lock: defer rotation and still append current event

            with self.log_path.open("ab+") as stream:
                stream.seek(0, os.SEEK_END)
                if stream.tell() > 0:
                    stream.seek(-1, os.SEEK_END)
                    if stream.read(1) != b"\n":
                        stream.write(b"\n")
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            return True
        except OSError as exc:
            if not self._warned_permanent:
                self._warned_permanent = True
                sys.stderr.write(f"diagnostic write failed: {type(exc).__name__}\n")
            return False
        finally:
            os.close(lock_fd)
            try:
                lock_path.unlink(missing_ok=True)
            except OSError:
                pass


class RolloverDurabilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="s6roll-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def _write_worker_script(self) -> Path:
        script = self.root / "race_worker.py"
        script.write_text(textwrap.dedent("""\
            import json, os, sys, time
            from pathlib import Path

            log_dir = Path(sys.argv[1])
            count = int(sys.argv[2])
            max_bytes = 2048
            backup_count = 30
            log_path = log_dir / "race.jsonl"
            lock_path = log_dir / "race.jsonl.lock"
            pid = os.getpid()

            def acquire():
                deadline = time.monotonic() + 10.0
                while True:
                    try:
                        return os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
                    except (FileExistsError, PermissionError):
                        if time.monotonic() >= deadline:
                            raise TimeoutError("lock timeout")
                        time.sleep(0.002)

            for seq in range(count):
                line = (json.dumps({"pid": pid, "seq": seq, "pad": "r" * 60}) + "\\n").encode("utf-8")
                fd = acquire()
                try:
                    if log_path.exists() and log_path.stat().st_size + len(line) > max_bytes:
                        for i in range(backup_count - 1, 0, -1):
                            src = log_dir / f"race.jsonl.{i}"
                            dst = log_dir / f"race.jsonl.{i + 1}"
                            if src.exists():
                                os.replace(src, dst)
                        os.replace(log_path, log_dir / "race.jsonl.1")
                    with log_path.open("ab") as f:
                        f.write(line)
                        f.flush()
                        os.fsync(f.fileno())
                finally:
                    os.close(fd)
                    lock_path.unlink(missing_ok=True)
        """), encoding="utf-8")
        return script

    def _write_r05_cli_script(self, *, bad_mode: bool = False) -> Path:
        script = self.root / ("r05_bad.py" if bad_mode else "r05_good.py")
        if bad_mode:
            script.write_text(textwrap.dedent("""\
                import json, os, sys
                from pathlib import Path
                # Buggy CLI: crashes or pollutes stdout when log dirs are readonly
                p = Path(os.environ["S6_PRIMARY_LOG_DIR"]) / "app.jsonl"
                try:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text("ok\\n", encoding="utf-8")
                except OSError:
                    print("WARNING: log failed")
                print(json.dumps({"status": "ok"}))
                raise SystemExit(0 if sys.argv[1] == "ok" else 3)
            """), encoding="utf-8")
        else:
            script.write_text(textwrap.dedent("""\
                import json, os, sys
                from pathlib import Path
                mode = sys.argv[1]
                written = False
                for var in ("S6_PRIMARY_LOG_DIR", "S6_FALLBACK_LOG_DIR"):
                    d = Path(os.environ[var])
                    try:
                        d.mkdir(parents=True, exist_ok=True)
                        with (d / "app.jsonl").open("a", encoding="utf-8") as f:
                            f.write(json.dumps({"mode": mode}) + "\\n")
                        written = True
                        break
                    except OSError:
                        continue
                if not written:
                    sys.stderr.write("warning: all diagnostic log directories unavailable\\n")
                print(json.dumps({"mode": mode, "ok": mode == "ok"}))
                raise SystemExit(0 if mode == "ok" else 3)
            """), encoding="utf-8")
        return script

    def test_full_r01_to_r05_suite_passes_for_durable_writer(self):
        worker_script = self._write_worker_script()
        cli_script = self._write_r05_cli_script(bad_mode=False)

        result = assert_rollover_durability(
            writer_factory=lambda path, max_bytes: _DurableJsonlWriter(path, max_bytes).write,
            worker_cmd_factory=lambda _idx, log_dir, n: [sys.executable, "-B", str(worker_script), str(log_dir), str(n)],
            r05_success_cmd=[sys.executable, "-B", str(cli_script), "ok"],
            r05_failure_cmd=[sys.executable, "-B", str(cli_script), "fail"],
            r05_primary_env_var="S6_PRIMARY_LOG_DIR",
            r05_fallback_env_var="S6_FALLBACK_LOG_DIR",
            work_dir=self.root / "suite",
        )
        self.assertTrue(result["passed"])
        self.assertEqual(set(result["scenarios"].keys()), {"R01", "R02", "R03", "R04", "R05"})
        self.assertEqual(result["scenarios"]["R04"]["records"], 400)
        self.assertEqual(result["scenarios"]["R04"]["distinct_pids"], 2)

    @_windows_native
    def test_r01_catches_naive_rotating_file_handler_dropping_event_under_win_read_lock(self):
        def naive_factory(log_path: Path, max_bytes: int):
            def _write(event: dict) -> None:
                payload = json.dumps(event, ensure_ascii=True)
                handler = RotatingFileHandler(log_path, maxBytes=max_bytes, backupCount=1, encoding="utf-8", delay=True)
                try:
                    handler.doRollover = lambda: os.replace(handler.baseFilename, handler.baseFilename + ".1")  # type: ignore[method-assign]
                    # Raise PermissionError when rollover fails (just like naive _OwnerLogHandler)
                    if log_path.exists() and log_path.stat().st_size + len(payload) + 1 >= max_bytes:
                        handler.doRollover()
                    with log_path.open("a", encoding="utf-8") as stream:
                        stream.write(payload + "\n")
                finally:
                    handler.close()
            return _write

        with self.assertRaisesRegex(AssertionError, "R01"):
            check_r01_windows_shared_read_lock(naive_factory, self.root / "neg_r01")

    def test_r02_catches_silent_permanent_oserror_swallow(self):
        def silent_factory(log_path: Path, max_bytes: int):
            def _write(event: dict) -> None:
                try:
                    log_path.parent.mkdir(parents=True, exist_ok=True)
                    if log_path.exists() and log_path.stat().st_size > max_bytes - 250:
                        try:
                            os.replace(log_path, log_path.with_name(log_path.name + ".1"))
                        except OSError:
                            pass
                    with log_path.open("a", encoding="utf-8") as stream:
                        stream.write(json.dumps(event) + "\n")
                except OSError:
                    pass
            return _write

        with self.assertRaisesRegex(AssertionError, "R02.*silently swallowed"):
            check_r02_transient_vs_permanent_error(silent_factory, self.root / "neg_r02")

    def test_r02_rejects_noop_rotator_and_captures_init_bound_stderr_and_os_rename(self):
        # No-op writer that never rotates must fail R02 transient injection check
        def noop_rotator_factory(log_path: Path, _max_bytes: int):
            def _write(event: dict) -> None:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                with log_path.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(event) + "\n")
            return _write

        with self.assertRaisesRegex(AssertionError, "R02 transient lock fault was never triggered"):
            check_r02_transient_vs_permanent_error(noop_rotator_factory, self.root / "neg_r02_noop")

        # Writer binding sys.stderr during factory init + using os.rename passes R02
        class _InitBoundStderrWriter:
            def __init__(self, log_path: Path, max_bytes: int):
                self.log_path = log_path
                self.max_bytes = max_bytes
                self._err = sys.stderr
                self._warned = False

            def write(self, event: dict) -> bool:
                payload = json.dumps(event) + "\n"
                try:
                    self.log_path.parent.mkdir(parents=True, exist_ok=True)
                    if self.log_path.exists() and self.log_path.stat().st_size + len(payload) > self.max_bytes:
                        try:
                            os.rename(self.log_path, self.log_path.with_name(self.log_path.name + ".1"))
                        except OSError:
                            pass
                    with self.log_path.open("a", encoding="utf-8") as stream:
                        stream.write(payload)
                    return True
                except OSError:
                    if not self._warned:
                        self._warned = True
                        self._err.write("bound-stderr-permanent-warning\n")
                    return False

        res = check_r02_transient_vs_permanent_error(
            lambda p, mb: _InitBoundStderrWriter(p, mb).write,
            self.root / "pos_r02_init_bound",
        )
        self.assertTrue(res["passed"])
        self.assertGreaterEqual(res["transient_injections"], 1)

    def test_r03_catches_missing_fsync_and_corrupted_partial_line(self):
        def no_fsync_factory(log_path: Path, _max_bytes: int):
            def _write(event: dict) -> None:
                with log_path.open("a", encoding="utf-8") as stream:
                    stream.write("\n" + json.dumps(event) + "\n")
            return _write

        with self.assertRaisesRegex(AssertionError, "os.fsync"):
            check_r03_fsync_and_partial_jsonl_recovery(no_fsync_factory, self.root / "neg_r03_fsync")

        def no_newline_factory(log_path: Path, _max_bytes: int):
            def _write(event: dict) -> None:
                with log_path.open("ab") as stream:
                    stream.write((json.dumps(event) + "\n").encode("utf-8"))
                    stream.flush()
                    os.fsync(stream.fileno())
            return _write

        with self.assertRaisesRegex(AssertionError, "R03"):
            check_r03_fsync_and_partial_jsonl_recovery(no_newline_factory, self.root / "neg_r03_partial")

    def test_r04_catches_missing_records(self):
        bad_worker = self.root / "short_worker.py"
        bad_worker.write_text(textwrap.dedent("""\
            import json, os, sys
            from pathlib import Path
            log_path = Path(sys.argv[1]) / "race.jsonl"
            with log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"pid": os.getpid(), "seq": 0}) + "\\n")
        """), encoding="utf-8")
        with self.assertRaisesRegex(AssertionError, "R04"):
            check_r04_multiprocess_rotation_race(
                lambda _i, d, n: [sys.executable, "-B", str(bad_worker), str(d), str(n)],
                self.root / "neg_r04",
                workers=2,
                events_per_worker=10,
                min_rotations=1,
            )

    def test_r05_catches_stdout_contamination_under_dual_readonly(self):
        bad_cli = self._write_r05_cli_script(bad_mode=True)
        with self.assertRaisesRegex(AssertionError, "R05.*stdout"):
            check_r05_dual_readonly_fault(
                [sys.executable, "-B", str(bad_cli), "ok"],
                [sys.executable, "-B", str(bad_cli), "fail"],
                self.root / "neg_r05",
                primary_env_var="S6_PRIMARY_LOG_DIR",
                fallback_env_var="S6_FALLBACK_LOG_DIR",
            )


if __name__ == "__main__":
    unittest.main()
