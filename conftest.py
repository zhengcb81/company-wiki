"""Product-side short-basetemp convention (card I-14-F).

WinError 206 (ERROR_FILENAME_EXCED_RANGE) kills the worker-bootstrap contract nodes when
the *resolved* ``--basetemp`` sits deep enough that the paths the suite generates under it
cross the classic Win32 260-character budget consumed by non-``\\\\?\\`` participants
(``powershell.exe``, ``os.mkdir`` on this platform).  Observed bands (I-14-C r5 §4a, frozen):
resolved basetemp 173/174 chars → 12/12 failures across two trees; 80/81 chars → 12/12
passes.  The convention therefore relocates an over-deep basetemp to a fresh short
directory instead of asking callers to move their cwd.

Criterion (judgable; constants per OWNER_DECISIONS.md §16 E-1 — verbatim ruling
「E-1: 150/60」, the conservative-reroute option that OVERRIDES the keep-86
recommendation; see this card's decision.md / oracle.md §0+§2):

    relocate  iff  len(resolved_basetemp) + GENERATION_RESERVE > WIN32_PATH_LIMIT
    resolved_basetemp = basetemp                (absolute)
                      = cwd / basetemp          (relative — cwd enters here)
    WIN32_PATH_LIMIT   = 210  (empirical: generated totals ≤ ~205 are repeatedly clean,
                               240 degrades (spawn degeneration after 3 attempts), 253/278
                               hard-fail; 210 sits just above the clean envelope)
    GENERATION_RESERVE = 150  (the LONGEST suffix either bootstrap node builds under
                               basetemp: the LOGON node's launcher redirect log, measured
                               by the I-14-F independent reviewer on two PASSING unrouted
                               runs (basetemps 74 and 81):
                                 31   test dir "test_logon_wrapper_detaches_a_0"
                               + 24   "\\project path with spaces"   (logon-only level)
                               + 12   "\\fake-project"
                               + 15   "\\.source_catalog"
                               + 63   "\\worker_stdout-<32hex>-attempt-0001.log"
                               +  5   separators                                    = 150
                               The CHILD node's measured suffix is 125 (basetemps 75/116/174),
                               NOT the previously documented 124: the old arithmetic
                               "31 + 13 + 79" was internally wrong (it sums to 123 ≠ 124) and
                               it described only the child node, omitting the logon node's
                               deeper project root — the exact omission that made the old
                               "unrouted max 210" claim false (logon actually reached
                               86 + 150 = 236 unrouted). 150 ≥ 125 covers BOTH nodes.)
    ⇒ BASETEMP_MAX_CHARS = 60  (relocate iff len > 60).
    Calibration history: the first frozen guess (260/100 ⇒ 160) was FALSIFIED by attempt
    evidence — basetemp 155/156 placements failed with literal WinError 206 / dead launcher
    spawns; the second guess (240/124 ⇒ 116) failed its boundary probe (basetemp 116
    unrouted: child spawn degeneration after 3 of 19 attempts, oracle Addendum C); the third
    (210/124 ⇒ 86) under-reserved the LOGON node (reviewer R-1: real unrouted max 236).
    FINAL: owner §16 E-1 chose 150/60 — relocate iff len > 60, so every UNRELOCATED placement
    satisfies len ≤ 60 by construction and every generated total is ≤ 60 + 150 = 210 for the
    logon node (≤ 60 + 125 = 185 for the child): the margin is STRUCTURAL, not nominal.
    Boundary pair (pinned by unit tests + integration sweep): 60 ⇒ 210 unrelocated,
    61 ⇒ 211 relocated; basetemps 61–86 relocate (I-14-F's recorded 69/68, 76/75, 82/81
    no-reroute controls are superseded — written reason wherever recorded: "owner §16 E-1
    chose 150/60; this control's unrouted expectation is superseded").

Fallback: a fresh empty ``<shortest-owned-root>/.cwpt-<12hex>`` per relocating session
(never an attempt/evidence root, never reused), removed in ``pytest_unconfigure``.
The CI parent supplies and reclaims its own scratch after pytest exits. The
default pytest path is measured too; it is not assumed to be short because it comes from
``%TEMP%``.
No pytest.ini option is loosened; sessions with a within-budget basetemp are untouched
apart from one decision record.

Machine-readable evidence: each session appends JSON lines (``event=decision`` /
``event=cleanup``) to ``$CW_BASETEMP_DECISION_FILE`` when that env var is set, and prints
``CW-BASETEMP-DECISION {...}`` / ``CW-BASETEMP-CLEANUP {...}`` lines to stdout.
``CW_SHORT_BASETEMP_DISABLE=1`` opts out (A/B testing); ``CW_BASETEMP_FALLBACK_ROOT``
overrides the fallback parent (tests only).
"""

from __future__ import annotations

import gc
import getpass
import json
import os
import shutil
import stat
import tempfile
import uuid
from pathlib import Path

from tools.pytest_scratch import FALLBACK_ROOT_ENV as FALLBACK_ROOT_ENV
from tools.pytest_scratch import PARENT_BASETEMP_ENV, short_scratch_root

WIN32_PATH_LIMIT = 210
GENERATION_RESERVE = 150  # owner §16 E-1; logon node's measured suffix (child: 125)
BASETEMP_MAX_CHARS = WIN32_PATH_LIMIT - GENERATION_RESERVE  # 60; relocate iff len > 60
FALLBACK_DIR_PREFIX = ".cwpt-"
FALLBACK_DIR_RANDOM_HEX = 12
DISABLE_ENV = "CW_SHORT_BASETEMP_DISABLE"
DECISION_FILE_ENV = "CW_BASETEMP_DECISION_FILE"
DECISION_PREFIX = "CW-BASETEMP-DECISION "
CLEANUP_PREFIX = "CW-BASETEMP-CLEANUP "


def resolve_basetemp(cwd, requested) -> Path:
    """Absolute path the suite will actually use; a relative basetemp resolves vs cwd."""
    requested_path = Path(requested)
    if requested_path.is_absolute():
        return requested_path
    return Path(cwd) / requested_path


def default_basetemp_probe(temp_root=None, user=None) -> Path:
    """Conservative upper-bound path for pytest's automatically chosen basetemp.

    pytest creates ``<temp>/pytest-of-<user>/pytest-<n>``.  Use a wide numeric
    suffix so the decision is independent of prior pytest sessions.
    """
    root = Path(temp_root) if temp_root is not None else Path(tempfile.gettempdir())
    username = user if user is not None else getpass.getuser()
    return root / f"pytest-of-{username}" / "pytest-999999999999"


def needs_short_path_fallback(
    cwd,
    requested,
    *,
    win32_path_limit: int = WIN32_PATH_LIMIT,
    generation_reserve: int = GENERATION_RESERVE,
) -> bool:
    effective = default_basetemp_probe() if requested is None else resolve_basetemp(cwd, requested)
    return len(str(effective)) + generation_reserve > win32_path_limit


def decide(cwd, requested, *, disabled: bool = False) -> dict:
    """Frozen judgement for one session; pure apart from reading the filesystem length."""
    defaulted = requested is None
    effective = default_basetemp_probe() if defaulted else resolve_basetemp(cwd, requested)
    info = {
        "event": "decision",
        "requested_basetemp": str(effective),
        "requested_basetemp_len": len(str(effective)),
        "cwd_len": len(str(cwd)),
        "threshold": BASETEMP_MAX_CHARS,
        "win32_path_limit": WIN32_PATH_LIMIT,
        "generation_reserve": GENERATION_RESERVE,
    }
    if disabled:
        info.update(relocated=False, reason="disabled-by-env")
        return info
    if needs_short_path_fallback(cwd, requested):
        reason = "default-basetemp-exceeds-budget" if defaulted else "resolved-basetemp-exceeds-budget"
        info.update(relocated=True, reason=reason)
    else:
        reason = "default-basetemp-within-budget" if defaulted else "within-budget"
        info.update(relocated=False, reason=reason)
    return info


def fallback_root() -> Path:
    return short_scratch_root(Path(__file__).resolve().parent)


def make_fallback_dir(root=None) -> Path:
    """Fresh, empty, session-unique directory; caller owns its removal."""
    base = Path(root) if root is not None else fallback_root()
    candidate = base / f"{FALLBACK_DIR_PREFIX}{uuid.uuid4().hex[:FALLBACK_DIR_RANDOM_HEX]}"
    candidate.mkdir()
    return candidate


def _record(decision: dict) -> None:
    print(DECISION_PREFIX + json.dumps(decision, ensure_ascii=True), flush=True)
    path = os.environ.get(DECISION_FILE_ENV)
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(decision, ensure_ascii=True) + "\n")


def _extended_length_path(path: Path) -> str:
    """Windows extended-length form so deep pytest scratch can be reaped."""
    text = os.path.abspath(str(path))
    if os.name == "nt" and not text.startswith("\\\\?\\"):
        return "\\\\?\\" + text
    return text


def _remove_readonly(function, path, exc_info) -> None:
    """Retry owned pytest scratch cleanup after clearing Git's read-only bit."""
    error = exc_info[1]
    if not isinstance(error, PermissionError):
        raise error
    metadata = os.lstat(path)
    reparse_point = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    if stat.S_ISLNK(metadata.st_mode) or (
        getattr(metadata, "st_file_attributes", 0) & reparse_point
    ):
        raise PermissionError(f"refusing to change permissions on a link or reparse point: {path}")
    mode = stat.S_IREAD | stat.S_IWRITE
    if os.path.isdir(path):
        mode |= stat.S_IEXEC
    os.chmod(path, mode)
    function(path)


def pytest_configure(config) -> None:
    requested = getattr(config.option, "basetemp", None)
    cwd = os.getcwd()
    decision = decide(cwd, requested, disabled=bool(os.environ.get(DISABLE_ENV)))
    if requested is not None and str(resolve_basetemp(cwd, requested)) == os.environ.get(PARENT_BASETEMP_ENV):
        # The launcher already selected the shortest owned root. Only it can
        # reap scratch after Windows releases handles held by this process.
        decision.update(relocated=False, reason="parent-owned")
    if not decision.get("relocated"):
        _record(decision)
        return
    fallback = make_fallback_dir()
    config.option.basetemp = str(fallback)
    config._cw_basetemp_requested = decision["requested_basetemp"]
    config._cw_basetemp_fallback = fallback
    decision["effective_basetemp"] = str(fallback)
    decision["effective_basetemp_len"] = len(str(fallback))
    _record(decision)


def pytest_unconfigure(config) -> None:
    fallback = getattr(config, "_cw_basetemp_fallback", None)
    if fallback is None:
        return
    fallback_path = Path(fallback)
    record = {
        "event": "cleanup",
        "dir": str(fallback_path),
        "existed": fallback_path.exists(),
    }
    gc.collect()
    shutil.rmtree(_extended_length_path(fallback_path), onerror=_remove_readonly)
    record["removed"] = not fallback_path.exists()
    print(CLEANUP_PREFIX + json.dumps(record, ensure_ascii=True), flush=True)
    path = os.environ.get(DECISION_FILE_ENV)
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=True) + "\n")
