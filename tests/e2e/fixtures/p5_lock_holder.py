"""Hold the catalog operation lock so a running CLI can be killed mid-operation.

The holder writes a readiness file after the lock is actually held, which makes
"the victim is blocked inside the operation" a fact the test can observe rather
than a sleep-based guess.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from company_wiki.source_catalog.lock import CatalogOperationLock


def main(argv: list[str]) -> int:
    catalog_dir = Path(argv[0])
    seconds = float(argv[1])
    ready = Path(argv[2])
    lock = CatalogOperationLock(catalog_dir, operation="p5-lock-holder")
    with lock:
        ready.write_text("held\n", encoding="utf-8", newline="\n")
        time.sleep(seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
