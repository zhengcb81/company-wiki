# P3-R04 · revenue-forecast 第一梯队返工卡（根治 `AT-01`/`AT-06` 100% 扫描失明）

> **优先级**：**P0（第一梯队）**。尽管 `P3-04` 曾标完成，但审计证实因 `scripts/__init__.py` 与 `package-dir = {"" = "scripts"}` 命名空间错配，`AT-01` 与 `AT-06` 在 P1/P2/P3-04（`f7bf8b62`）全程处于 **100% 失明（0 内部边）**，漏报 52 处真实延迟导入与运行期环。
> **前置依赖**：必须先完成 [`P3-00`](p3-00-anti-trick-gate-v2.md)（`static_scan.py` v2 `package-dir` 解析与 `internal_edges > 0` 自检）。
> **规范基准**：遵从 [p3-remediation-spec.md](../p3-remediation-spec.md)。

> 12 月 2 日第二批的 [RF-G04 · RF 计算溯源原文](g8-rf-lineage-text.md) 单独占用 `C:/Temp/s6a/rf-r04`。整卡继续引用该切片的红绿和最终源码，统一规范与其余事项仍由原 owner 负责。

## 一、工区、基线与写入边界

- **所属仓库**：`revenue-forecast`（`C:/Users/郑曾波/Projects/revenue-forecast`，基线 `origin/main@732e871d2` / `rf-p304-pkg@f7bf8b62` 最新主线）
- **建议独立工区与分支**：`C:/Temp/s6a/rf-r04`，分支 `codex/s6-p3-r04-rf-remediation`
- **允许写入范围**：
  - 本仓 `anti_trick_gate_spec/` 同步副本、`ratchet_baseline.json`、`test_policy.json`、`tests/contract/*`
  - 由修复后的 `static_scan.py` v2 真实暴露出的环与 52 处延迟导入所在模块（按 [module-blueprints.md](../module-blueprints.md) 抽取纯值/契约叶子模块与依赖倒置，严禁伪解耦）
  - `rf_local_diagnostics.py`、`filing_fetch_client.py`、`rf_cli_feedback.py`、`rf_feedback_outbox.py`、`observe_startup` 所在模块、`tools/` 20+ CLI 入口与 `e2e/` 8 处 `AT-11` 修复
  - `pyproject.toml`、`.github/workflows/*.yml`、`.githooks/pre-push`、B-04 测试
  - `docs/plans/s6-p3-04-rf/review/p3-r04/`
- **禁止触碰（保护路径）**：
  - 严禁破坏已验证收入预测算法、历史预测快照 schema、对外 CLI 参数或发起真实模型/下载请求。

## 二、逐项治本施工要求

1. **解除 `AT-01`/`AT-06` 失明并架构清零真实环与 52 处延迟导入（`RC-02` / `RC-03` — P0）**：
   - 同步 `P1-00 v2` 与 `spec_manifest.json`；
   - 第一步立即对当前主线运行 `scan --pyproject pyproject.toml --source scripts --source tools --source e2e`，记录**解除失明后暴露的原始 `internal_import_edges`、全部 SCC 环清单与全部延迟导入清单**写入 `handoff.md` 首报段；
   - 按架构真正解耦清零所有运行期环（`cycle_node_count == 0`、`cycle_edge_count == 0`）与全部非 `# optional-sdk:` 函数体延迟导入；同时清理 `tools/`（67 文件）与 `e2e/`（10 文件）中已证实的 **8 处真实 `AT-11`**；补全 `--machine-entry`（由 3/20 扩至全部机器协议入口）。
2. **修复脱敏 4/19 泄露（`RC-06`）**：
   - 修复 `rf_local_diagnostics.py:72-83` 漏脱敏的 4 类向量（repr 转义 `\r\n\t` 折行、`postgresql://`/`ftp://` 非 HTTP userinfo、7 字符短 `sk-`），100% 通过 32 向量脱敏套件与 `R01–R05` 轮转套件。
3. **补齐 `tools/` 20+ CLI 日志与修复双失败告警被压制（`RC-07`）**：
   - 将 `tools/` 下 20+ 生产 CLI（含 `sync_installations.py`、`monthly_broker_runner.py`、`drift_patrol.py`、`mutation_patrol.py` 等）全部纳入统一预导入 `cli_bootstrap`（过 `AT-14`）；
   - 修复 `filing_fetch_client.py:302`、`rf_cli_feedback.py:151`、`rf_feedback_outbox.py:236`：不得丢弃 `record_local_error` 的 `bool` 返回值（日志器自身负双失败告警），并补齐 `code_version`/`input_ref`；
   - 修复 `observe_startup:218` 硬编码 `machine_stderr=True` 导致普通文本错误入口静默丢双失败告警的缺陷（仅真正输出机器 JSON 至 stderr 的入口显式声明且在输出合法 JSON 后才抑制人类告警）。
4. **收紧 `AT-12`、补齐 `mypy` 与完整 `pre-push`（`RC-04` / `RC-05`）**：
   - 审查 `not composition` 排除的 **31 项测试**：可离线执行的回归默认 CI，确需隔离的按 `s6-test-policy/2` 显式登记上限；
   - 将 `mypy` 从 4/184 文件扩展至全包分层覆盖（无 `skip`/`silent`）；
   - 补齐 `.githooks/pre-push` 缺失的 `mypy`、`compileall` 与 `test_anti_trick_gates.py`，并与 CI workflow 保持完全等价（过 `ci-contract`）。
5. **补齐 B-04 `ThreadingHTTPServer` 与 Win32 无弹窗实测（`RC-08`）**：
   - B-04 接入 `fixtures.LocalLoopbackStub`（`127.0.0.1:0`）、真双 OS 进程并发轮转（R04）与 Windows `assert_no_new_console_windows`（新增可见窗口 `== 0`）。
6. **运行时业务门禁去除与放松（18 条 → `7 REMOVE` / `7 RELAX` / `4 KEEP`，逐行详表见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#m05-revenue-forecastrf-p304-pkgf7bf8b62c--18-条7-remove--7-relax--4-keep)）**：
   - **彻底去除 7 条 `REMOVE`**：`RF-G01`（`report_catalog_research_publication.py:363-453` 强制外部 `publication-review.json` 人工签收与 64 步上限）、`RF-G02`（L292-295 `new_source_downloads==0 and paid_external_model_calls==0` 禁令）、`RF-G03`（`report_catalog_research_capture.py` 8/32 MiB/512 事件/100k 节点/depth 64 与 `recheck()` 二次重读）、`RF-G04`（`report_catalog_lineage.py` 512/4096/8192 字符上限）、`RF-G05`（`report_catalog_source_alias.py:119` `depth<=24` 改迭代遍历）、`RF-G06`（`report_catalog_rf_job_import.py` 8 MiB + CWP `SourceExport v2` 闭集合与 `spans==[]`）、`RF-G07`（L456-525 硬编码 `q3-2026` 恢复文件名）。
   - **大幅放松 7 条 `RELAX`**：`RF-G08`（`forecast_application.py:18-51` `mode="draft"` 真正跳过正式硬门记录 `draft_limitations`）、`RF-G09`（`document.py:195-199,264-267` 允许 1 年 IPO 与非连续历史年）、`RF-G10`（`document.py:966-1007` `covers_until < forecast_year` 降级为 `coverage_gaps` 告警不再拒多年预测）、`RF-G11`（`source_clock.py`/`evidence.py` 修复 UTC vs `UTC+8` 同日时钟冲突、允许无日期来源与外部基准无 capture）、`RF-G12`（`targets.py:127-250` 沟通类别缺项记 `not_checked` 且 `not_available` 免强制 `search_event` 哈希）、`RF-G13`（`coverage.py:21-134` 9 维度缺项填 `gap_messages`、上下文参数不崩）、`RF-G14`（`company_wiki_original.py` 闭集合改必需子集、受信任 CWP CLI 读取免全量 PDF 重哈希）。
   - **必须保留（配反例测试）**：`RF-G15`（未确认外部效果禁盲目自动续跑）、`RF-G16`（路径 containment/幂等键载荷冲突/花费上限）、`RF-G17`（有限数/非负收入/输入哈希/严格大于 `as_of_date` 防未来泄露）、`RF-G18`（只读 `--owner-root` 禁写）。

## 三、分步施工检查点与必跑验收命令

> **严格按 4 步推进（详见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#七旧门禁测试处置铁律4-阶段分步检查点与-runtime_gate_evidencejson-机检协议)）**：**Step 1** 在 `base_sha` 写 `tests/contract/test_runtime_gate_relaxation.py` 冻结 `red_freeze.json`（覆盖 `RF-G01..G14` RED + `RF-G15..G18` KEEP GREEN）→ **Step 2** 先用 `P3-00` 扫出并清零全部隐藏环与 52 延迟导入，再按 6.4 实施 Draft/Formal 分层、UTC+14 时区与删 `RF-G01..G07` 并跑零残留 `git grep` → **Step 3** 反转旧门禁测试（附映射表）并产出 `runtime_gate_evidence.json` → **Step 4** 独立审查员冷复跑全部命令。

```powershell
# A. 运行时门禁回归 + 零残留机检（必须 0 命中）
pytest -q tests/contract/test_runtime_gate_relaxation.py
git grep -n -E "trusted review receipt SHA is required|web-capture-q3-2026|claim locator or excerpt exceeds its bound|MAX_SOURCE_EXPORT_BYTES|formal publication gates passed; draft mode requested" -- scripts/  # 必须 0 命中

# B. 开发态门禁（验证解除失明 internal_import_edges > 0）、静态链、脱敏/轮转与覆盖
python -m anti_trick_gate_spec verify-manifest --spec-dir <spec_dir> --expected-version 2.0.0
ruff check scripts tools tests
python -m compileall -q scripts tools
mypy scripts
python -m anti_trick_gate_spec scan --root . --pyproject pyproject.toml --source scripts --source tools --baseline ratchet_baseline.json --strict --no-slack --zero-rule AT-01 --zero-rule AT-06 --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14
python -m anti_trick_gate_spec ci-contract --root . --config ci_contract.json
pytest -q tests/contract/test_redaction_compliance.py tests/contract/test_rollover_durability.py tests/contract/test_anti_trick_gates.py
# 双平台 CI（Ubuntu + Windows）执行 pytest_probe 后聚合：
python -m anti_trick_gate_spec coverage --revision <HEAD> --repo-root . --platform linux --platform windows --policy test_policy.json linux_inv.json linux_exec.json win_inv.json win_exec.json
```

**硬指标**：`internal_import_edges > 0`（严禁再次为 0！）；`AT-01/06/11/13/14 == 0`；`baseline_slack == 0`；`32/32` 脱敏 0 泄露；运行时门禁 `removed=7, relaxed=7, kept=4, new_unjustified=0` 且零残留 `git grep == 0`；`R01–R05` 与 B-04 `LocalLoopbackStub`/Win 无弹窗全绿；双平台 CI 全绿。

## 四、独立审查与交接

- 独立审查员冷复跑全部命令并核验 `IR-01` ~ `IR-12`（重点核查：`handoff.md` 首报确有解除失明后的原始 52+ 延迟导入与环清单，终态 `internal_import_edges > 0` 且通过真正 DAG 解耦归零；`mode="draft"` 真正跳过正式门；`covers_until<forecast_year` 与 UTC+8 均不再误拒）。
- 在 `docs/plans/s6-p3-04-rf/review/p3-r04/` 交付 `handoff.md`、`handoff.json`、`runtime_gate_evidence.json`（含 `red_freeze.json`）与经 `review --gate-evidence` 验证为 `0` 的 `review_receipt.json`。
