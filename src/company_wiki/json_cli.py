"""Shared JSON CLI argument parser and compact JSON-line stream helper."""

from __future__ import annotations

import argparse
import json
from typing import Any, NoReturn


class JsonArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that raises ValueError so JSON transports emit structured errors."""

    def error(self, message: str) -> NoReturn:
        raise ValueError(message)


def write_json_line(stream: Any, value: dict[str, Any]) -> None:
    """Write one compact ASCII JSON line to a text or binary-backed stream and flush."""
    payload = (
        json.dumps(
            value, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")
    binary_stream = getattr(stream, "buffer", None)
    if binary_stream is None:
        stream.write(payload.decode("utf-8"))
    else:
        binary_stream.write(payload)
    stream.flush()


__all__ = ["JsonArgumentParser", "write_json_line"]
