#!/usr/bin/env python3
"""Fast pre-push CI preflight for company-wiki (~10s).

Usage:
    python scripts/ci_preflight.py
    python scripts/ci_preflight.py --install-hook
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src"

RUFF_TARGETS = [
    "src",
    "tests/unit",
    "tests/contract",
    "tests/e2e",
    "scripts",
    "tools/feedback_loop",
    "tests/integration/test_transport_normalization_injection.py",
    "tests/integration/test_p4_contract",
    "tests/support/narrative_model_fixture.py",
    "tools/check_dependencies.py",
    "tools/changed_unit_tests.py",
    "tools/pytest_scratch.py",
    "tools/ci_selection.py",
    "tools/ci_batch.py",
    "tools/public_catalog.py",
    "tools/dayu_sdk_bridge.py",
    "tools/run_source_system_tests.py",
]

MYPY_TARGETS = ["src", "tools/feedback_loop"]

_WORKFLOW_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_./-])("
    r"(?:tests|scripts|tools)/[A-Za-z0-9_./-]+\.(?:py|json|yaml|yml)"
    r"|requirements(?:-[a-z0-9]+)?\.txt"
    r")(?![A-Za-z0-9_./-])"
)


def _module_exists(mod: str) -> bool:
    parts = mod.split(".")
    target = SRC_ROOT.joinpath(*parts)
    if target.with_suffix(".py").is_file():
        return True
    if target.is_dir() and ((target / "__init__.py").is_file() or any(target.glob("*.py"))):
        return True
    return False


def _iter_internal_imports(path: Path, pkg: str) -> list[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    except SyntaxError:
        return []
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == pkg or alias.name.startswith(pkg + "."):
                    found.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module == pkg or node.module.startswith(pkg + "."):
                found.append(node.module)
    return found


def check_workflow_paths() -> list[str]:
    errors: list[str] = []
    wf_dir = REPO_ROOT / ".github" / "workflows"
    if not wf_dir.is_dir():
        return errors
    for wf in sorted(wf_dir.glob("*.y*ml")):
        rel = wf.relative_to(REPO_ROOT).as_posix()
        for lineno, line in enumerate(wf.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.lstrip()
            if stripped.startswith("#"):
                continue
            for match in _WORKFLOW_PATH_RE.finditer(line):
                candidate = match.group(1)
                if any(tok in candidate for tok in ("$", "*", "{", "}")):
                    continue
                if not (REPO_ROOT / candidate).exists():
                    errors.append(f"{rel}:{lineno}: missing path '{candidate}'")
    return errors


def _git_lines(args: list[str]) -> list[str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return []
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def check_internal_imports() -> list[str]:
    errors: list[str] = []
    # 1. Production code, scripts, and tools/feedback_loop must have zero broken internal imports.
    prod_files: list[Path] = []
    for root in (SRC_ROOT / "company_wiki", REPO_ROOT / "scripts", REPO_ROOT / "tools" / "feedback_loop"):
        if root.is_dir():
            prod_files.extend(p for p in sorted(root.rglob("*.py")) if "__pycache__" not in p.parts)
    for pf in prod_files:
        for mod in _iter_internal_imports(pf, "company_wiki"):
            if not _module_exists(mod):
                errors.append(f"{pf.relative_to(REPO_ROOT).as_posix()}: broken import '{mod}'")

    # 2. Any newly deleted src/company_wiki module must not still be imported by tests/.
    deleted_paths = set(_git_lines(["diff", "--name-only", "--diff-filter=D", "origin/master...HEAD"]))
    deleted_paths.update(_git_lines(["diff", "--name-only", "--diff-filter=D", "HEAD"]))
    deleted_mods: set[str] = set()
    for rel in deleted_paths:
        if rel.startswith("src/company_wiki/") and rel.endswith(".py"):
            mod = rel[len("src/") : -3].replace("/", ".")
            if mod.endswith(".__init__"):
                mod = mod[: -len(".__init__")]
            deleted_mods.add(mod)

    # 3. Any touched test files in this push must also have zero broken company_wiki imports.
    touched_tests = set(_git_lines(["diff", "--name-only", "--diff-filter=AM", "origin/master...HEAD"]))
    touched_tests.update(_git_lines(["diff", "--name-only", "--diff-filter=AM", "HEAD"]))
    for line in _git_lines(["status", "--porcelain"]):
        if len(line) > 3 and line[:2].strip() in {"??", "A", "M", "AM"}:
            touched_tests.add(line[3:].strip())

    tests_root = REPO_ROOT / "tests"
    if tests_root.is_dir() and (deleted_mods or touched_tests):
        for tf in sorted(tests_root.rglob("*.py")):
            if "__pycache__" in tf.parts:
                continue
            rel = tf.relative_to(REPO_ROOT).as_posix()
            imports = _iter_internal_imports(tf, "company_wiki")
            if rel in touched_tests:
                for mod in imports:
                    if not _module_exists(mod):
                        errors.append(f"{rel}: broken import '{mod}'")
            elif deleted_mods:
                for mod in imports:
                    if any(mod == d or mod.startswith(d + ".") for d in deleted_mods):
                        errors.append(f"{rel}: imports deleted module '{mod}'")
    return errors


def run_step(label: str, cmd: list[str], *, env: dict[str, str] | None = None) -> bool:
    t0 = time.monotonic()
    proc = subprocess.run(cmd, cwd=REPO_ROOT, env=env, check=False)
    dt = time.monotonic() - t0
    status = "PASS" if proc.returncode == 0 else f"FAIL (exit {proc.returncode})"
    print(f"[ci_preflight] {label}: {status} ({dt:.1f}s)", flush=True)
    return proc.returncode == 0


def install_hook() -> int:
    proc = subprocess.run(
        ["git", "rev-parse", "--git-path", "hooks/pre-push"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    hook_path = Path(proc.stdout.strip()) if proc.returncode == 0 and proc.stdout.strip() else (
        REPO_ROOT / ".git" / "hooks" / "pre-push"
    )
    if not hook_path.is_absolute():
        hook_path = REPO_ROOT / hook_path
    hook_path.parent.mkdir(parents=True, exist_ok=True)
    fallback_py = sys.executable.replace("\\", "/")
    script = f"""#!/bin/sh
# Auto-installed by scripts/ci_preflight.py --install-hook
# Bypass in emergencies with: git push --no-verify
set -eu
ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

pick_python() {{
  for cand in \\
    "$ROOT/.venv/Scripts/python.exe" \\
    "$ROOT/.venv/bin/python" \\
    "$(command -v python 2>/dev/null || true)" \\
    "$(command -v python3 2>/dev/null || true)" \\
    "{fallback_py}"
  do
    if [ -n "$cand" ] && [ -f "$cand" ] && "$cand" -B -c "import ruff, mypy" >/dev/null 2>&1; then
      printf '%s' "$cand"
      return 0
    fi
  done
  return 1
}}

PY="$(pick_python || true)"
if [ -z "$PY" ]; then
  printf '%s\\n' '[ci_preflight] No Python with ruff and mypy found. Install requirements-ci.txt.' >&2
  exit 1
fi

exec "$PY" -B scripts/ci_preflight.py
"""
    hook_path.write_text(script, encoding="utf-8", newline="\n")
    try:
        mode = hook_path.stat().st_mode
        hook_path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass
    print(f"[ci_preflight] Installed pre-push hook at {hook_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--install-hook",
        action="store_true",
        help="Install local .git/hooks/pre-push hook pointing to this script.",
    )
    args = parser.parse_args(argv)
    if args.install_hook:
        return install_hook()

    ok = True
    wf_errors = check_workflow_paths()
    if wf_errors:
        print("[ci_preflight] Workflow path integrity: FAIL", file=sys.stderr)
        for err in wf_errors:
            print(f"  - {err}", file=sys.stderr)
        ok = False
    else:
        print("[ci_preflight] Workflow path integrity: PASS", flush=True)

    imp_errors = check_internal_imports()
    if imp_errors:
        print("[ci_preflight] Internal import integrity: FAIL", file=sys.stderr)
        for err in imp_errors:
            print(f"  - {err}", file=sys.stderr)
        ok = False
    else:
        print("[ci_preflight] Internal import integrity: PASS", flush=True)

    py = sys.executable
    src_env = {**os.environ, "PYTHONPATH": str(SRC_ROOT)}
    ok = run_step("ruff", [py, "-B", "-m", "ruff", "check", *RUFF_TARGETS]) and ok
    ok = run_step("mypy (--platform linux)", [py, "-B", "-m", "mypy", "--platform", "linux", *MYPY_TARGETS]) and ok
    ok = run_step("config_doctor", [py, "-B", "scripts/config_doctor.py", "--structure-only"], env=src_env) and ok
    ok = run_step("dependency parity", [py, "-B", "tools/check_dependencies.py"]) and ok
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
