# P3-02B Independent Review — Follow-up (re-verification of the finding-closure commit)

Reviewer: independent reviewer (not the author of the candidate). Second pass.
Worktree under review: `C:/Temp/s6a/cw-wl`, branch `codex/s6-p3-cwp-install-verification`.
Previous review target: `ac08b0035`. This pass: **HEAD `849b28ddb` (docs) on top of `a1c9609f8`
(finding closure)**, plus the working tree, which is NOT clean — see the state note below.

```
$ git log --oneline -3
849b28ddb docs(s6): hand over the P3-02B clean-room install acceptance
a1c9609f8 test(s6): close the independent review findings on the acceptance module
ac08b0035 test(s6): read the base command surface from the repository that owns it
```

**State note (read this first).** The working tree is not at the review target. After my runs:

```
$ git -C C:/Temp/s6a/cw-wl status --short
 M docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-02b-cwp-install/acceptance/cleanup-receipt.json
 M docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-02b-cwp-install/handoff.json
 M docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-02b-cwp-install/handoff.md
 M docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-02b-cwp-install/open-items.md
 M tests/contract/test_installed_package_acceptance.py
```

The five modified files carry exactly the finding-6 fix (budget-policy synthesis) plus its
evidence updates, and they are **uncommitted**. Commit `a1c9609f8` still contains the old
copy-the-production-file code (`git show a1c9609f8` →
`(repository_root() / "config" / "resource_budget.yaml").read_bytes()`, zero occurrences of
`write_policy`), and the **committed** `cleanup-receipt.json` in `849b28ddb` still names a
scratch pattern (`%TEMP%/p302b-*`) that matches nothing the code creates
(`make_clean_room(prefix="cwp-install-acceptance-")`); the working tree corrects both.
The required pytest command therefore ran on `a1c9609f8 + 849b28ddb + uncommitted`.

---

## Follow-up verdict

Five of the seven findings are genuinely closed and I verified each by probe: the `assert refused`
guard is in, the requirement closure now uses real `packaging` marker semantics with a
`MissingHostDistribution` error that is strict exactly where a missing distribution would distort
the conclusion (and conditional requirements such as `exceptiongroup` on Python 3.13 no longer
break it), the disposable-tree removal retries and reports a surviving path instead of swallowing
it, the checkout-leak check now catches the other-checkout case I reported without false-positiving
on the venv or the borrowed site-packages, and `PYTHONHOME`/`PYTHONSTARTUP` are cleared. The
required command passes: **14 passed in 280.80s, exit 0**, with no scratch roots left in `%TEMP%`.
However, the fix for findings 1/2 introduces a **regression that removes the executable guard for
the packaging fix**: the base-only test now iterates all eleven console scripts and accepts any
failure whose refusal names a distribution declared in an extra — and since `beautifulsoup4`
remains declared in the `catalog`/`all` extras, my revert experiment shows all four base commands
failing with a `bs4` refusal while the test **passes**. `BASE_CONSOLE_SCRIPTS` is now imported by
nothing. After `a1c9609f8`, the revert would be caught only by the static
`test_packaging_contract.py::test_base_dependencies_include_the_identity_html_parser` (which reads
`pyproject.toml`), not by the clean-room module that exists to prove it. In addition, the
finding-6 synthesis and its evidence updates exist only uncommitted. Accept is therefore held at
accept-with-open-items: the card must either restore a base-surface assertion in the base-only
test or accept that the clean room no longer proves the thing it was built to prove.

---

## Per-finding verification

### 1 + 2 (P1) — the two dependency tests and the base surface — **docstrings honest, but the fix regresses**

What changed (`tests/contract/test_installed_package_acceptance.py`):

* `test_every_declared_console_script_starts_in_the_clean_room` (`:169-178`) now discloses in its
  docstring that "The dependency environment is the deployment one".
* `test_no_public_command_imports_an_undeclared_dependency` (`:227-236`) now states: "The declared
  universe is the base requirements plus every optional extra ... it does not prove that the base
  surface is free of extras, which is what the base-only test above proves."
* `test_base_console_commands_start_without_the_optional_sdks` (`:185-224`) now iterates
  `sorted(declared_console_scripts())` — **all eleven commands, not the seven base ones** — and
  applies this rule to every command:

```python
if completed.returncode == 0:
    assert "usage" in (completed.stdout + completed.stderr).lower(), name
    continue
refused_here = (_refused_modules(completed.stderr) | _diagnostic_refusals(clean_room, before))
assert refused_here, (name, "the command failed without naming a refused distribution",
                      completed.stderr)
for module in refused_here:
    assert module in declared_extras, (name, module, sorted(declared_extras))
```

The disposition says the new rule is for "非 base 命令" (commands outside the base surface). In
code it is applied to **every** command, because `BASE_CONSOLE_SCRIPTS`
(`installed_package_acceptance_fixtures.py:51`) is no longer imported by any test — verified:

```
$ grep -rn "BASE_CONSOLE_SCRIPTS" tests/contract/
tests/contract/installed_package_acceptance_fixtures.py:51:BASE_CONSOLE_SCRIPTS = tuple(sorted(BASE_CONSOLE))
(no other reference)
```

and `BASE_CONSOLE` in `test_installed_public_entrypoints.py:44` is likewise now referenced only
by the fixtures' dead constant. The base surface is not exercised anywhere as a set.

**Revert experiment against the CURRENT test logic** (item 3 of the task): copied the publish
layout outside the checkout, removed `beautifulsoup4>=4.12.0` from `[project].dependencies` in the
copy, built the real wheel, installed it into a venv outside the checkout, and executed the
current bodies of both dependency tests verbatim (fixture helpers imported from the repo):

```
reverted base dependencies contain beautifulsoup4: False
pip wheel exit: 0 / pip install exit: 0
base_requirements: ['httpx', 'jieba', 'nltk', 'openai', 'python-dotenv', 'pyyaml', 'requests']
'bs4' allowed: False | 'bs4' refused: True
declared_extras contains 'bs4': True
  company-wiki-collect-announcement  exit=0 usage=True -> PASSES(starts)
  company-wiki-company-sources       exit=1 -> PASSES(refusal names declared extra ['bs4'])
  company-wiki-identify              exit=1 -> PASSES(refusal names declared extra ['bs4'])
  company-wiki-narrative-batch       exit=1 -> PASSES(refusal names declared extra ['lxml'])
  company-wiki-narrative-read        exit=1 -> PASSES(refusal names declared extra ['lxml'])
  company-wiki-source-catalog        exit=1 -> PASSES(refusal names declared extra ['bs4'])
  company-wiki-source-export         exit=0 usage=True -> PASSES(starts)
  company-wiki-source-export-v2      exit=1 -> PASSES(refusal names declared extra ['bs4'])
  company-wiki-source-query          exit=1 -> PASSES(refusal names declared extra ['bs4'])
  company-wiki-source-read           exit=1 -> PASSES(refusal names declared extra ['bs4'])
  company-wiki-transcript-import     exit=0 usage=True -> PASSES(starts)
>>> CURRENT base-only test on the reverted wheel: PASSES (no failure)
'bs4' in universe: True
  (all eleven: exit=0 refused=[] -> PASSES)
>>> CURRENT declared-universe test on the reverted wheel: PASSES (no failure)
```

So **both** executable dependency tests now pass on the reverted wheel. The four commands that the
original packaging defect broke — `source-read`, `source-query`, `company-sources`,
`source-export-v2` — fail with a `bs4` refusal and are accepted because `bs4 ∈ declared_extras`.
The disposition's claim "base 面不含 extra 的保证由 base-only 测试承担" is no longer true in code.

What still guards the fix after the revert:

* `tests/contract/test_packaging_contract.py::test_base_dependencies_include_the_identity_html_parser`
  — static, reads `pyproject.toml` directly, would fail. This is the only test that checks the
  declaration.
* `tests/contract/test_module_owner_isolation.py::test_base_console_modules_import_without_optional_sdks`
  (`:269`, parametrised over `_BASE_CONSOLE_MODULES`) — in-process import with a hardcoded refusal
  list that includes `bs4`; it would fail on the revert, but it proves the *code* needs bs4, not
  that the *metadata* declares it, and it runs against the checkout's `src`, not the installed
  wheel.

Side observation (positive): the diagnostic-channel fix works. In the revert run, the refusals of
machine-stderr commands (`company-sources`, `source-export-v2`, `identify`, `source-read`) were
named even though those commands write their failure off stderr — captured by
`_diagnostic_refusals` from `cwd/.local/state/company-wiki/observations/*.diagnostic.json`.

### 3 (P2) — `assert refused` in the base-closure test — **closed**

```
$ sed -n '195,199p' tests/contract/test_installed_package_acceptance.py
    requirements = base_requirements(clean_room["wheel"])
    closure = requirement_closure(requirements)
    allowed = import_names_of(closure) | {"company_wiki"}
    refused = set(blocked_import_names(allowed))
    assert refused, "the host environment offers no distribution to compare"
```

The universe test keeps its own guard (`:242`).

### 4 (P2) — marker semantics and `MissingHostDistribution` — **closed, strictness placed correctly**

Code: `base_requirements()` (`installed_package_acceptance_fixtures.py:154-178`) parses each
`Requires-Dist` with `packaging.requirements.Requirement` and keeps it only if
`requirement.marker is None or requirement.marker.evaluate()`;
`requirement_closure(..., strict=True)` (`:181-212`) raises `MissingHostDistribution(name)` when a
declared distribution is absent from the host, and skips non-applicable markers.

Probes (run against the repo's current fixture module):

```
F4 closure(httpx) strict: OK
F4 missing root strict raises MissingHostDistribution: definitely-not-a-real-dist-xyz
F4 missing root tolerant returns: set()
F4 anyio conditional deps: ['exceptiongroup>=1.0.2; python_version < "3.11"',
                            'idna>=2.8',
                            'typing_extensions>=4.5; python_version < "3.13"',
                            'trio>=0.32.0; extra == "trio"']
F4 exceptiongroup in httpx closure: False      # host has no exceptiongroup; marker says <3.11
host: exceptiongroup NOT INSTALLED, packaging 25.0
Marker('extra == "catalog"').evaluate() -> False
Marker('python_version < "3.11"').evaluate() -> False
```

Strictness placement, checked one by one:

* base closure (base test) — `strict=True` (`:196`): correct, a missing base distribution would
  shrink the closure and poison the refused set.
* universe closure (undeclared-dependency test) — `strict=True` (`:240`): correct, a missing
  declared distribution would produce false refusals there; the strict error names the
  distribution instead.
* extras closure for the base test's attribution — `strict=False`
  (`_declared_extra_import_names`, `:554-564`): correct, a missing optional family cannot be the
  reason a command refuses, and the docstring says so.
* conditional requirements: on this interpreter (3.13), `typing_extensions>=4.5;
  python_version < "3.13"` and `exceptiongroup>=1.0.2; python_version < "3.11"` are both excluded
  before the closure walk, so the strict closure no longer breaks on the absent `exceptiongroup` —
  exactly the case the disposition names. (Under the old substring logic both would have been
  walked into, and `exceptiongroup` missing from the host would have been silently dropped.)

### 5 (P2) — cleanup retries and a reported survivor — **closed**

Code: `remove_tree(root, attempts=4)` (`installed_package_acceptance_fixtures.py:317-331`) retries
with increasing backoff and returns the surviving path; the fixture turns a survivor into a
`RuntimeWarning` (`test_installed_package_acceptance.py:110-117`).

Probe (locked file held open without `FILE_SHARE_DELETE`, i.e. the Windows case that produced
`WinError 145` in my first review):

```
F5 survivor: C:\Users\郑曾波\AppData\Local\Temp\rm-probe3-vnqnznl8
F5 warning recorded: ['RuntimeWarning: the disposable environment survived the cleanup and has to be removed by hand: C:\\Users\\郑曾波\\Ap...']
F5 after unlock, removal returns: None
```

The warning surfaces under pytest because `pytest.ini` sets no `filterwarnings` policy. My
required run left no scratch root behind:

```
$ ls -d /c/Users/郑曾波/AppData/Local/Temp/cwp-install-acceptance-* 2>/dev/null || echo "(none)"
(none)
```

### 6 (P2) — budget policy synthesized instead of copied — **fixed, but only in the working tree**

Commit `a1c9609f8` still contains the production-file copy:

```
$ git show a1c9609f8:tests/contract/test_installed_package_acceptance.py | sed -n '525,537p'
def _budget_policy(clean_room) -> Path:
    """Copy the deployment's budget policy next to the acceptance data.
    ...
    policy.write_bytes(
        (repository_root() / "config" / "resource_budget.yaml").read_bytes()
    )
```

`grep -c "write_policy"` on that blob: `0`. The synthesis is the uncommitted working-tree change
(`_budget_policy` → `from unit.test_resource_budget_policy import write_policy`), which is what my
required pytest run executed. On the working tree the property holds:

```
F6 synthesized policy: True ...\Temp\policy-probe-oq5501pl\resource_budget.yaml
F6 values: BudgetPolicy(cumulative_tokens=10000000, cumulative_micro_usd=20000000,
           company_token_target=150000, company_micro_usd_target=1000000,
           document_work_limit=16000000)
F6 fixture reads any production file: False
F6 repo deployed config values: {'schema_version': 'company-wiki-budget-policy/1',
 'external_model': {'cumulative_tokens': 10000000, 'cumulative_micro_usd': 20000000},
 'company_allocation': {'enforcement': 'soft', 'target_tokens': 150000,
  'target_micro_usd': 1000000}, 'document_processing': {'max_work_units': 16000000}}
```

`write_policy` (`tests/unit/test_resource_budget_policy.py:48-51`) writes a module-level `BASE`
dict — it reads no file — and the synthesized values are identical to the deployed
`config/resource_budget.yaml`, so the acceptance batch exercises the same ceiling without
touching production configuration. The working-tree `cleanup-receipt.json` (schema
`p3-02b-cleanup/2`) records this correctly; the committed `849b28ddb` version does not (it
describes `%TEMP%/p302b-*`, a pattern nothing creates).

### 7 (P2) — checkout-leak check generalised — **closed; catches my original case; no false positive on the venv**

New logic (`test_installed_package_acceptance.py:279-308`): entries under the disposable venv are
excluded first, then `_serves_a_checkout(entry)` flags any directory that is inside the reviewed
worktree **or** contains `company_wiki/__init__.py`.

```
F7 borrowed host site-packages serves a checkout: False     # C:/Miniconda/Lib/site-packages
F7 primary checkout src serves a checkout: True             # C:/Users/郑曾波/Projects/company-wiki/src
F7 reviewed worktree serves a checkout: True                # C:/Temp/s6a/cw-wl
F7 simulated non-editable install dir serves a checkout: True
F7 empty scratch dir serves a checkout: False
```

So the case I reported (the host's editable install of this project pointing at a different
checkout) is now caught by construction, and the venv's own site-packages and the borrowed host
site-packages do not false-positive (the host's company_wiki is editable, so no package directory
exists under it). Residual worth recording: on a host where `company_wiki` is installed
non-editably into the borrowed site-packages, `_serves_a_checkout` returns True for it and the
test fails — strict by design, but a new portability constraint that the module should document.

### 10 (P3) — `PYTHONHOME` / `PYTHONSTARTUP` cleared — **closed**

```
F10 PYTHONHOME in env: False | PYTHONSTARTUP in env: False | PYTHONPATH in env: False
(installed_package_acceptance_fixtures.py:128-129 pops all three)
```

### Required command on the current tree — **passes**

```
$ cd /c/Temp/s6a/cw-wl && python -m pytest tests/contract/test_installed_package_acceptance.py \
    tests/contract/test_packaging_contract.py -p no:cacheprovider --no-header -q
collected 14 items
tests\contract\test_installed_package_acceptance.py ........             [ 57%]
tests\contract\test_packaging_contract.py ......                         [100%]
======================= 14 passed in 280.80s (0:04:40) ========================
CW-BASETEMP-CLEANUP {"event": "cleanup", "dir": "C:\\Temp\\s6a\\cw-wl\\.cwpt-8ddd6d718a67", "existed": true, "removed": true}
EXIT=0
```

(The disposition records `8 items` green in 215s; this tree also contains
`test_packaging_contract.py`, hence 14. The basetemp was removed by the repository's own hook.)

### `git status --short` after the runs — **unchanged from before the runs**

```
 M docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-02b-cwp-install/acceptance/cleanup-receipt.json
 M docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-02b-cwp-install/handoff.json
 M docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-02b-cwp-install/handoff.md
 M docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-02b-cwp-install/open-items.md
 M tests/contract/test_installed_package_acceptance.py
```

No new path appeared, nothing of mine is inside the repository, and no scratch root survived
(`%TEMP%`/`cwp-install-acceptance-*`: none).

---

## Residual findings

1. **P1 — the clean-room module no longer proves the packaging fix it was written to prove.**
   `tests/contract/test_installed_package_acceptance.py:185-224` applies the
   "failure must name a declared extra" rule to **every** command, including the seven base
   commands, and `BASE_CONSOLE_SCRIPTS` is referenced by no test
   (`installed_package_acceptance_fixtures.py:51` is dead). My revert experiment (above) shows
   the four base commands failing with a `bs4` refusal and the test passing. Fix direction: for
   `BASE_CONSOLE_SCRIPTS`, require `returncode == 0` and usage (as before); apply the
   starts-or-declared-extra rule only to the commands outside the base surface — which is what
   the disposition says it intended. Until then the revert is caught only by the static
   `test_packaging_contract.py` contract.
2. **P1 — the finding-6 fix and its evidence are uncommitted.** `a1c9609f8` still copies the
   production `config/resource_budget.yaml` (`git show a1c9609f8` proves it), and the committed
   `cleanup-receipt.json` in `849b28ddb` names a scratch pattern (`%TEMP%/p302b-*`) that matches
   nothing the code creates. The working tree fixes all of this; none of it is in a commit. The
   card cannot be closed on the stated commits until these files are committed.
3. **P2 — `_refused_modules` now treats any `No module named 'X'` as a refusal**
   (`test_installed_package_acceptance.py:462-478`). In the base-only test this is right (an
   undeclared absent import fails the test, as desired). In the universe test it strengthens
   `assert not refused_here` in a way that can false-fail if a command ever prints a *handled*
   import error for a module absent from the host; the strict universe closure prevents the
   declared-distribution variant of this, so the exposure is limited to never-declared modules
   mentioned in handled errors. Not observed in this run (14 passed), but worth a comment or a
   narrowing to the blocker's own message for the universe test.
4. **P3 — `_optional_requirements` still identifies extras by the substring `"extra =="`**
   (`test_installed_package_acceptance.py:539-551`) while the closure now uses real marker
   parsing; a marker containing the word `extra` in another role would be misclassified. Impact is
   limited to which requirements count as extras for the universe and for the base test's
   attribution.
5. **P3 — dead base-surface constants.** `BASE_CONSOLE_SCRIPTS`
   (`installed_package_acceptance_fixtures.py:51`) and `BASE_CONSOLE`
   (`test_installed_public_entrypoints.py:44`) are now referenced only by each other (the
   fixtures import the latter to define the former). Either restore the base-surface assertion
   (finding 1 above) or delete the constants, so the list does not read as if it were enforced.
6. **P3 — evidence drift.** The disposition table's row for finding 6 records "已披露"
   (disclosure) while the coordinator's closure claim says "synthesizes"; the truth is the
   synthesis, and it is uncommitted. `handoff.json`/`handoff.md`/`open-items.md` working-tree
   versions are consistent with the synthesis; the committed ones are not.

Positive results I confirmed on the current tree: `assert refused` present; marker semantics with
`MissingHostDistribution` and correct strict/tolerant placement (conditional `exceptiongroup` and
`typing_extensions` excluded on 3.13); cleanup retry + `RuntimeWarning` with the surviving path;
generalised checkout-leak detection that catches the other-checkout case without false-positiving
on the venv or the borrowed site-packages; `PYTHONHOME`/`PYTHONSTARTUP`/`PYTHONPATH` cleared;
the diagnostic channel genuinely captures machine-stderr refusals; the synthesized budget policy
is byte-equivalent in values to the deployed file and reads no production file; the required
command is green (14 passed, 280.80s, exit 0) with no scratch roots left and no repository writes.

No file inside `C:/Temp/s6a/cw-wl` was modified, committed or deleted by this review; scratch
probes live in `C:/Temp/s6a/review-scripts` and this report in
`C:/Temp/s6a/cwp-inst-p302b/logs/independent-review-followup.md`.

Per the instruction not to delete anything under `%TEMP%`, no directory there was removed in this
pass; three small probe scratch roots created by my own probes remain and can be deleted by hand:
`%TEMP%\diag-probe-lrzru7hs`, `%TEMP%\rm-probe-eocxojxi`, `%TEMP%\sac-probe-vv0r4dme`
(the main experiment root `f3-root` lives under `C:/Temp/s6a/review-scripts`, outside `%TEMP%`,
and removed itself cleanly). No `cwp-install-acceptance-*` or `p302b-*` root was touched.
