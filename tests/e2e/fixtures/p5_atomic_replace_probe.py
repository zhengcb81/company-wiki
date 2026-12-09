"""Real-process driver: atomic replace against hostile Win32 conditions.

Modes:

``directory``
    Replace onto a path that is an existing directory.  WinError 5 (or POSIX
    ``IsADirectoryError``/``EACCES``) must propagate immediately, without the
    transient-contention retry, and must leave the staged file intact.

``locked``
    Hold the destination open, then replace it.  Windows rejects the rename with
    WinError 32 after the bounded retry budget; POSIX replaces it successfully.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from company_wiki import atomic_file


def main(argv: list[str]) -> int:
    mode = argv[0]
    staged = Path(argv[1])
    target = Path(argv[2])
    staged.write_text("replacement payload\n", encoding="utf-8", newline="\n")
    result: dict[str, object] = {"ok": False, "error_type": None, "winerror": None, "errno": None}
    handle = None
    try:
        if mode == "locked" and target.exists() and os.name == "nt":
            handle = target.open("r+b")
        atomic_file.atomic_replace(staged, target)
        result["ok"] = True
    except OSError as exc:
        result["error_type"] = type(exc).__name__
        result["winerror"] = getattr(exc, "winerror", None)
        result["errno"] = getattr(exc, "errno", None)
    finally:
        if handle is not None:
            handle.close()
    result["staged_exists"] = staged.exists()
    result["target_exists"] = target.exists()
    sys.stdout.write(json.dumps(result, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
