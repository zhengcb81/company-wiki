# P3-00 · 全生态共享门禁规范 v2 与合规套件升级（前置根治卡）

> **阻塞关系**：本卡是全部 12 仓 `P3-R01` ~ `P3-R12` 的**唯一共同前置依赖**。未通过本卡独立审查并冻结规范版本 `2.0.0` 前，禁止对 12 仓分散打补丁。
> **规范基准**：逐项实现 [p3-remediation-spec.md](../p3-remediation-spec.md) 全文规格，禁止私自删减字段、向量或一票否决条款。

> [12 月 2 日优先级](../priority-and-dispatch-20261202.md) 记录首批四张已分发、第二批六张可发和一张可选的门禁卡，以及 ROOT 自持的 CWP-G13；这些工作先做公开入口红绿和独审。公共工具继续由 ROOT 持有，十二仓整卡仍用冻结版验收。

## 一、工区、基线与写入边界

- **所属仓库**：`company-wiki`（规范源目录 `tools/anti_trick_gate_spec/`）
- **建议独立工区与分支**：`C:/Temp/s6a/p3-00-gate-v2`，分支 `codex/s6-p3-00-anti-trick-gate-v2`，从 `origin/master`（`e9c3cb84d` 或最新验收主线）切出。
- **允许写入范围**：
  - `tools/anti_trick_gate_spec/**`（源码、规范清单 `spec_manifest.json`、正反例自测 `tests/`、`README.md`）
  - `docs/plans/ecosystem-quality-audit-2026-11-27/anti-trick-governance.md`（仅恢复被 `848108154` 降级的硬治理条款）
  - `docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-00-anti-trick-gate-v2/`（交接与独审证据）
- **禁止触碰（只读保护）**：
  - `src/company_wiki/**`、`config/source_catalog.yaml`、`.github/workflows/**`、`companies/`、一切业务代码与其余 11 个仓库（业务接入由 `P3-R01..P3-R12` 各自消费）。
  - 零新增第三方依赖：除 `pytest` 作为可选测试运行器外，全部模块必须仅使用 Python 标准库。

## 二、必须交付的 7 项核心实现（按规格书严格落实）

1. **`spec_manifest.json` 与 `generate-manifest` / `verify-manifest` CLI（`RC-02`）**：
   - 按规范 LF 换行计算目录下全部生产 `.py` 的 SHA-256，生成 `schema: "s6-spec-manifest/1"`、`spec_version: "2.0.0"`。
   - 任何单字节篡改、多出未登记 `.py` 文件、或版本不一致，`verify-manifest` 返回退出码 `1`。
2. **`static_scan.py` v2 五大盲区根治（`RC-02` / `RC-03`）**：
   - 支持 `--pyproject`，解析 `[tool.setuptools.package-dir]`（含 `"" = "scripts"` 即使存在 `scripts/__init__.py`）与 `packages.find`，修复命名空间失明；`Scan` 新增 `internal_import_edges` 与 `cycle_metrics`（`scc_count`、`cycle_node_count`、`cycle_edge_count`）；多文件包 `internal_import_edges == 0` 报 `AT-00:scanner-blind-zero-internal-edges`。
   - 升级 `AT-11`：CFG 级多行/变体静默 `except Exception/BaseException` 检测（含 `return ""/0`、赋值、非空 dict/tuple 返回、`asyncio.gather(..., return_exceptions=True)` 未判异常、日志/存储层 `except OSError: pass`）；`# intentional-fallback:` 纳入 `AT-10` 棘轮；机器入口 `stdout` `print()` 检测覆盖全文件非 `# protocol-stdout:` 调用。
   - 新增 `AT-13`（非 scoped `propagate=False` + 裸 `getLogger(__name__)`、`StreamHandler(sys.stdout)`、丢弃 `subprocess.run().stderr`、忽略 `--log-writer-bool` 返回值或传 `warn_on_stderr=False`/`warn_on_failure=False`）。
   - 新增 `AT-14`（解析 `[project.scripts]` + 全树 `__main__`，断言 100% 绑定 `--bootstrap-fn`）。
3. **`evidence.py` v2 零松弛与跨提交单调性（`RC-02`）**：
   - 输出 `s6-static-baseline/2`；`scan` 新增 `--no-slack`（断言计数与 `source_files` 均精确相等）与 `--zero-rule <RULE>`（可重复）。
   - 新增 `baseline-diff --old <A> --new <B>`：强制逐项计数非增、`cycle_node_count`/`cycle_edge_count` 非增、无改名豁免、无在盘旧文件消失。
4. **`pytest_probe.py` & `AT-12 v2` 全量资产盘点（`RC-04`）**：
   - `s6-pytest-evidence/3` 新增 `runtime_skips` 记录。
   - `s6-test-policy/2` + `coverage --repo-root <path>` 强制扫描全仓 `test_*.py`/`*_test.py`，校验未登记外迁测试目录（`AT-12:evacuated-test-dir`）、禁止非白名单标记无上限排除、`executed >= min_ci_executed_cases`、`runtime_skips <= max_runtime_skips` 与双平台联合聚合。
5. **`ci_contract.py` 与 `ci-contract` CLI（`RC-05`）**：
   - 机械核查 workflow 与本地等价门禁脚本/pre-push：全规则 `ruff`、`compileall`、无 `skip`/`silent` 的 `mypy`、独立 `scan --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14`、两套合规套件、双平台聚合与无旧 SHA 钉死。
6. **`compliance_redaction.py`（32 向量 + 4 正例）与 `compliance_rollover.py`（R01–R05）（`RC-06`）**：
   - 完整实现规格书第二节 32 个合成对抗向量 + 4 个防误伤正例，暴露 `assert_redaction_compliance(redact_fn)`。
   - 完整实现规格书第三节 5 个物理轮转与锁韧性场景，暴露 `assert_rollover_durability(...)`。
7. **`fixtures.py` v2 原生夹具 + 恢复 `anti-trick-governance.md`（`RC-01` / `RC-08`）**：
   - 实现 `assert_no_new_console_windows`（Win32 `EnumWindows` + 进程树 PID 过滤）、`run_multiprocess_rotation_race`、`run_dual_readonly_fault`、`LocalLoopbackStub`。
   - 在 `anti-trick-governance.md` 恢复强制 `review_receipt.json`、`file_sha256` 必含集、12 条一票否决红线（`IR-01..IR-12`，含 **`IR-11` 严禁把开发态门禁污染进业务运行时或新增无正当理由的业务拒绝门禁** 与 **`IR-12` 运行时门禁去除／放松成对 RED→GREEN 验收**）与 3-strike 升级机制；扩展 `evidence.py:review_errors` 与 `review` 子命令支持可选 `--gate-evidence <runtime_gate_evidence.json>`，按 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#73-runtime_gate_evidencejson-精确机检-schemas6-runtime-gate-evidence1) 机械校验 `s6-runtime-gate-evidence/1`（`source_sha` 匹配、`new_unjustified_runtime_gates == 0`、全部 `zero_residual_checks == 0`、每条 `REMOVE`/`RELAX` 具 RED/GREEN 证据且每条 `KEEP` 具 `(a)/(b)/(c)` 理由与反例测试）。

## 三、自测与验收硬标准（必跑命令）

实施者必须针对以下每一类作弊样本编写正反例自测（位于 `tools/anti_trick_gate_spec/tests/`），且全部在 **Windows + Linux（或本机实测 + CI 双矩阵）** 100% 通过：

```powershell
# 1. 门禁自身静态检查与字节码编译
python -m compileall -q tools/anti_trick_gate_spec
ruff check tools/anti_trick_gate_spec

# 2. 全量门禁正反例自测（含合成 RF package-dir 命名空间反例、多行静默异常、gather 吞错、
#    AT-13 四类、AT-14 漏入口、--no-slack、baseline-diff 拆环单调性、AT-12 外迁目录与 runtime_skip、
#    32 向量脱敏正反例、R01-R05 轮转测试、Win32 零弹窗夹具自测）
pytest -q tools/anti_trick_gate_spec/tests

# 3. 规范清单自验（退出码必须为 0）
python -m tools.anti_trick_gate_spec verify-manifest --spec-dir tools/anti_trick_gate_spec --expected-version 2.0.0

# 4. 跨 12 仓历史真样本只读回放回归（在临时只读校验中确认）：
#    - 对 RF f7bf8b62 扫描得到 internal_import_edges > 0 且准确检出 52+ 延迟导入与环；
#    - 对 Audit 现有 redaction 跑 32 向量稳定检出 V07/V08 折行泄露（证明检测有效）；
#    - 对 FF 现有 doRollover 跑 R01 稳定复现共享读锁丢事件（证明夹具有效）；
#    - 对 IQS owner_tests/ 与 StockQA tests/composition/ 跑 AT-12 v2 稳定报 evacuated-test-dir。
```

## 四、独立审查与交接

- 交接前由独立审查员在冻结 `HEAD` 上复跑上述全部命令与 4 项跨仓只读回放，逐条对照规格书 `IR-01` ~ `IR-12` 审查。
- 在 `docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-00-anti-trick-gate-v2/` 交付 `handoff.md`、`handoff.json` 与 `review_receipt.json`，并经 `python -m tools.anti_trick_gate_spec review --revision <HEAD> --root . <receipt>` 退出码 `0` 验证。
- 完成后停止在作者分支交总控并线，随后释放 `P3-R01` ~ `P3-R12` 并行实施。
