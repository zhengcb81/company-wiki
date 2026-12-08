"""Real-process driver: durable rotating JSONL append across processes.

Each process appends ``count`` records to one shared, small-rotation log so that
several rollovers happen under genuine multi-process contention.  The parent then
counts the records that survived in the file and its backups.
"""

from __future__ import annotations

import sys
from pathlib import Path

from company_wiki.diagnostic_logging import RotatingJsonlWriter


def main(argv: list[str]) -> int:
    path = Path(argv[0])
    count = int(argv[1])
    max_bytes = int(argv[2])
    writer = RotatingJsonlWriter(path, max_bytes=max_bytes, backup_count=24)
    written = 0
    for index in range(count):
        if writer.write({"process": argv[3], "index": index, "payload": "x" * 120}):
            written += 1
    sys.stdout.write(f"{written}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
