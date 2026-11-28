"""Run a configured quality check without allocating a Windows console."""

from __future__ import annotations

import os
import subprocess
import sys


def main(argv: list[str]) -> int:
    """Keep the check's output and exit status in the calling hook."""
    if not argv:
        print("Provide a quality check command.", file=sys.stderr)
        return 2
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        completed = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            creationflags=creationflags,
            check=False,
        )
    except OSError as error:
        print(f"Could not start {argv[0]}: {error}", file=sys.stderr)
        return 1
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
