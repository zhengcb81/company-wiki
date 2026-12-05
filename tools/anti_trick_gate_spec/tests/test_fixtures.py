"""Positive and negative controls for reusable B-01..B-04 physical fixtures."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from http.client import IncompleteRead
import importlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen

from tools.anti_trick_gate_spec.fixtures import (
    LocalLoopbackStub,
    assert_no_new_console_windows,
    block_imports,
    check_recovery,
    protocol_double,
    run_dual_readonly_fault,
)

try:
    import pytest as _pytest
except ImportError:
    _pytest = None


def _windows_native(fn):
    decorated = unittest.skipUnless(sys.platform == "win32", "Win32 visible-window detection runs on Windows")(fn)
    if _pytest is not None:
        decorated = _pytest.mark.windows_native(decorated)
    return decorated


class TestFixtures(unittest.TestCase):
    def test_import_probe_really_blocks_and_then_restores(self):
        with TemporaryDirectory(prefix="s6_reference_") as directory:
            name = Path(directory).name
            (Path(directory) / f"{name}.py").write_text("PROBE = 42\n", encoding="utf-8")
            self.addCleanup(sys.modules.pop, name, None)
            self.addCleanup(sys.path_importer_cache.pop, directory, None)
            with patch.object(sys, "path", [directory, *sys.path]):
                with block_imports([name]):
                    with self.assertRaisesRegex(ImportError, "B-01 blocked import"):
                        importlib.import_module(name)
                self.assertEqual(importlib.import_module(name).PROBE, 42)

    def test_import_probe_rejects_an_already_loaded_module(self):
        with self.assertRaisesRegex(AssertionError, "fresh process"):
            with block_imports(["sys"]):
                pass

    def test_protocol_stub_has_no_underlying_store(self):
        port = protocol_double(fetch=lambda key: key.upper())
        self.assertEqual(port.fetch("id"), "ID")
        with self.assertRaises(AttributeError):
            port._store.fetch("id")
        with self.assertRaises(ValueError):
            protocol_double(_store=lambda: None)

    def test_recovery_keeps_pre_dispatch_zero_and_post_dispatch_one(self):
        for count in (0, 1):
            before = {
                "job_id": "case-a",
                "requests": count,
                "confirmed_cost_micros": 0,
                "cost_state": "unknown",
            }
            check_recovery(before, before.copy())
            with self.assertRaisesRegex(AssertionError, "requests"):
                check_recovery(before, {**before, "requests": count + 1})
            with self.assertRaisesRegex(AssertionError, "unknown cost"):
                check_recovery(before, {**before, "cost_state": "known"})

    def test_assert_no_new_console_windows_positive_hidden_child(self):
        def _spawn_hidden():
            return subprocess.run(
                [sys.executable, "-c", "import time; time.sleep(0.15); print('ok')"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )

        info = assert_no_new_console_windows(_spawn_hidden, poll_interval_s=0.01)
        self.assertEqual(info["new_visible_windows"], 0)
        self.assertEqual(info["result"].returncode, 0)
        if sys.platform == "win32":
            self.assertTrue(info["checked"])
            self.assertGreaterEqual(info["polls"], 1)
        else:
            self.assertFalse(info["checked"])

    @_windows_native
    def test_assert_no_new_console_windows_detects_real_visible_child_window(self):
        child_code = (
            "import ctypes, time\n"
            "from ctypes import wintypes\n"
            "u = ctypes.WinDLL('user32', use_last_error=True)\n"
            "u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, "
            "wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, "
            "wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]\n"
            "u.CreateWindowExW.restype = wintypes.HWND\n"
            "u.DestroyWindow.argtypes = [wintypes.HWND]\n"
            "WS_VISIBLE = 0x10000000\n"
            "WS_POPUP = 0x80000000\n"
            "WS_EX_TOOLWINDOW = 0x00000080\n"
            "hwnd = u.CreateWindowExW(WS_EX_TOOLWINDOW, 'STATIC', 's6-probe', "
            "WS_POPUP | WS_VISIBLE, -32000, -32000, 1, 1, None, None, None, None)\n"
            "time.sleep(0.25)\n"
            "if hwnd: u.DestroyWindow(hwnd)\n"
        )

        def _spawn_visible():
            proc = subprocess.run(
                [sys.executable, "-c", child_code],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)

        with self.assertRaisesRegex(AssertionError, "B-04 visible console window spawned"):
            assert_no_new_console_windows(_spawn_visible, poll_interval_s=0.01)

    def test_local_loopback_stub_normal_concurrency_post_drain_and_fault_modes(self):
        with LocalLoopbackStub(response_body=b'{"answer":42}') as stub:
            self.assertTrue(stub.base_url.startswith("http://127.0.0.1:"))

            def _fetch(idx: int) -> dict:
                with urlopen(f"{stub.base_url}/item/{idx}", timeout=5) as resp:
                    return json.loads(resp.read().decode("utf-8"))

            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(_fetch, range(8)))
            self.assertEqual(len(results), 8)
            self.assertTrue(all(r == {"answer": 42} for r in results))
            self.assertEqual(stub.request_count, 8)

            # POST with a sizable body drains cleanly without ConnectionResetError
            req = Request(
                f"{stub.base_url}/submit",
                data=b"x" * 16384,
                headers={"Content-Type": "application/octet-stream"},
                method="POST",
            )
            with urlopen(req, timeout=5) as resp:
                self.assertEqual(json.loads(resp.read().decode("utf-8")), {"answer": 42})

            # Malformed JSON fault
            stub.set_fault("malformed_json")
            with urlopen(f"{stub.base_url}/bad-json", timeout=5) as resp:
                raw = resp.read().decode("utf-8")
            with self.assertRaises(json.JSONDecodeError):
                json.loads(raw)

            # Truncated Content-Length fault
            stub.set_fault("truncated_content_length")
            with self.assertRaises((IncompleteRead, OSError)):
                with urlopen(f"{stub.base_url}/trunc", timeout=5) as resp:
                    resp.read()

            # Drop immediately after HTTP 200 headers
            stub.set_fault("drop_after_headers")
            with self.assertRaises((IncompleteRead, OSError)):
                with urlopen(f"{stub.base_url}/drop", timeout=5) as resp:
                    resp.read()

            self.assertEqual(stub.request_count, 12)

    def test_run_dual_readonly_fault_blocks_both_paths_and_cleans_up(self):
        code = (
            "import json, os, sys\n"
            "from pathlib import Path\n"
            "errs = []\n"
            "for var in ('S6_P', 'S6_F'):\n"
            "    try:\n"
            "        p = Path(os.environ[var]) / 'x.log'\n"
            "        p.parent.mkdir(parents=True, exist_ok=True)\n"
            "        p.write_text('hi', encoding='utf-8')\n"
            "    except OSError as exc:\n"
            "        errs.append(type(exc).__name__)\n"
            "print(json.dumps({'blocked': len(errs)}))\n"
        )
        res = run_dual_readonly_fault(
            [sys.executable, "-c", code],
            primary_env_var="S6_P",
            fallback_env_var="S6_F",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), {"blocked": 2})
        self.assertEqual(len(res.blocked_paths), 2)
        for path_str in res.blocked_paths:
            self.assertFalse(Path(path_str).exists())


if __name__ == "__main__":
    unittest.main()
