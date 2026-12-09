"""Real-process driver: >=260-char extended-length path round-trip.

Exercises the product's own Win32 extended-length path boundary
(``company_wiki._atomic_path.openable``, ``company_wiki.atomic_file``, and
``company_wiki.diagnostic_logging.RotatingJsonlWriter``) against paths strictly
>= 270 characters on both Windows (even with ``LongPathsEnabled=0``) and POSIX.
Cleans up the deep tree via ``openable()`` before exiting so host teardown never
trips on classic 260-character Win32 directory removal limits.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from company_wiki import atomic_file
from company_wiki._atomic_path import openable
from company_wiki.diagnostic_logging import RotatingJsonlWriter


def _remove_tree(root: Path) -> None:
    ext_root = openable(root)
    if os.name == "nt" and not ext_root.startswith("\\\\?\\"):
        ext_root = "\\\\?\\" + os.path.abspath(ext_root)
    if not os.path.exists(ext_root):
        return
    for current, dirs, files in os.walk(ext_root, topdown=False):
        for name in files:
            os.unlink(os.path.join(current, name))
        for name in dirs:
            os.rmdir(os.path.join(current, name))
    os.rmdir(ext_root)


def main(argv: list[str]) -> int:
    base = Path(argv[0]).resolve()
    deep = base
    while len(str(deep / "annual-report-2025.md")) < 270:
        deep = deep / ("nested_segment_" + "p" * 16)

    target = deep / "annual-report-2025.md"
    staged = deep / "staged-update.tmp"
    log_target = deep / "runtime_events.jsonl"
    assert len(str(target)) >= 270
    assert len(str(log_target)) >= 270

    initial_body = "# ACME 2025\n\nInitial extended-length payload.\n"
    updated_body = "# ACME 2025\n\nReplaced extended-length payload.\n"

    try:
        os.makedirs(openable(deep), exist_ok=True)

        # 1. atomic_output write + read-back at >= 270 chars
        with atomic_file.atomic_output(target, mode="w", encoding="utf-8", newline="\n") as stream:
            stream.write(initial_body)
        with open(openable(target), encoding="utf-8") as stream:
            read_initial = stream.read()

        # 2. atomic_replace + read-back at >= 270 chars
        with open(openable(staged), "w", encoding="utf-8", newline="\n") as stream:
            stream.write(updated_body)
        atomic_file.atomic_replace(staged, target)
        with open(openable(target), encoding="utf-8") as stream:
            read_updated = stream.read()

        # 3. RotatingJsonlWriter write + rotation + read-back at >= 270 chars
        writer = RotatingJsonlWriter(log_target, max_bytes=256, backup_count=12)
        written = 0
        for idx in range(6):
            assert writer.write({"event": "long_path_probe", "index": idx, "pad": "x" * 40})
            written += 1

        ext_deep = openable(deep)
        if os.name == "nt" and not ext_deep.startswith("\\\\?\\"):
            ext_deep = "\\\\?\\" + os.path.abspath(ext_deep)
        log_files = sorted(
            name
            for name in os.listdir(ext_deep)
            if name.startswith("runtime_events.jsonl") and not name.endswith(".lock")
        )
        recovered_indices: set[int] = set()
        for name in log_files:
            with open(os.path.join(ext_deep, name), encoding="utf-8") as stream:
                for line in stream:
                    text = line.strip()
                    if text:
                        recovered_indices.add(int(json.loads(text)["index"]))

        report = {
            "target_length": len(str(target)),
            "log_target_length": len(str(log_target)),
            "extended_prefix_used": openable(target).startswith("\\\\?\\"),
            "atomic_write_ok": read_initial == initial_body,
            "atomic_replace_ok": read_updated == updated_body,
            "rotating_log_ok": len(recovered_indices) == written and len(log_files) > 1,
            "rotated_files": len(log_files),
            "written_events": written,
            "recovered_events": len(recovered_indices),
        }
        sys.stdout.write(json.dumps(report, sort_keys=True) + "\n")
        return 0
    finally:
        _remove_tree(base)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
