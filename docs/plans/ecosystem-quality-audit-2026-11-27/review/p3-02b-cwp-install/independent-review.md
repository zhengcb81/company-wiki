# P3-02B 独立审查 — company-wiki 洁净安装验收

> 审查人：独立审查 agent（非本卡实施者）。以下为审查报告全文（英文原文），
> 末尾附实施者逐条处置。审查针对 `ac08b0035` 执行并重跑通过；
> 其后实施者按处置再提交 `a1c9609f8`（见「实施者处置」）。

---

# P3-02B Independent Review — company-wiki clean-room installed-package acceptance

Reviewer: independent reviewer (not the author of the candidate).
Worktree under review: `C:/Temp/s6a/cw-wl`, branch `codex/s6-p3-cwp-install-verification`.
Card baseline: `0616e39a55eb954aa9a0ff7533154170e9e41564`.
Host: Windows 10.0.26300 x64 (win32), Git Bash, CPython 3.13.9 (`C:/Miniconda/python.exe`).

**The review target moved while I was reviewing it.** The candidate under review
(`27abd5b5c`) was followed by three commits that landed during my review window:

```
ac08b0035 test(s6): read the base command surface from the repository that owns it
90b7d0a8f test(s6): prove the packaged schema is whole, not a printed head
a7dacb3b2 test(s6): make the installed-package acceptance assertions unforgiving
27abd5b5c build(s6): declare the identity HTML parser as a base dependency
0616e39a5 Record independent Phase 3 boundary and CI follow-through
```

Everything below was re-verified against the **final** source (`ac08b0035`); the
acceptance module was executed twice — once against `27abd5b5c + a7dacb3b2` and once
against the final tree — and both runs are reported. No file inside
`C:/Temp/s6a/cw-wl` was modified or committed by me; all scratch scripts and probes
live in `C:/Temp/s6a/review-scripts` and `C:/Temp/s6a/cwp-inst-p302b/logs`.

---

## Verdict

**Accept with open items.** The packaging defect is real, correctly diagnosed and correctly
fixed: `beautifulsoup4` was declared only in the optional `catalog` extra while four of the
seven base console commands cannot start without it, and I reproduced that failure mode twice
by independent means. The new acceptance module is genuine work — it builds the real wheel
from a copy of the publish layout, installs it outside the checkout, and drives the installed
console scripts from an empty directory, with a dependency-refusal environment that is really
negative (I saw the refusal message `ImportError: optional dependency outside the declared
install: bs4` come out of an installed console script). The three required test commands all
pass on the final source (14 passed / 22 passed / 14 passed). The findings below are honesty
and hygiene gaps, not P0s: the second dependency test would **not** have caught a revert of the
packaging fix; the "clean room" is host-complete, so "all eleven commands run" is proven only
for an environment that already has every optional SDK; the disposable environment leaked 85 MB
in one of my runs because the cleanup is a silent `ignore_errors=True`; and the summary-batch
acceptance only works because the test supplies the deployment's budget-policy file that a
plain `pip install company-wiki` user does not have.

---

## What I re-verified

### A. The eleven entry points — **confirmed**

Command:

```
cd /c/Temp/s6a/cw-wl && python - <<'PY'   # read [project.scripts] + the repo's own base lists
... tomllib.loads(pyproject)["project"]["scripts"] ...
PY
```

Real output:

```
count of [project.scripts]: 11
  company-wiki-collect-announcement  -> company_wiki.source_catalog.announcement_cli:main          module_exists=True
  company-wiki-company-sources       -> company_wiki.source_catalog.company_source_index_cli:main  module_exists=True
  company-wiki-identify              -> company_wiki.source_catalog.identity_cli:main              module_exists=True
  company-wiki-narrative-batch       -> company_wiki.automation.narrative_batch_cli:main           module_exists=True
  company-wiki-narrative-read        -> company_wiki.automation.narrative_transport_cli:main       module_exists=True
  company-wiki-source-catalog        -> company_wiki.source_catalog.cli:main                       module_exists=True
  company-wiki-source-export         -> company_wiki.source_contract.cli:main                      module_exists=True
  company-wiki-source-export-v2      -> company_wiki.source_catalog.source_export_v2_cli:main      module_exists=True
  company-wiki-source-query          -> company_wiki.source_catalog.source_query_cli:main          module_exists=True
  company-wiki-source-read           -> company_wiki.source_catalog.source_reader_cli:main         module_exists=True
  company-wiki-transcript-import     -> company_wiki.source_catalog.transcript_import_cli:main     module_exists=True

BASE_CONSOLE (7): ['company-wiki-collect-announcement', 'company-wiki-company-sources',
 'company-wiki-source-export', 'company-wiki-source-export-v2', 'company-wiki-source-query',
 'company-wiki-source-read', 'company-wiki-transcript-import']
_BASE_CONSOLE_MODULES (7): ['company_wiki.source_contract.cli',
 'company_wiki.source_catalog.announcement_cli', 'company_wiki.source_catalog.source_reader_cli',
 'company_wiki.source_catalog.source_query_cli',
 'company_wiki.source_catalog.company_source_index_cli',
 'company_wiki.source_catalog.source_export_v2_cli',
 'company_wiki.source_catalog.transcript_import_cli']
mapped 1:1: ['company-wiki-collect-announcement', 'company-wiki-company-sources',
 'company-wiki-source-export', 'company-wiki-source-export-v2', 'company-wiki-source-query',
 'company-wiki-source-read', 'company-wiki-transcript-import']
mapped == BASE_CONSOLE: True
script count: 11
```

The candidate's "seven base commands" matches the repository's own `BASE_CONSOLE`
(`tests/contract/test_installed_public_entrypoints.py:44`) and `_BASE_CONSOLE_MODULES`
(`tests/contract/test_module_owner_isolation.py:258`) exactly, 1:1 through `[project.scripts]`.
Since `ac08b0035` the new fixture no longer repeats the list:
`tests/contract/installed_package_acceptance_fixtures.py:48` → `BASE_CONSOLE_SCRIPTS = tuple(sorted(BASE_CONSOLE))`.

### B. Outside-the-repository install — **confirmed, with one leak finding**

Read of the code (`tests/contract/test_installed_package_acceptance.py:67-107`):
`make_clean_room()` → `tempfile.mkdtemp(prefix="cwp-install-acceptance-")` (system temp, outside
the checkout); `copy_publish_layout()` copies only `pyproject.toml`, `README.md` and `src/` into
that temp root; the wheel is built with `pip wheel --no-index --no-deps --no-build-isolation`
from that copy; a venv is created in the same temp root and the wheel is installed with
`--no-index --no-deps`; the console scripts are launched from a freshly created `cwd`
directory with `clean_environment()`.

Leak paths I checked, with the real output of my own probes:

* `PYTHONPATH` — `clean_environment()` (`installed_package_acceptance_fixtures.py:107-127`)
  rebuilds the environment from `SYSTEMROOT/WINDIR/COMSPEC/PATH/TEMP/TMP` and drops
  `PYTHONPATH`. No `PYTHONPATH` is passed anywhere else.
* `cwd` on `sys.path` — for a console script, `sys.path[0]` is the script's own `Scripts`
  directory, not the cwd. The only `python -c` probe is the provenance probe, whose `sys.path[0]`
  is the clean room's own empty directory.
* `.pth` / editable install — the host carries an editable install of this project pointing at a
  **different** checkout: `C:/Miniconda/Lib/site-packages/__editable__.company_wiki-0.1.0.pth`
  contains `C:\Users\郑曾波\Projects\company-wiki\src`. I reproduced the acceptance module's
  `.pth` borrowing in a throwaway venv and the editable `.pth` is **not** processed:

```
sys.path= [ "", "C:\\Miniconda\\python313.zip", "C:\\Miniconda\\DLLs", "C:\\Miniconda\\Lib",
 "C:\\Miniconda", "...\\venv", "...\\venv\\Lib\\site-packages", "C:\\Miniconda\\Lib\\site-packages" ]
company_wiki import -> ModuleNotFoundError No module named 'company_wiki'
company-wiki version -> 0.1.0
probe root removed: True
```

  The venv's own site-packages precedes the borrowed host path, so the installed wheel always
  wins; the module asserts this at
  `test_installed_package_acceptance.py:233-234` (`installed_module.is_relative_to(venv)`).
* "Empty" working directory — my independent run of the same build/install/start sequence
  printed `cwd contents after the runs: []` (nothing is written into it).
* Removal of the temporary environment — `shutil.rmtree(root, ignore_errors=True)`
  (`test_installed_package_acceptance.py:107`). It is best-effort and silent: after my final
  run, 85 MB survived at `C:\Users\郑曾波\AppData\Local\Temp\cwp-install-acceptance-cp2gvfx3`,
  and the manual removal failed with
  `OSError [WinError 145] 目录不是空的。: '...\cwp-install-acceptance-cp2gvfx3\cwd'`.
  The candidate's own 2026-11-29 run also left
  `C:\Users\郑曾波\AppData\Local\Temp\cwp-install-acceptance-jj24mklo` behind.

### C. Dependency source — **confirmed**

* The refused set is computed from the wheel's own METADATA, not hardcoded:
  `base_requirements()` (`installed_package_acceptance_fixtures.py:139-150`) reads
  `Requires-Dist` out of the wheel's `dist-info/METADATA`; `_optional_requirements()`
  (`test_installed_package_acceptance.py:425-433`) reads the same METADATA for the extras.
  Grepping both new files for hardcoded SDK names returns nothing:
  `grep -n "bs4\|beautifulsoup\|lxml\|pymupdf\|fitz" tests/contract/installed_package_acceptance_fixtures.py tests/contract/test_installed_package_acceptance.py` → `EXIT=1` (no hits).
* Extra-conditioned requirements are excluded from the base closure: `base_requirements()`
  skips every requirement whose marker contains `extra`, and `requirement_closure()` skips the
  same way for transitive requirements. Verified in my reverted-metadata run below: the base
  list of the reverted wheel was `['httpx', 'jieba', 'nltk', 'openai', 'python-dotenv',
  'pyyaml', 'requests']` — no `beautifulsoup4`.
* Names are compared PEP 503 style: `_normalized()` (`installed_package_acceptance_fixtures.py:53-55`)
  = `re.sub(r"[-_.]+", "-", name).lower()`, applied in `requirement_closure()` and
  `import_names_of()`; module names are compared lower-cased in `blocked_import_names()`.
* A distribution declared only in an extra cannot silently satisfy a base requirement —
  demonstrated in D/F below: with `beautifulsoup4` demoted to the `catalog` extra, `bs4` falls
  into the refused set and the base commands die with the refusal message.

### D. Real execution — **all three commands pass, real exit codes**

Command 1 (required), final source:

```
cd /c/Temp/s6a/cw-wl && python -m pytest tests/contract/test_installed_package_acceptance.py \
    tests/contract/test_packaging_contract.py -p no:cacheprovider --no-header -q
```

```
collected 14 items
tests\contract\test_installed_package_acceptance.py ........             [ 57%]
tests\contract\test_packaging_contract.py ......                         [100%]
======================= 14 passed in 362.50s (0:06:02) ========================
CW-BASETEMP-CLEANUP {"event": "cleanup", "dir": "C:\\Temp\\s6a\\cw-wl\\.cwpt-66c1f7f90eba", "existed": true, "removed": true}
EXIT=0
```

(The same command against the earlier tree `27abd5b5c + a7dacb3b2` gave
`14 passed in 370.87s (0:06:10)`, `EXIT=0`.)

Command 2 (required):

```
cd /c/Temp/s6a/cw-wl && python -m pytest tests/contract/test_installed_public_entrypoints.py \
    tests/contract/test_module_owner_isolation.py -p no:cacheprovider --no-header -q
```

```
collected 22 items
tests\contract\test_installed_public_entrypoints.py ......               [ 27%]
tests\contract\test_module_owner_isolation.py ................           [100%]
======================= 22 passed in 228.12s (0:03:48) ========================
CW-BASETEMP-CLEANUP {"event": "cleanup", "dir": "C:\\Temp\\s6a\\cw-wl\\.cwpt-10b7d4f69601", "existed": true, "removed": true}
EXIT=0
```

I also confirmed the packaging fix does not break the repo's own dependency parity check:
`python tools/check_dependencies.py` → `Runtime dependency declarations match`, `EXIT=0`
(`requirements.txt:22` already carried `beautifulsoup4>=4.12.0`).

### E. Fixture cleanup and write scope — **confirmed**

```
$ cd /c/Temp/s6a/cw-wl && git status --short          # before the runs
?? docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-02b-cwp-install/
$ cd /c/Temp/s6a/cw-wl && git status --short          # after all three runs
?? docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-02b-cwp-install/
$ ls -d src/*.egg-info .venv venv build dist           # stray build artefacts inside the repo
(none)
$ ls -d .cwpt-*                                        # pytest basetemp fallback inside the repo
(no .cwpt basetemp)
```

* Nothing was written inside the checkout by the acceptance module: the wheel, the venv, the
  publish-layout copy, the blocker `.pth`, the source catalog, the automation DB and the
  budget-policy copy all live under `%TEMP%\cwp-install-acceptance-*`. The production
  `config/` and `config/source_catalog.yaml` are only *read* (`_budget_policy()`,
  `test_installed_package_acceptance.py:410-422`).
* The `.cwpt-<hex>` directory that pytest's basetemp fallback creates inside the repo is the
  repository's own pre-existing convention (`conftest.py:84` `FALLBACK_DIR_PREFIX = ".cwpt-"`,
  git-ignored by `.gitignore:21`), not the acceptance module's doing; the repo's own cleanup
  removed it (`CW-BASETEMP-CLEANUP ... "removed": true`).
* No production config, no production catalog and no venv were created inside the repository.

### F. Honesty of the claims — **two gaps found; I tested the revert, I did not only reason about it**

I copied `pyproject.toml` to a temp directory **outside** the checkout, removed
`"beautifulsoup4>=4.12.0"` from `[project].dependencies` there, built a real wheel from that
copy with the candidate module's own fixture functions, installed it in a venv outside the
checkout and ran the candidate's own logic:

```
patched base dependencies -> ['    "beautifulsoup4>=4.12.0",', '    "beautifulsoup4>=4.12.0",']
pip wheel exit: 0
venv exit: 0
pip install exit: 0
METADATA Requires-Dist: ... beautifulsoup4>=4.12.0; extra == "catalog" ...
base_requirements: ['httpx', 'jieba', 'nltk', 'openai', 'python-dotenv', 'pyyaml', 'requests']
bs4 in refused: True | soupsieve refused: True
--- base console commands under the negative environment ---
  company-wiki-source-export           exit=0 usage=True
  company-wiki-collect-announcement    exit=0 usage=True
  company-wiki-source-read             exit=1 usage=False
  company-wiki-source-query            exit=1 usage=False
  company-wiki-company-sources         exit=1 usage=False
  company-wiki-source-export-v2        exit=1 usage=False
  company-wiki-transcript-import       exit=0 usage=True
BASE TEST WOULD FAIL: True ['company-wiki-source-read', 'company-wiki-source-query',
                            'company-wiki-company-sources', 'company-wiki-source-export-v2']
declared universe: ['PyMuPDF', 'beautifulsoup4', 'coverage', 'cryptography', 'docling', ...]
--- all console commands under the declared-universe negative environment ---
  (all eleven: exit=0 usage=True refused=[])
DECLARED-UNIVERSE TEST WOULD FAIL: False []
```

and the refusal itself, from an installed console script:

```
A) as declared: 'bs4' allowed = True
B) reverted metadata: 'bs4' allowed = False | 'bs4' refused = True
--- negative environment A-fixed ---
   company-wiki-source-read       exit=0 usage=True refusal=-
   company-wiki-source-query      exit=0 usage=True refusal=-
--- negative environment B-reverted ---
   company-wiki-source-read       exit=1 usage=False refusal=-
   company-wiki-source-query      exit=1 usage=False refusal=ImportError: optional dependency outside the declared install: bs4
```

**Answer to the question asked:** `test_base_console_commands_start_without_the_optional_sdks`
**would really fail** if `beautifulsoup4` were removed from `[project].dependencies` again (4 of
the 7 base commands exit 1 with no usage; the refusal message names `bs4`). The static contract
`tests/contract/test_packaging_contract.py::test_base_dependencies_include_the_identity_html_parser`
would fail as well. `test_no_public_command_imports_an_undeclared_dependency` **would NOT fail** —
its "declared universe" includes the optional extras, so `beautifulsoup4` stays allowed through
the `catalog` extra and all eleven commands still start. I verified this empirically, not by
reading alone.

Independent confirmation of the candidate's root-cause narrative (my own probe, refusing only
`bs4`/`soupsieve`):

```
BASE_NOT_STARTING_WITHOUT_BS4 = ['company-wiki-company-sources', 'company-wiki-source-export-v2',
                                  'company-wiki-source-query', 'company-wiki-source-read']
```

exactly the four commands the candidate names. The import chain is real and module-level:
`source_read_command` → `source_reader` → `filing_scope_qualification` → `security_identity` →
`security_listing_evidence:19` (`from bs4 import BeautifulSoup`).

Other honesty checks I performed on the two new files:

* No assertion that cannot fail: the console-script tests assert both `returncode == 0` and
  `"usage" in output`; the refusal test parses the blocker's own message out of stderr; the
  read test asserts byte equality against the original file; the batch test asserts the
  loopback provider was called exactly once.
* No silent skips in the new module (no `importorskip`; the PDF fixture that uses
  `pytest.importorskip("fitz")` is not exercised because `one_source=True` selects only the
  text transcript).
* The negative environment is really negative (see the refusal message above).
* The "clean room" does not resolve the checkout (see B).
* The packaging fix is guarded by two tests, not three (see finding 1).

### G. What the candidate does not cover — **confirmed, with measured evidence**

The built wheel has 603 entries and **no `config/` directory**:

```
entries: 603 | config/ entries: []
```

Inside that install:

```
--- installed budget policy path ---
C:\Temp\s6a\review-scripts\g-root\venv\Lib\config\resource_budget.yaml
exists: False | exit: 0
--- installed budget policy load (no COMPANY_WIKI_BUDGET_CONFIG) ---
exit: 1 | stderr tail: ...
FileNotFoundError: [Errno 2] No such file or directory:
  'C:\\Temp\\s6a\\review-scripts\\g-root\\venv\\Lib\\config\\resource_budget.yaml'
--- with COMPANY_WIKI_BUDGET_CONFIG -> exit: 0 | stdout:
  <function document_work_budget_factory.<locals>.factory at 0x...>
--- installed models.yaml path ---
C:\Temp\s6a\review-scripts\g-root\venv\Lib\config\models.yaml
exists: False | exit: 0
--- installed runtime_config WIKI_ROOT ---
WIKI_ROOT= C:\Temp\s6a\review-scripts\g-root\venv\Lib | exit: 0
--- installed runtime_config model profile load (no models.yaml) ---
exit: 1 | stderr tail: ...
ValueError: config/models.yaml not found; model configuration is required
```

So **yes**: the candidate's batch acceptance only works because
`test_installed_package_acceptance.py:410-422` (`_budget_policy`) copies the deployment's
`config/resource_budget.yaml` into the clean room and points `COMPANY_WIKI_BUDGET_CONFIG` at
it; with the same installed package and no such variable, the identical call raises
`FileNotFoundError`. A plain `pip install company-wiki` user has no `config/` in the install,
so `company_wiki.resource_budget.budget_policy_path()` (`src/company_wiki/resource_budget.py:51-57`)
and `company_wiki.model_config.repository_models_path()` (`src/company_wiki/model_config.py:32-34`)
resolve to `<venv>/Lib/config/...`, which does not exist. The candidate discloses this
correctly in its own `open-items.md` (OI-1) and does **not** pretend it is package data — the
repository's own contract `tests/contract/test_module_owner_isolation.py:245`
(`test_budget_policy_file_is_not_inside_the_installed_package`) says the ceiling is deployment
configuration, not package data. The attribution therefore stays with the source owner; what
this card owes is only that the acceptance evidence is not read as "the installed wheel runs".

---

## Findings

1. **P1 — `test_no_public_command_imports_an_undeclared_dependency` does not guard the packaging fix.**
   `tests/contract/test_installed_package_acceptance.py:196-199` builds the "declared universe"
   from base requirements **plus every optional extra**, so a distribution that is only in the
   `catalog` extra is treated as declared for every command. My revert experiment (D/F above)
   shows the test still passes with `beautifulsoup4` removed from `[project].dependencies`:
   `DECLARED-UNIVERSE TEST WOULD FAIL: False`. Why it matters: the test name and its commit
   message read like a guard for "no command needs an undeclared dependency", and a future
   reader will believe the packaging fix is covered twice; it is covered once
   (`test_base_console_commands_start_without_the_optional_sdks`, plus the static contract).
   Fix direction: compute the universe from the base requirements for the base commands, or
   assert that the base closure of every base command is a subset of the base requirements.

2. **P1 — the clean room is host-complete, so "all eleven console scripts run" is not proven for a
   plain install.** `tests/contract/test_installed_package_acceptance.py:95-101` writes a
   `acceptance_dependencies.pth` into the venv that appends the host's whole site-packages, and
   `test_every_declared_console_script_starts_in_the_clean_room` (line 159) runs in that
   environment. My probe shows four of the eleven cannot start without the optional extras
   (`company-wiki-narrative-read` exits 1 without `lxml`; `identify`, `narrative-batch` and
   `source-catalog` likewise need `catalog`). The test's docstring — "All published console
   scripts print their usage from an empty directory" — does not disclose that the environment
   already contains every optional SDK, so gate B-03 ("a wheel installed in an empty directory
   must run all 11 console scripts") is proven for a *deployment* environment only. The
   candidate discloses the underlying defect in its `open-items.md` (OI-2/OI-3), but the test
   itself does not encode the limitation.

3. **P2 — the base-closure test can pass vacuously on a minimal host.**
   `tests/contract/test_installed_package_acceptance.py:167-185` computes `refused` but, unlike
   its sibling at line 201 (`assert refused, "the host environment offers no distribution to
   compare"`), never asserts that the refusal set is non-empty. On a host whose site-packages
   contains nothing beyond the base distributions, the "negative environment" refuses nothing,
   the test passes, and nothing is proven. One `assert refused` closes this.

4. **P2 — the transitive closure is host-derived, not wheel-derived.**
   `tests/contract/installed_package_acceptance_fixtures.py:153-185` walks
   `importlib.metadata.requires(name)` (line 167) against the **host's** installed metadata.
   A base requirement that the host does not have is silently dropped
   (`PackageNotFoundError` → `continue`), after which its import name falls into the *refused*
   set, so the test can fail for a reason that has nothing to do with packaging. The same
   function treats any marker containing the substring `extra` as an extra marker
   (line 145 / line 173), which is a substring test rather than a marker parse.

5. **P2 — the disposable environment leaked and the cleanup failure is invisible.**
   `tests/contract/test_installed_package_acceptance.py:107` uses
   `shutil.rmtree(root, ignore_errors=True)`. After my final-source run, 85 MB survived at
   `C:\Users\郑曾波\AppData\Local\Temp\cwp-install-acceptance-cp2gvfx3`; the manual removal
   failed with `OSError [WinError 145] 目录不是空的。: '...\cwd'`, i.e. a Windows removal race
   against the directory that the console scripts ran in. The candidate's own 2026-11-29 run
   left `...\cwp-install-acceptance-jj24mklo` behind. Because the error is swallowed, the
   suite can neither notice nor report it. This card owns the fix (retry, or assert the root is
   gone after teardown).

6. **P2 — the batch acceptance proves a configured deployment, not an installed package.**
   `tests/contract/test_installed_package_acceptance.py:410-422` (`_budget_policy`) copies the
   repository's `config/resource_budget.yaml` into the clean room and exports
   `COMPANY_WIKI_BUDGET_CONFIG`; `:356-360` passes it to the command. With the variable unset,
   the same installed call raises
   `FileNotFoundError: ... '<venv>\\Lib\\config\\resource_budget.yaml'` (measured). The card's
   evidence must therefore be read as "the installed command works when the deployment supplies
   its ceiling", not "the installed command works".

7. **P2 — the checkout-leak check only screens the reviewed worktree.**
   `tests/contract/test_installed_package_acceptance.py:236-241` rejects `sys.path` entries
   under `repository_root()` (= `C:/Temp/s6a/cw-wl`). The host carries an editable install of
   this project pointing at a *different* checkout
   (`C:\Users\郑曾波\Projects\company-wiki\src`), which the check would not catch. In practice
   it does not leak (probe B), but the check would miss such a leak if the mechanism changed
   (for example if `site` ever processed the borrowed host `.pth` files).

8. **P3 — metadata lookups inside the acceptance environment are ambiguous.**
   The borrowed host site-packages also exposes the host's `company_wiki-0.1.0.dist-info`
   (editable install) next to the wheel's own `dist-info`, so inside the venv
   `importlib.metadata.version("company-wiki")` reports the host's distribution
   (`company-wiki version -> 0.1.0` in my probe) rather than the wheel's.

9. **P3 — the wheel under test is built with the host's build tools.**
   `tests/contract/test_installed_package_acceptance.py:77-81` uses
   `pip wheel --no-build-isolation`, i.e. the host's setuptools/wheel rather than the pinned
   `requires = ["setuptools>=68.0", "wheel"]` of `[build-system]`. The artifact is therefore
   not byte-identical to a CI-built wheel; the metadata it produces (which is what the
   dependency proof reads) is still the real one.

10. **P3 — `clean_environment()` clears `PYTHONPATH` but not `PYTHONHOME`.**
    `tests/contract/installed_package_acceptance_fixtures.py:107-127`. User site-packages are
    already disabled by the venv itself (verified: the venv's `sys.path` contains no user-site
    entry), so the residual exposure is limited to a developer's `PYTHONHOME`.

11. **P3 — the review target moved during the review.** Three commits landed after the stated
    candidate (`a7dacb3b2`, `90b7d0a8f`, `ac08b0035`), and the working tree was dirty in
    between (the `BASE_CONSOLE` refactor was uncommitted at 18:56 and committed at ~19:08).
    The card's `source_sha`/`review_sha` bookkeeping must name `ac08b0035`, and the review was
    re-executed against that tree (`14 passed in 362.50s`).

---

## Open items handed back

* **Budget-ceiling default / actionable error (source owner).** `src/company_wiki/resource_budget.py:51-57`
  resolves to `<venv>/Lib/config/resource_budget.yaml` in an install, which does not exist
  (measured `FileNotFoundError`). The repository's own contract
  `tests/contract/test_module_owner_isolation.py:245` says the ceiling is deployment
  configuration and must not become package data — so the fix is a usable default or a
  diagnostic that names `COMPANY_WIKI_BUDGET_CONFIG`, not a wheel-content change. This is the
  candidate's `open-items.md` OI-1 and I confirm it independently.
* **`config/models.yaml` in an install (source owner).** `src/company_wiki/model_config.py:32-34`
  → `<venv>/Lib/config/models.yaml` (missing); `_load_model_profiles` then raises
  `ValueError: config/models.yaml not found; model configuration is required` (measured). The
  same applies to `runtime_config.WIKI_ROOT`, which becomes `<venv>/Lib` in an install.
* **Eager optional-SDK import in `document_normalization` (source owner).** With `lxml` absent
  my probe shows `company-wiki-narrative-read` exits 1 (the candidate's OI-2). The candidate's
  `open-items.md` records the exact chain; my measurement agrees on the symptom.
* **Deployment install shape (docs/release owner).** A base install does not satisfy
  `identify`, `narrative-read`, `narrative-batch` or `source-catalog`; the candidate's OI-3
  proposes documenting `company-wiki[catalog]`. Confirmed by my probe.
* **`py.typed` (owner decision).** Not shipped; candidate's OI-4. No evidence either way from
  this card.

## Commands I ran (all outside the checkout except the two required pytest commands)

```
cd /c/Temp/s6a/cw-wl && python -m pytest tests/contract/test_installed_package_acceptance.py \
    tests/contract/test_packaging_contract.py -p no:cacheprovider --no-header -q      # 14 passed, exit 0
cd /c/Temp/s6a/cw-wl && python -m pytest tests/contract/test_installed_public_entrypoints.py \
    tests/contract/test_module_owner_isolation.py -p no:cacheprovider --no-header -q  # 22 passed, exit 0
cd /c/Temp/s6a/cw-wl && python tools/check_dependencies.py                            # "Runtime dependency declarations match", exit 0
C:/Temp/s6a/review-scripts/bs4_probe2.py        # which commands need bs4
C:/Temp/s6a/review-scripts/f_revert_experiment.py   # reverted-metadata wheel, candidate's own logic
C:/Temp/s6a/review-scripts/f2_refusal_message.py    # refusal message from an installed command
C:/Temp/s6a/review-scripts/g_installed_config_probe.py  # installed config resolution
```

No file in `C:/Temp/s6a/cw-wl` was created, modified or committed by this review.
