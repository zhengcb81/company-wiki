# P3-02B Independent Review — Final pass (third verification)

Reviewer: independent reviewer (not the author of the candidate). Third pass.
Worktree under review: `C:/Temp/s6a/cw-wl`, branch `codex/s6-p3-cwp-install-verification`.
Tree under review: **`f60633fd3` (docs) on top of `ae7b7ac8c` (base-surface guard + Linux run)**,
on top of `849b28ddb`, `a1c9609f8`, `ac08b0035`, `90b7d0a8f`, `a7dacb3b2`, `27abd5b5c`,
base `0616e39a5`. The handoff's `source_sha` is `ae7b7ac8c`, `review_sha` records `ac08b0035`
(the tree my first review ran on).

```
$ git log --oneline -3 && git status --short
f60633fd3 docs(s6): record the closing commit and the Linux run in the handoff
ae7b7ac8c test(s6): restore the base-surface guard and take the proof to Linux
849b28ddb docs(s6): hand over the P3-02B clean-room install acceptance
(empty status — the tree is committed and clean, before and after my runs)
```

All scratch scripts for this pass live in `C:/Temp/s6a/review-scripts`; nothing inside
`C:/Temp/s6a/cw-wl` was created, modified or deleted by me, and nothing under `%TEMP%` was
deleted by me in this pass.

---

## Final verdict

**Accept.** The regression my follow-up caught is genuinely fixed and I verified it by executing
the real test functions against a reverted wheel: with `beautifulsoup4` removed from
`[project].dependencies` in a publish-layout copy outside the checkout, the committed
`test_base_console_commands_start_without_the_optional_sdks` **fails** on the first base command
that cannot start (`company-wiki-company-sources`, rc 1), so the packaging fix is again guarded
executably by the clean-room module in addition to the static packaging contract. The three
residuals from my follow-up are closed as claimed: the declared-universe test now counts only the
proof's own refusal message while still asserting rc 0 and usage, the extras are read from parsed
requirements, and `BASE_CONSOLE_SCRIPTS` is referenced by a test again. The required command
passes on the committed tree: **14 passed in 240.87s, exit 0**, the tree is clean afterwards, and
no scratch root survived in `%TEMP%`. The Linux run is real and its recorded results match the
log (14 passed / 64.56s and 22 passed / 66.15s, both exit 0, WSL Ubuntu with the repository's CI
recipe); the Linux run also validated the tolerant universe closure for a genuine host gap
(`tomli` absent under CPython 3.12). What remains are three small, honestly-bounded evidence
blemishes listed under Residual findings — none of them blocks the card.

---

## Per-item verification

### 1. Regression fix — **verified in code and by executing the real tests on a reverted wheel**

Code (`tests/contract/test_installed_package_acceptance.py`, committed):

```
$ sed -n '203,224p'
    try:
        for name in sorted(declared_console_scripts()):
            before = _diagnostic_state(clean_room)
            completed = _installed(clean_room, name, "--help")
            if name in BASE_CONSOLE_SCRIPTS:
                assert completed.returncode == 0, (
                    name, completed.returncode, completed.stderr)
                assert "usage" in (completed.stdout + completed.stderr).lower(), name
                continue
            if completed.returncode == 0:
                assert "usage" in (completed.stdout + completed.stderr).lower(), name
                continue
            refused_here = (
                _refused_modules(completed.stderr)
                | _diagnostic_refusals(clean_room, before)
            )
            assert refused_here, (name, "the command failed without naming a refused distribution",
                                  completed.stderr)
            for module in refused_here:
                assert module in declared_extras, (name, module, sorted(declared_extras))
```

The seven base commands must start (rc 0 + usage); the starts-or-declared-extra rule applies only
to the commands outside that surface. `BASE_CONSOLE_SCRIPTS` is referenced by a test again:

```
$ grep -rn "BASE_CONSOLE_SCRIPTS" tests/contract/
tests/contract/installed_package_acceptance_fixtures.py:51:BASE_CONSOLE_SCRIPTS = tuple(sorted(BASE_CONSOLE))
tests/contract/test_installed_package_acceptance.py:34:    BASE_CONSOLE_SCRIPTS,
tests/contract/test_installed_package_acceptance.py:208:            if name in BASE_CONSOLE_SCRIPTS:
```

**Revert experiment against the CURRENT test logic** (`C:/Temp/s6a/review-scripts/f4_revert_final.py`):
copied the publish layout outside the checkout, removed `"beautifulsoup4>=4.12.0",` from
`[project].dependencies` in the copy, built the real wheel, installed it into a venv outside the
checkout, then loaded the **committed test module itself** (`importlib` from the repository file),
pointed its `repository_root` at the reverted publish copy, built the clean-room dict exactly as
the module's fixture does, and called the real test functions:

```
test module loaded from: C:\Temp\s6a\cw-wl\tests\contract\test_installed_package_acceptance.py
BASE_CONSOLE_SCRIPTS used by the module: True
reverted pyproject still declares bs4 in base: False
pip wheel exit: 0
pip install exit: 0
wheel base requirements: ['httpx', 'jieba', 'nltk', 'openai', 'python-dotenv', 'pyyaml', 'requests']
>>> test_base_console_commands_start_without_the_optional_sdks: FAILS on the reverted wheel
    assertion payload: ('company-wiki-company-sources', 1, '')
>>> test_no_public_command_imports_an_undeclared_dependency: PASSES on the reverted wheel
>>> test_every_declared_console_script_starts_in_the_clean_room: PASSES on the reverted wheel
clean room removed: True None
```

Which tests fail on the revert, plainly:

* `test_base_console_commands_start_without_the_optional_sdks` — **FAILS** (the first base
  command that cannot start trips the base-surface assertion; the machine-stderr command reports
  its failure off stderr, which is why the payload carries an empty stderr — the base rule does
  not need a refusal name, only rc 0).
* `test_no_public_command_imports_an_undeclared_dependency` — passes, **by documented design**
  (its docstring states the declared universe includes the extras, so `beautifulsoup4`, still
  declared in the `catalog`/`all` extras, stays allowed).
* `test_every_declared_console_script_starts_in_the_clean_room` — passes, **by documented
  design** (the deployment environment).

Together with `tests/contract/test_packaging_contract.py::test_base_dependencies_include_the_identity_html_parser`
(static, reads `pyproject.toml`), the packaging fix is guarded executably again. For comparison,
in my second pass the same experiment printed
`CURRENT base-only test on the reverted wheel: PASSES (no failure)` for all eleven commands.

### 2. Residual 3 — the declared-universe test counts only the proof's own refusal — **closed**

`_blocker_refusals` (`:493-505`) recognises only
`ImportError: optional dependency outside the declared install: <name>`; the universe test uses
it (`:256`) and keeps `assert completed.returncode == 0` and the usage assertion. Probe:

```
RES3 blocker-only on a handled import error: []          # "ModuleNotFoundError: No module named 'lxml'"
RES3 broad on a handled import error:       ['lxml']
RES3 blocker-only on the proof's refusal:   ['bs4']
RES3 broad on the proof's refusal:          ['bs4']
RES3 universe test still asserts rc==0 and usage: 5 occurrences; usage asserted: 4
```

So my false-fail concern (a command reporting a *handled* import error for an absent module being
mistaken for a refusal) is closed, and the guard is not lost: a command that crashes for any
reason still fails the test through the rc==0 assertion. The base-only test deliberately keeps
the broad `_refused_modules` plus the diagnostic channel (`:217-218`) — correct there, because in
a base-only environment an absent module is exactly an undeclared dependency, which is what that
test must catch.

### 3. Residual 4 — extras read from parsed requirements — **closed, one narrow residue**

New fixture function `optional_requirements()`
(`installed_package_acceptance_fixtures.py:182-197`) parses each `Requires-Dist` with
`packaging.requirements.Requirement` and classifies by `_EXTRA_VARIABLE` (`\bextra\b`) against the
canonical marker string; the test's `_optional_requirements` is now a thin wrapper over it.

Probe on a synthetic wheel whose METADATA carries tricky markers:

```
RES4 extras classified by optional_requirements: ['lxml', 'nicepkg', 'oddpkg', 'tomli']
RES4 requests (no marker) classified as extra: False
RES4 oddpkg (word 'extra' as a VALUE) classified as extra: True
RES4 tomli (conditional extra) classified as extra: True
RES4 nicepkg (multi-role extra) classified as extra: True
RES4 base_requirements on the same synthetic wheel: ['requests']
```

Conditional extras and multi-role extras classify correctly, unmarked requirements are excluded,
and `base_requirements` excludes both. One narrow residue survives: a marker whose *value*
contains the word `extra` (`os_name == "extra"`) is still treated as extra-conditioned, because
the check is a word-boundary search over the marker text rather than a semantic walk of the
marker's variables. See Residual findings.

### 4. Residual 5 — the dead constant is referenced again — **closed**

See item 1: `BASE_CONSOLE_SCRIPTS` is imported at `:34` and used at `:208` of the acceptance
module. No dead reference remains.

### 5. Linux run — **recorded results match the log; two evidence observations**

`docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-02b-cwp-install/acceptance/linux-acceptance-run.log`
(UTF-8, committed as `ae7b7ac8c`) records:

```
== P3-02B Linux run ==
2026-11-30T20:48:23Z
Linux DESKTOP-156V213 6.6.87.2-microsoft-standard-WSL2 ... x86_64 GNU/Linux
Python 3.12.3
== disposable environment ==
uv python: /home/zhengcb/.local/share/uv/python/cpython-3.12-linux-x86_64-gnu/bin/python3.12
Using CPython 3.12.13 interpreter at: /home/zhengcb/.local/share/uv/python/cpython-3.12-linux-x86_64-gnu/bin/python3.12
Creating virtual environment with seed packages at: /tmp/cwp-linux-venv
 + pip==26.3
...
Successfully installed ... beautifulsoup4-4.15.0 ... lxml-6.2.1 ... pytest-9.2.0 ...
install exit: 0
No broken requirements found.
pip check exit: 0
Runtime dependency declarations match
dependency parity exit: 0
== acceptance module ==
collected 14 items
tests/contract/test_installed_package_acceptance.py ........             [ 57%]
tests/contract/test_packaging_contract.py ......                         [100%]
======================== 14 passed in 64.56s (0:01:04) =========================
acceptance exit: 0
== repository installed contracts ==
collected 22 items
tests/contract/test_installed_public_entrypoints.py ......               [ 27%]
tests/contract/test_module_owner_isolation.py ................           [100%]
======================== 22 passed in 66.15s (0:01:06) =========================
contracts exit: 0
== worktree state ==
fatal: not a git repository: /mnt/c/Temp/s6a/cw-wl/C:/Users/郑曾波/Projects/company-wiki/.git/worktrees/cw-wl
git status exit: 0
2026-11-30T20:51:54Z
```

Matches what I see, item by item: the claimed counts and durations (14 passed / 64.56s,
acceptance exit 0; 22 passed / 66.15s, contracts exit 0) are exactly what the log records; the
host notes match (WSL2 Ubuntu, uv-managed CPython **3.12.13** — the log's `Python 3.12.3` line is
the WSL system python, while the venv is the uv CPython 3.12.13; venv at `/tmp/cwp-linux-venv`
with pip 26.3 seeded); the environment is the repository's CI recipe
(`pip install -r requirements.txt -r requirements-test.txt -e .`), with `pip check` exit 0 and
dependency parity exit 0; the basetemp decision line shows the repository's own short-basetemp
convention running unchanged on Linux (`relocated: false`); `Ignoring tomli: markers
'python_version < "3.11"' don't match your environment` (log line 21) is the very host gap the
tolerant universe closure was written for — `tomli` is not installed under 3.12, so a strict
universe closure would have raised `MissingHostDistribution`, exactly as the committed
disposition says it did before the fix. The Linux run therefore also validates the
strict/tolerant placement from my follow-up on a second platform.

Two observations worth recording precisely:

* The Linux runner environment installs the **repository editable**
  (`Obtaining file:///mnt/c/Temp/s6a/cw-wl` → "Building editable for company-wiki"). That only
  provides the test runner; the proof inside the acceptance module still builds its own wheel from
  a publish-layout copy and installs it into its own disposable venv, so the clean-room character
  of the evidence is unaffected. Worth one clarifying sentence in the handoff, not a defect.
* The log's worktree-state section is broken evidence: git fails with
  `fatal: not a git repository: .../.git/worktrees/cw-wl` (the linked worktree's `.git` pointer is
  a Windows absolute path) yet the next line prints `git status exit: 0`. The limitation itself is
  disclosed in `handoff.json` → `linux_run.host_notes` ("A linked Windows worktree's `.git`
  pointer is a Windows absolute path, so git status cannot resolve from inside WSL; the worktree
  state is recorded from the Windows side"), and my own Windows-side `git status --short` after
  the runs is empty (item 7). So the substance is covered; the log line that records `exit: 0`
  for a failed git invocation is the blemish (Residual 2).

### 6. Required command on the committed tree — **passes**

```
$ cd /c/Temp/s6a/cw-wl && python -m pytest tests/contract/test_installed_package_acceptance.py \
    tests/contract/test_packaging_contract.py -p no:cacheprovider --no-header -q
collected 14 items
tests\contract\test_installed_package_acceptance.py ........             [ 57%]
tests\contract\test_packaging_contract.py ......                         [100%]
======================= 14 passed in 240.87s (0:04:00) ========================
CW-BASETEMP-CLEANUP {"event": "cleanup", "dir": "C:\\Temp\\s6a\\cw-wl\\.cwpt-93c87971f36b", "existed": true, "removed": true}
EXIT=0
```

Exit code **0** on the committed tree `f60633fd3`. No warning summary appeared, and the basetemp
was removed by the repository's own hook.

### 7. `git status --short` after the runs — **clean**

```
$ git -C C:/Temp/s6a/cw-wl status --short
(empty)
$ git log --oneline -1
f60633fd3 docs(s6): record the closing commit and the Linux run in the handoff
```

Identical before and after my runs; no scratch root survived in `%TEMP%`
(`cwp-install-acceptance-*`: none).

---

## Residual findings

1. **P3 — `optional_requirements()` still classifies a marker whose *value* contains the word
   `extra` as extra-conditioned.** `installed_package_acceptance_fixtures.py:194` searches
   `\bextra\b` over the marker text; a synthetic `Requires-Dist: oddpkg>=1.0; os_name == "extra"`
   is classified as an extra (probe above). Impact is limited to a distribution joining the
   declared-universe / declared-extra sets that does not actually belong there; a semantic check
   (walk the parsed marker for the `extra` variable) would remove the last heuristic.
2. **P3 — the Linux log records `git status exit: 0` for an invocation that failed.** The log's
   worktree-state section shows `fatal: not a git repository: .../.git/worktrees/cw-wl` and then
   `git status exit: 0`. The limitation is disclosed in `handoff.json` → `linux_run.host_notes`
   and I verified the Windows-side worktree state myself (clean), but the log line is wrong
   evidence; it should record "not resolvable from WSL" instead of exit code 0.
3. **P3 — the Linux handoff does not state that the runner environment is an editable install of
   the checkout.** It only provides pytest etc.; the acceptance module's own clean room is
   unaffected (it builds its own wheel). One clarifying sentence in `linux_run.environment` would
   pre-empt the question of whether the Linux proof is clean-room.
4. **P3 (carried over, unchanged) — `_serves_a_checkout` makes the acceptance module
   host-restrictive.** On a host where `company_wiki` is installed non-editably into the borrowed
   site-packages, the leak check fails by design (verified in my follow-up probe). Recording this
   host requirement in the module docstring would keep a future run on such a host from looking
   like a product failure.

Positive results confirmed on this pass: the base-surface guard is restored and executes against
a reverted wheel; `BASE_CONSOLE_SCRIPTS` is live again; the universe test counts only the proof's
own refusal while still requiring rc 0 and usage; extras are read from parsed requirements
(conditional and multi-role extras classify correctly); the required command is green on the
committed tree (14 passed, 240.87s, exit 0); the tree is clean before and after; no scratch root
survived; the Linux run is real, matches its claims, and validated the tolerant universe closure
on a host that genuinely lacks `tomli`; the handoff's `source_sha` (`ae7b7ac8c`) and commit list
are accurate; the committed disposition records my follow-up residuals with their closures.

No file inside `C:/Temp/s6a/cw-wl` was created, modified or deleted by this review, and no
directory under `%TEMP%` was deleted by it.
