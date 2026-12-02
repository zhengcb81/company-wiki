"""Positive and negative controls for the reusable behavior helpers."""
from __future__ import annotations

import importlib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.anti_trick_gate_spec.fixtures import block_imports, check_recovery, protocol_double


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
            before = {"job_id": "case-a", "requests": count,
                      "confirmed_cost_micros": 0, "cost_state": "unknown"}
            check_recovery(before, before.copy())
            with self.assertRaisesRegex(AssertionError, "requests"):
                check_recovery(before, {**before, "requests": count + 1})
            with self.assertRaisesRegex(AssertionError, "unknown cost"):
                check_recovery(before, {**before, "cost_state": "known"})
