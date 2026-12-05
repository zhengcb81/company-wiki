# P3-00 · anti_trick_gate_spec v2.0.0 交接与独审回执

- **卡号**：`P3-00`（全生态 12 仓 `P3-R01..P3-R12` 唯一前置规范源）
- **仓库 / 分支**：`company-wiki` / `codex/s6-p3-00-v2-20261205`
- **基线提交**：`231ec6035160565d78c93477f51aa9eb0e2e3628`
- **冻结源码提交**：`cd634a6be2f686b65a8def8033a610f3e99dcd57`
- **规范版本**：`2.0.0`（`spec_manifest.json` SHA-256：`84568690e8b5d966dd87a63127b642cabe58a31f9bcb45a2680b698a9cd032e4`）
- **独立对抗审查结论**：`ACCEPTED`（首轮抓出 2 P0 + 6 P1 + 6 P2，二轮 `cd634a6be` 全量复验 0 阻断项）

## 交付清单（7/7 核心规格）

1. **`spec_manifest.json` + `generate-manifest` / `verify-manifest`**：`s6-spec-manifest/1`，LF 归一化 SHA-256 覆盖 11 个生产 `.py` 文件，单字节篡改/多出文件/版本漂移立即退出 `1`。
2. **`static_scan.py` v2**：支持 `--pyproject`（`package-dir` / `packages.find`）、`internal_import_edges`、`cycle_metrics`、`AT-00`、`AT-11` CFG 静默异常 & `asyncio.gather` & 机器入口全文件 `stdout` `print()`、`AT-10` `# intentional-fallback:` 棘轮、`AT-13`（含 `basicConfig(stream=sys.stdout)`、`propagate=False`、未接根 logger、`subprocess.run` 丢 `stderr`、`warn_on_stderr=False`）、`AT-14`（跨模块重导出/委派解析 + `--zero-rule AT-14` 强制触发）。
3. **`evidence.py` v2**：`s6-static-baseline/2`（兼容 v1）、`--no-slack`（含 `cycle_metrics` 一致性）、`--zero-rule`、`baseline-diff`（节点/边/SCC 单调性与自洽校验）、`s6-test-policy/2` + `coverage --repo-root`（按平台检查 `evacuated-test-dir`、拦截正向 marker 过滤、覆盖 `unittest.TestCase`）。
4. **`pytest_probe.py`**：`s6-pytest-evidence/3` 新增 `runtime_skips`。
5. **`ci_contract.py` + `ci-contract` CLI**：AST 列表与 YAML 完整块解析，机检 `ruff`、`compileall`、`mypy`、`scan --strict --no-slack --zero-rule AT-11/13/14`、合规套件、双平台覆盖与无过时 SHA。
6. **`compliance_redaction.py` + `compliance_rollover.py`**：完整 32 对抗向量 `V01..V32` + 4 正例 `B01..B04`，物理轮转 `R01..R05`（含 Win32 共享读锁、`os.replace`/`os.rename` 暂态锁注入与永久目录告警分离、`os.fsync`、真双进程并发、真双只读目录故障）。
7. **`fixtures.py` v2 + `anti-trick-governance.md`**：Win32 `assert_no_new_console_windows`、`run_multiprocess_rotation_race`、`run_dual_readonly_fault`、`LocalLoopbackStub`，恢复治理硬不变量与 `IR-01..IR-12`。

## 验证证据

- Windows `pytest tools/anti_trick_gate_spec/tests`：**74 passed, 0 failed, 0 skipped**（`unittest` 74 OK）
- WSL2 Ubuntu Linux `pytest -m "not windows_native" tools/anti_trick_gate_spec/tests`：**72 passed, 2 deselected, 0 skipped, 0 failed**（`unittest` 74 OK / 2 skipped）
- 自举扫描 `scan --root . --source tools/anti_trick_gate_spec --ruleset 2 --zero-rule AT-02 --zero-rule AT-11 --zero-rule AT-13`：**0 违规**（19 文件，10 内部边）
- CWP 既有调用方回归（`test_anti_trick_gates.py`、`test_ci_scratch_lifecycle.py`、`test_ci_execution_evidence.py`、`test_reference_suite_discovery.py`）：**9 passed, 0 failed**
- 跨仓历史真样本只读回放：`RF` 576 内部边、`Audit` 命中 V07/V08、`FF` 复现 R01 WinError 32、`IQS` 命中 `evacuated-test-dir:owner_tests`、`StockQA` 命中 `evacuated-test-dir:tests/composition` 与 4 处 `AT-13`
- 验签：`python -m tools.anti_trick_gate_spec review --revision cd634a6be2f686b65a8def8033a610f3e99dcd57 --root . docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-00-anti-trick-gate-v2/review_receipt.json` 返回 `0`
