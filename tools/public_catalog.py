"""Canonical live CLI launcher for public company_wiki.source_catalog commands.

Lets external consumers (such as filing-fetch scheduled refresh) invoke the
canonical company-wiki checkout directly without frozen .runtime/ snapshots.
"""

from __future__ import annotations

import os
from pathlib import Path
import runpy
import sys

_ALLOWED_MODULES = frozenset({
    "cli",
    "source_query_cli",
    "source_reader_cli",
    "local_prepare_cli",
    "transcript_import_cli",
    "financial_statements.cli",
})


def main() -> int:
    source_dir = str(Path(__file__).resolve().parents[1] / "src")
    sys.path.insert(0, source_dir)
    os.environ["PYTHONPATH"] = os.pathsep.join(
        filter(None, (source_dir, os.environ.get("PYTHONPATH")))
    )
    if len(sys.argv) < 2 or sys.argv[1] not in _ALLOWED_MODULES:
        allowed = ", ".join(sorted(_ALLOWED_MODULES))
        sys.stderr.write(f"usage: public_catalog.py <{allowed}> [args...]\n")
        return 2
    module = sys.argv.pop(1)
    runpy.run_module("company_wiki.source_catalog." + module, run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
