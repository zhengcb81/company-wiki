"""Install detached diagnostics before importing the target entry point."""

import runpy
import sys

from company_wiki import runtime_feedback

from .diagnostics import run_background


def _run() -> None:
    sys.argv = sys.argv[1:]
    runpy.run_module(sys.argv[0], run_name="__main__", alter_sys=True)


def main() -> int:
    run_background(_run, detached=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(runtime_feedback.run_cli(main))
