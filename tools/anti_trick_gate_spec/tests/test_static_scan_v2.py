"""Positive and negative controls for static_scan v2 (AT-00, AT-11 v2, AT-13, AT-14, no-slack, baseline-diff)."""
from __future__ import annotations

import io
import json
import tempfile
import textwrap
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tools.anti_trick_gate_spec.__main__ import main
from tools.anti_trick_gate_spec.evidence import baseline, baseline_diff_errors
from tools.anti_trick_gate_spec.static_scan import scan, scan_v2


def _run_cli(*argv: str) -> tuple[int, dict, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    payload = json.loads(out.getvalue()) if out.getvalue().strip() else {}
    return code, payload, err.getvalue()


class StaticScanV2Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="s6scan2-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def put(self, rel: str, content: str) -> Path:
        target = self.root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(textwrap.dedent(content), encoding="utf-8")
        return target

    # ------------------------------------------------------------------
    # AT-00 + pyproject package-dir namespace resolution (RF blindness fix)
    # ------------------------------------------------------------------

    def test_pyproject_package_dir_scripts_with_init_resolves_edges_and_cycles(self):
        self.put("pyproject.toml", """\
            [tool.setuptools]
            package-dir = {"" = "scripts"}

            [tool.setuptools.packages.find]
            where = ["scripts"]
            include = ["rf_forecast*"]
        """)
        self.put("scripts/__init__.py", "")
        self.put("scripts/rf_forecast/__init__.py", "")
        self.put("scripts/rf_forecast/alpha.py", "from rf_forecast import beta\n")
        self.put("scripts/rf_forecast/beta.py", "def run():\n    import rf_forecast.alpha\n")
        self.put("scripts/rf_forecast/gamma.py", "from scripts.rf_forecast import alpha\n")

        result = scan(self.root, ("scripts",), pyproject=self.root / "pyproject.toml")
        self.assertGreaterEqual(result.internal_import_edges, 3)
        self.assertEqual(result.cycles, (("rf_forecast.alpha", "rf_forecast.beta"),))
        self.assertEqual(result.cycle_metrics, {"scc_count": 1, "cycle_node_count": 2, "cycle_edge_count": 2})
        rules = {(f.rule, f.signal) for f in result.findings}
        self.assertIn(("AT-01", "import-cycle:rf_forecast.alpha,rf_forecast.beta"), rules)
        self.assertIn(("AT-06", "deferred-import:rf_forecast.alpha"), rules)
        self.assertNotIn("AT-00", {f.rule for f in result.findings})

    def test_at00_scanner_blind_zero_internal_edges_and_explicit_exemption(self):
        self.put("pkg/a.py", "X = 1\n")
        self.put("pkg/b.py", "Y = 2\n")
        self.put("pkg/c.py", "Z = 3\n")

        blind = scan_v2(self.root, ("pkg",))
        self.assertEqual(blind.internal_import_edges, 0)
        self.assertIn(
            ("AT-00", "<root>", "scanner-blind-zero-internal-edges"),
            {(f.rule, f.path, f.signal) for f in blind.findings},
        )

        allowed = scan_v2(self.root, ("pkg",), allow_zero_internal_edges=True)
        self.assertNotIn("AT-00", {f.rule for f in allowed.findings})

    # ------------------------------------------------------------------
    # AT-11 v2: multi-line silent except, I/O pass, gather, machine print
    # ------------------------------------------------------------------

    def test_at11_v2_multiline_broad_except_and_intentional_fallback_ratchet(self):
        self.put("src/pkg/__init__.py", "")
        self.put("src/pkg/app.py", """\
            import logging
            import sys

            logger = logging.getLogger(__name__)

            def bad_multiline_str():
                try:
                    return risky()
                except Exception as exc:
                    msg = str(exc)
                    return msg

            def bad_nonempty_dict():
                try:
                    return risky()
                except BaseException:
                    return {"ok": False, "code": 0}

            def bad_bare_except():
                try:
                    return risky()
                except:
                    x = (0, "")
                    return x

            def bad_blank_fallback_comment():
                try:
                    return risky()
                except Exception:  # intentional-fallback:
                    return ""

            def ok_with_logger():
                try:
                    return risky()
                except Exception:
                    logger.exception("boom")
                    return None

            def ok_with_stderr():
                try:
                    return risky()
                except Exception as exc:
                    sys.stderr.write(f"failed: {exc}\\n")
                    return None

            def ok_with_custom_sink():
                try:
                    return risky()
                except Exception as exc:
                    record_diag(exc)
                    return None

            def ok_with_raise():
                try:
                    return risky()
                except Exception as exc:
                    raise RuntimeError("wrapped") from exc

            def exempt_with_reason():
                try:
                    return risky()
                except Exception:  # intentional-fallback: optional preview metadata
                    return {}
        """)

        result = scan_v2(self.root, ("src",), log_sinks=("record_diag",))
        at11 = [f for f in result.findings if f.rule == "AT-11"]
        at10 = [f for f in result.findings if f.rule == "AT-10"]
        self.assertEqual([f.signal for f in at11], ["silent-except-broad"] * 4)
        self.assertEqual([f.signal for f in at10], ["intentional-fallback"])

    def test_at11_v2_silent_except_io_in_logging_and_storage_modules(self):
        self.put("src/pkg/__init__.py", "")
        self.put("src/pkg/diagnostic_logging.py", """\
            def rotate(src, dst):
                try:
                    src.replace(dst)
                except OSError:
                    pass
                try:
                    src.unlink()
                except PermissionError:
                    pass
                try:
                    src.touch()
                except OSError:
                    retries = 1
                    return retries
        """)
        self.put("src/pkg/regular.py", """\
            def probe(p):
                try:
                    p.unlink()
                except OSError:
                    pass
        """)
        result = scan_v2(self.root, ("src",))
        io_hits = [f for f in result.findings if f.signal == "silent-except-io"]
        self.assertEqual(len(io_hits), 2)
        self.assertTrue(all(f.path == "src/pkg/diagnostic_logging.py" for f in io_hits))

    def test_at11_v2_asyncio_gather_return_exceptions(self):
        self.put("src/pkg/__init__.py", "")
        self.put("src/pkg/async_ops.py", """\
            import asyncio
            import logging

            logger = logging.getLogger(__name__)

            async def bad_gather(tasks):
                results = await asyncio.gather(*tasks, return_exceptions=True)
                return [r for r in results if r is not None]

            async def good_gather_check(tasks):
                results = await asyncio.gather(*tasks, return_exceptions=True)
                return [r for r in results if not isinstance(r, BaseException)]

            async def good_gather_log(tasks):
                results = await asyncio.gather(*tasks, return_exceptions=True)
                logger.warning("checked %d results", len(results))
                return results
        """)
        result = scan_v2(self.root, ("src",))
        gather_hits = [f for f in result.findings if f.signal == "unhandled-gather-exceptions"]
        self.assertEqual(len(gather_hits), 1)
        self.assertEqual(gather_hits[0].line, 7)

    def test_at11_v2_machine_entry_stdout_print_whole_file(self):
        self.put("src/pkg/__init__.py", "")
        self.put("src/pkg/cli.py", """\
            import json
            import sys

            def main():
                print("debug banner")
                print("ok stderr", file=sys.stderr)
                print(json.dumps({"ok": True}))  # protocol-stdout: canonical JSON
        """)
        result = scan_v2(self.root, ("src",), entry=("src/pkg/cli.py",))
        hits = [f for f in result.findings if f.signal == "machine-entry-stdout-print"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].line, 5)

    # ------------------------------------------------------------------
    # AT-13: logging & subprocess hygiene
    # ------------------------------------------------------------------

    def test_at13_all_five_signals_positive_and_negative(self):
        self.put("src/myapp/__init__.py", "")
        self.put("src/myapp/logging_setup.py", """\
            import logging
            import sys

            root = logging.getLogger("myapp")
            root.addHandler(logging.StreamHandler(sys.stderr))

            def bad_propagate():
                lg = logging.getLogger("myapp.sub")
                lg.propagate = False

            def scoped_propagate():
                lg = logging.getLogger("myapp.scoped")
                prev = lg.propagate
                try:
                    lg.propagate = False
                    yield lg
                finally:
                    lg.propagate = prev

            def bad_stdout_handler():
                h1 = logging.StreamHandler(sys.stdout)
                h2 = logging.StreamHandler(stream=sys.stdout)
                return h1, h2
        """)
        self.put("src/myapp/sub.py", """\
            import logging
            import subprocess

            logger = logging.getLogger(__name__)  # rooted under myapp -> clean

            def run_bad_subprocesses(cmd):
                subprocess.run(cmd, capture_output=True)
                res = subprocess.run(cmd, stderr=subprocess.PIPE)
                out = subprocess.run(cmd, capture_output=True).stdout
                _ = subprocess.run(cmd, capture_output=True)
                return res.stdout, out

            def run_good_subprocesses(cmd, handle_proc):
                res = subprocess.run(cmd, capture_output=True)
                if res.returncode != 0:
                    logger.error("failed: %s", res.stderr)
                wrapped = subprocess.run(cmd, capture_output=True)
                handle_proc(wrapped)
                return subprocess.run(cmd, capture_output=True)

            def bad_log_calls(append_diag):
                append_diag({"a": 1})
                append_diag({"a": 2}, warn_on_stderr=False)
                other_fn(warn_on_failure=False)
                if not append_diag({"a": 3}):
                    logger.error("lost")
        """)
        self.put("tools/standalone.py", """\
            import logging
            logger = logging.getLogger(__name__)
        """)

        result = scan_v2(
            self.root,
            ("src", "tools"),
            log_writer_bools=("append_diag",),
        )
        signals = [(f.rule, f.path, f.signal) for f in result.findings if f.rule == "AT-13"]
        self.assertEqual(signals.count(("AT-13", "src/myapp/logging_setup.py", "logger-propagate-false")), 1)
        self.assertEqual(signals.count(("AT-13", "src/myapp/logging_setup.py", "stdout-log-handler")), 2)
        self.assertEqual(signals.count(("AT-13", "src/myapp/sub.py", "discarded-subprocess-stderr")), 4)
        self.assertEqual(signals.count(("AT-13", "src/myapp/sub.py", "silenced-log-failure")), 4)
        self.assertEqual(signals.count(("AT-13", "tools/standalone.py", "unrooted-logger")), 1)
        self.assertNotIn(("AT-13", "src/myapp/sub.py", "unrooted-logger"), signals)

    # ------------------------------------------------------------------
    # AT-14: 100% entrypoint bootstrap binding + ratcheted allowlist
    # ------------------------------------------------------------------

    def test_at14_console_scripts_and_main_blocks(self):
        self.put("pyproject.toml", """\
            [project.scripts]
            good-cli = "pkg.good_cli:main"
            bad-cli = "pkg.bad_cli:main"
            legacy-cli = "pkg.legacy_cli:main"

            [tool.setuptools]
            package-dir = {"" = "src"}
        """)
        self.put("src/pkg/__init__.py", "")
        self.put("src/pkg/good_cli.py", """\
            def cli_bootstrap(fn):
                return fn()

            def main():
                return cli_bootstrap(lambda: 0)

            if __name__ == "__main__":
                raise SystemExit(main())
        """)
        self.put("src/pkg/bad_cli.py", """\
            def main():
                return 0

            if __name__ == "__main__":
                raise SystemExit(main())
        """)
        self.put("src/pkg/legacy_cli.py", """\
            def main():
                return 0
        """)
        allowlist = self.put("legacy_entries.txt", "# legacy waiver\nsrc/pkg/legacy_cli.py:main\n")

        result = scan_v2(
            self.root,
            ("src",),
            pyproject=self.root / "pyproject.toml",
            bootstrap_fns=("cli_bootstrap",),
            legacy_entry_allowlist=allowlist,
            allow_zero_internal_edges=True,
        )
        at14 = [(f.path, f.signal) for f in result.findings if f.rule == "AT-14"]
        self.assertEqual(
            at14,
            [
                ("src/pkg/bad_cli.py", "unwrapped-entrypoint:src/pkg/bad_cli.py:__main__"),
                ("src/pkg/bad_cli.py", "unwrapped-entrypoint:src/pkg/bad_cli.py:main"),
            ],
        )
        at10 = [f.signal for f in result.findings if f.rule == "AT-10"]
        self.assertIn("legacy-entry-allowlist:src/pkg/legacy_cli.py:main", at10)

    # ------------------------------------------------------------------
    # --no-slack, --zero-rule, baseline-diff & cycle-split monotonicity
    # ------------------------------------------------------------------

    def test_cli_no_slack_and_zero_rule(self):
        self.put("src/pkg/__init__.py", "from . import a\n")
        self.put("src/pkg/a.py", """\
            from . import b
            def f():
                try:
                    return b.work()
                except Exception:
                    return ""
        """)
        self.put("src/pkg/b.py", "def work():\n    return 'ok'\n")

        code, base_doc, _ = _run_cli("baseline", "--root", str(self.root), "--source", "src")
        self.assertEqual(code, 0)
        self.assertEqual(base_doc["schema"], "s6-static-baseline/2")
        self.assertEqual(base_doc["spec_version"], "2.0.0")
        self.assertGreater(base_doc["internal_import_edges"], 0)
        base_file = self.root / "ratchet_baseline.json"
        base_file.write_text(json.dumps(base_doc), encoding="utf-8")

        # 1. Exact baseline match passes --strict --no-slack
        code, scan_out, _ = _run_cli(
            "scan", "--root", str(self.root), "--source", "src",
            "--baseline", str(base_file), "--strict", "--no-slack",
        )
        self.assertEqual(code, 0, scan_out)

        # 2. --zero-rule AT-11 fails even though AT-11 is in baseline
        code, scan_out, _ = _run_cli(
            "scan", "--root", str(self.root), "--source", "src",
            "--baseline", str(base_file), "--strict", "--no-slack", "--zero-rule", "AT-11",
        )
        self.assertEqual(code, 1)
        self.assertEqual(len(scan_out["zero_rule_violations"]), 1)

        # 3. Fixing AT-11 without tightening baseline triggers slack_findings under --no-slack
        self.put("src/pkg/a.py", "from . import b\ndef f():\n    return b.work()\n")
        code, scan_out, _ = _run_cli(
            "scan", "--root", str(self.root), "--source", "src",
            "--baseline", str(base_file), "--strict", "--no-slack",
        )
        self.assertEqual(code, 1)
        self.assertEqual(len(scan_out["slack_findings"]), 1)
        self.assertEqual(scan_out["slack_findings"][0]["slack"], 1)

        # 4. Adding a new unregistered file triggers unregistered_sources under --no-slack
        code, tight_doc, _ = _run_cli("baseline", "--root", str(self.root), "--source", "src")
        base_file.write_text(json.dumps(tight_doc), encoding="utf-8")
        self.put("src/pkg/c.py", "from . import b\n")
        code, scan_out, _ = _run_cli(
            "scan", "--root", str(self.root), "--source", "src",
            "--baseline", str(base_file), "--strict", "--no-slack",
        )
        self.assertEqual(code, 1)
        self.assertEqual(scan_out["unregistered_sources"], ["src/pkg/c.py"])

    def test_baseline_diff_allows_cycle_split_and_blocks_inflation_or_vanished_source(self):
        self.put("src/m01.py", "")
        self.put("src/m02.py", "")

        old_nodes = [f"m{i:02d}" for i in range(1, 23)]
        old_doc = {
            **baseline(()),
            "cycle_metrics": {"scc_count": 1, "cycle_node_count": 22, "cycle_edge_count": 25},
            "source_files": ["src/m01.py", "src/m02.py"],
            "findings": [
                {"rule": "AT-01", "path": "src/m01.py", "signal": "import-cycle:" + ",".join(old_nodes), "count": 1},
                {"rule": "AT-06", "path": "src/m01.py", "signal": "deferred-import:m02", "count": 2},
            ],
        }
        # Split 22-node SCC -> 13-node + 6-node SCC (nodes 22->19, edges 25->21)
        split_doc = {
            **baseline(()),
            "cycle_metrics": {"scc_count": 2, "cycle_node_count": 19, "cycle_edge_count": 21},
            "source_files": ["src/m01.py", "src/m02.py"],
            "findings": [
                {"rule": "AT-01", "path": "src/m01.py", "signal": "import-cycle:" + ",".join(old_nodes[:13]), "count": 1},
                {"rule": "AT-01", "path": "src/m14.py", "signal": "import-cycle:" + ",".join(old_nodes[13:19]), "count": 1},
                {"rule": "AT-06", "path": "src/m01.py", "signal": "deferred-import:m02", "count": 2},
            ],
        }
        self.assertEqual(baseline_diff_errors(old_doc, split_doc, root=self.root), ())

        # Inflated AT-06 count -> rejected
        inflated = json.loads(json.dumps(split_doc))
        inflated["findings"][-1]["count"] = 3
        self.assertTrue(any("inflated-finding:" in e for e in baseline_diff_errors(old_doc, inflated, root=self.root)))

        # Increased cycle_edge_count -> rejected
        more_edges = json.loads(json.dumps(split_doc))
        more_edges["cycle_metrics"]["cycle_edge_count"] = 26
        self.assertTrue(
            any("cycle-edge-count-increased:" in e for e in baseline_diff_errors(old_doc, more_edges, root=self.root))
        )

        # New node entering a cycle -> rejected
        new_node = json.loads(json.dumps(split_doc))
        new_node["findings"][0]["signal"] += ",m99"
        self.assertTrue(any("new-cycle-node:m99" in e for e in baseline_diff_errors(old_doc, new_node, root=self.root)))

        # On-disk source vanished from new baseline -> rejected
        vanished = json.loads(json.dumps(split_doc))
        vanished["source_files"] = ["src/m01.py"]
        self.assertIn("vanished-source-file:src/m02.py", baseline_diff_errors(old_doc, vanished, root=self.root))

        # CLI baseline-diff exit codes
        old_p = self.root / "old.json"
        new_p = self.root / "new.json"
        old_p.write_text(json.dumps(old_doc), encoding="utf-8")
        new_p.write_text(json.dumps(split_doc), encoding="utf-8")
        code, res, _ = _run_cli("baseline-diff", "--old", str(old_p), "--new", str(new_p), "--root", str(self.root))
        self.assertEqual(code, 0, res)
        new_p.write_text(json.dumps(inflated), encoding="utf-8")
        code, res, _ = _run_cli("baseline-diff", "--old", str(old_p), "--new", str(new_p), "--root", str(self.root))
        self.assertEqual(code, 1)

        # Spoofed/tampered cycle_metrics inconsistent with AT-01 findings -> rejected
        spoofed_nodes = json.loads(json.dumps(split_doc))
        spoofed_nodes["cycle_metrics"]["cycle_node_count"] = 2
        self.assertTrue(
            any("cycle-metrics-inconsistent-nodes:" in e for e in baseline_diff_errors(old_doc, spoofed_nodes, root=self.root))
        )
        spoofed_edges = json.loads(json.dumps(split_doc))
        spoofed_edges["cycle_metrics"]["cycle_edge_count"] = 5
        self.assertTrue(
            any("cycle-metrics-impossible-edges:" in e for e in baseline_diff_errors(old_doc, spoofed_edges, root=self.root))
        )

    def test_no_slack_detects_tampered_cycle_metrics(self):
        self.put("src/pkg/__init__.py", "")
        self.put("src/pkg/a.py", "from . import b\n")
        self.put("src/pkg/b.py", "from . import a\n")
        code, base_doc, _ = _run_cli("baseline", "--root", str(self.root), "--source", "src")
        self.assertEqual(code, 0)
        base_doc["cycle_metrics"]["cycle_edge_count"] = 99
        base_file = self.root / "ratchet_baseline.json"
        base_file.write_text(json.dumps(base_doc), encoding="utf-8")
        code, scan_out, _ = _run_cli(
            "scan", "--root", str(self.root), "--source", "src",
            "--baseline", str(base_file), "--strict", "--no-slack",
        )
        self.assertEqual(code, 1)
        self.assertIsNotNone(scan_out["cycle_metrics_mismatch"])
        self.assertEqual(scan_out["cycle_metrics_mismatch"]["saved"]["cycle_edge_count"], 99)
        self.assertEqual(scan_out["cycle_metrics_mismatch"]["actual"]["cycle_edge_count"], 2)

    def test_at14_cross_module_reexport_delegation_and_dotted_suffix_matching(self):
        self.put("pyproject.toml", """\
            [project.scripts]
            good-reexport = "pkg.entry:main"
            bad-reexport = "pkg.bad_entry:main"

            [tool.setuptools]
            package-dir = {"" = "src"}
        """)
        self.put("src/pkg/__init__.py", "")
        self.put("src/pkg/runtime_feedback.py", """\
            def command(fn):
                return fn()
            def write_bool(ev):
                return True
        """)
        self.put("src/pkg/app_cli.py", """\
            from pkg import runtime_feedback
            def source_catalog():
                return runtime_feedback.command(lambda: 0)
            def bare_cli():
                return 0
        """)
        self.put("src/pkg/entry.py", "from pkg.app_cli import source_catalog as main\n")
        self.put("src/pkg/bad_entry.py", "from pkg.app_cli import bare_cli as main\n")
        self.put("src/pkg/__main__.py", """\
            from pkg.entry import main
            if __name__ == "__main__":
                raise SystemExit(main())
        """)
        self.put("src/pkg/diag_user.py", """\
            from pkg import runtime_feedback
            def ok_handler():
                try:
                    return risky()
                except Exception as exc:
                    runtime_feedback.command(exc)
                    return None
            def bad_bool_discard():
                runtime_feedback.write_bool({"a": 1})
        """)

        result = scan_v2(
            self.root,
            ("src",),
            pyproject=self.root / "pyproject.toml",
            bootstrap_fns=("runtime_feedback.command",),
            log_sinks=("runtime_feedback.command",),
            log_writer_bools=("runtime_feedback.write_bool",),
        )
        at14 = [(f.path, f.signal) for f in result.findings if f.rule == "AT-14"]
        self.assertEqual(at14, [("src/pkg/bad_entry.py", "unwrapped-entrypoint:src/pkg/bad_entry.py:main")])
        self.assertEqual([f for f in result.findings if f.rule == "AT-11"], [])
        at13 = [(f.path, f.signal) for f in result.findings if f.rule == "AT-13"]
        self.assertEqual(at13, [("src/pkg/diag_user.py", "silenced-log-failure")])

    def test_zero_rule_at14_without_bootstrap_fn_fails_when_entrypoints_exist_and_passes_pure_lib(self):
        self.put("src/lib/__init__.py", "from . import core\n")
        self.put("src/lib/core.py", "X = 1\n")
        # Pure library with 0 scripts and 0 __main__ passes --zero-rule AT-14 even without --bootstrap-fn
        code, res, _ = _run_cli(
            "scan", "--root", str(self.root), "--source", "src", "--zero-rule", "AT-14",
        )
        self.assertEqual(code, 0, res)

        # Adding an unwrapped __main__ block must fail --zero-rule AT-14 even when --bootstrap-fn is omitted!
        self.put("src/lib/cli.py", "from . import core\nif __name__ == '__main__':\n    print(core.X)\n")
        code, res, _ = _run_cli(
            "scan", "--root", str(self.root), "--source", "src", "--zero-rule", "AT-14",
        )
        self.assertEqual(code, 1)
        self.assertEqual(len(res["zero_rule_violations"]), 1)
        self.assertEqual(res["zero_rule_violations"][0]["rule"], "AT-14")

    def test_p1_5_real_code_false_positives_and_nested_except_comment_isolation(self):
        self.put("src/myapp/__init__.py", "")
        self.put("src/myapp/config_root.py", """\
            import logging
            import sys
            # Configure both a named logger AND true root logger (no explicit --root-logger)
            logging.basicConfig(stream=sys.stderr)
            named = logging.getLogger("myapp")
            named.addHandler(logging.StreamHandler(sys.stderr))
        """)
        self.put("tools/helper.py", """\
            import logging
            import subprocess
            from logging import basicConfig
            import sys

            lg = logging.getLogger(__name__)

            def ok_bound_logger():
                try:
                    return risky()
                except Exception:
                    lg.exception("failed cleanly")
                    return None

            def ok_check_true_handled(cmd):
                try:
                    subprocess.run(cmd, stderr=subprocess.PIPE, check=True)
                except subprocess.CalledProcessError as exc:
                    lg.error("cmd failed: %s", exc.stderr, exc_info=True)
                try:
                    subprocess.run(cmd, capture_output=True, check=True)
                except subprocess.CalledProcessError:
                    raise

            def bad_check_true_unhandled(cmd):
                subprocess.run(cmd, stderr=subprocess.PIPE, check=True)

            def bad_nested_comment_bleed():
                try:
                    outer()
                except Exception:
                    try:
                        inner()
                    except OSError:  # intentional-fallback: inner best-effort
                        pass
                    return None

            def bad_imported_basic_config():
                basicConfig(stream=sys.stdout)
                logging.basicConfig(stream=sys.stdout)
        """)

        result = scan_v2(self.root, ("src", "tools"), allow_zero_internal_edges=True)
        # True root logger configured -> tools/helper.py must NOT trigger unrooted-logger
        self.assertNotIn("unrooted-logger", {f.signal for f in result.findings})
        # Bound logger `lg` recognized -> ok_bound_logger does NOT trigger AT-11
        at11_lines = [(f.signal, f.line) for f in result.findings if f.rule == "AT-11"]
        self.assertIn(("silent-except-broad", 31), at11_lines)
        self.assertNotIn(("silent-except-broad", 11), at11_lines)
        # check=True handled inside try/except is clean; unhandled check=True still fires AT-13c
        at13_signals = [(f.signal, f.line) for f in result.findings if f.rule == "AT-13"]
        self.assertEqual([ln for sig, ln in at13_signals if sig == "discarded-subprocess-stderr"], [26])
        # Both imported basicConfig(stream=sys.stdout) and logging.basicConfig(stream=sys.stdout) fire AT-13:stdout-log-handler
        self.assertIn(("stdout-log-handler", 39), at13_signals)
        self.assertIn(("stdout-log-handler", 40), at13_signals)


if __name__ == "__main__":
    unittest.main()
