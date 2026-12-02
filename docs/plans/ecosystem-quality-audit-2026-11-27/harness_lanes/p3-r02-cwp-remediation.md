# P3-R02 · company-wiki Phase 1/2 遗留治本收口（并入 `P3-02` 整卡出口）

> 整卡最终复验使用 [P3-00](p3-00-anti-trick-gate-v2.md) 冻结的 v2。CWP-G13 已合入 master 7eb09eb05，整卡可直接引用[公开入口与独审收据](../review/p3-r02/cwp-g13/handoff.json)和[五个原版失败与两个有效对照](../review/p3-r02/cwp-g13/red_freeze.json)。G03 可选 SEC 缓存误拒已发布，复用[同版独审及 CI 收据](../review/p3-r02/cwp-g03/local_review.json)。下一批联合处理 G01/G02。
> **规范基准**：全部技术与审计硬指标遵从 [p3-remediation-spec.md](../p3-remediation-spec.md)。本卡合并进入 `P3-02` 整卡收口。

## 一、工区、基线与写入边界

- **所属仓库**：`company-wiki`。ROOT 从实际发布的 master 为下一项核对隔离工区，已合入的测试收集修复见 [#32](https://github.com/zhengcb81/company-wiki/pull/32)
- **已知 Phase 3 已修（避免重复返工）**：`src/company_wiki` 已达成 `runtime_import_cycles() == ()`。
- **允许写入范围**：
  - `ratchet_baseline.json`、`test_policy.json`、`tests/contract/test_anti_trick_gates.py`、`tests/contract/test_redaction_compliance.py`、`tests/contract/test_rollover_durability.py`、B-04 真实子进程测试
  - 诊断与日志模块：`src/company_wiki/` 下的 `diagnostic_redaction.py`、`diagnostic_logging.py`、`triage_diagnostic.py`、`narrative_read_command.py`、`runtime_feedback.py`、`supervisor.py`、`worker_process.py`、`_paragraph_worker.py`、3 个未包装 console scripts（`source_contract.cli`、`announcement_cli`、`identity_cli`）与 `tools/feedback_loop/codex_cli.py`
  - `pyproject.toml`（`mypy` 分层配置）、`.github/workflows/ci.yml`、`.github/workflows/source-system.yml`、`.githooks/pre-push`
  - `docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-r02/`
- **禁止触碰（保护路径）**：
  - 严禁修改生产 `config/source_catalog.yaml`、原件目录 `companies/`、F4 正式动作库、或覆盖 [`P3-02B`](p3-02b-cwp-install-verification.md) 已验收的 11 入口洁净安装合同；严禁在 `company-wiki` 写入任何 StockWiki 投资判断语义（遵守 `AGENTS.md`）。

## 二、逐项治本施工要求

1. **零松弛基线与全源码覆盖（`RC-02` / `RC-03`）**：
   - 将 `ratchet_baseline.json` 从 P1 冻结态（**126 个 `AT-11` 松弛槽位**）升级为 `s6-static-baseline/2`，纳入 Phase 3 新增 107 文件，执行 `--no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14`；
   - 补全 `--machine-entry` 清单（由当前 `0` 个补全至全部机器协议 CLI）；`tools/feedback_loop/` 纳入 `AT-01..14` 扫描；对 `scripts/`（112 文件）按活跃入口 vs 冻结历史脚本显式分类，活跃入口纳入扫描，冻结归档文件逐条登记在受控清单且不可膨胀。
2. **修复脱敏 5/24 泄露与轮转静默吞错（`RC-06`）**：
   - 补齐 `diagnostic_redaction.py:161-170` 缺失的 5 类模式（裸 `Basic`、折行裸 `Basic`、10 字符 `sk-`、`gho_`、`Cookie:`/`Set-Cookie:` 等），100% 通过 32 向量合规套件；
   - 修复 `diagnostic_logging.py:35-44` 无差别 `except OSError: pass`：仅对暂态共享锁错误（WinError 5/32/33）做延迟轮转且保留当前事件，对永久 I/O 错按受控诊断通道告警（防无限膨胀），通过 `R01–R05`。
3. **修复异常链扁平化、静默丢日志与漏网入口（`RC-07`）**：
   - 修复 `triage_diagnostic.py:43-49,66-81`：保留第三方/自定义异常真实类名（禁止一律压平为 `"OwnerException"`）、完整 `__cause__`/`__context__` 关系与含异常边界的尾栈；
   - 将双失败告警责任收回日志写入器内部，彻底撤销生产代码中的 `warn_on_stderr=False` 并清零 `narrative_read_command.py:102`、`runtime_feedback.py:307`、`supervisor.py:265,304,325`、`worker_process.py:150,177` 忽略 `bool` 返回值导致的静默丢日志；
   - 将 `_paragraph_worker.py:84`（同时移除 `sys.path.insert`）、`tools/feedback_loop/codex_cli.py:67-79` 及 3 个 console scripts（`source_contract.cli`、`announcement_cli`、`identity_cli`）统一接入 `app/cli.py` 预导入 `cli_bootstrap`（过 `AT-14`）。
4. **收紧 `AT-12` 排除标记与补齐 `mypy`/跨仓 CI（`RC-04` / `RC-05`）**：
   - 审查 CI 当前排除的 **8 个非 `live` 标记**（118 引用 / 43 文件，重点复核翻倍的 `real_data: 35→72` 与新增的 `owner_local_checkout: 0→33`）及 157 行运行期 `pytest.skip`：将所有可离线化测试回归默认 CI，剩余受控项逐一写入 `s6-test-policy/2` `legacy_marker_caps` 并锁死上限与 `min_ci_executed_cases`；
   - 移除 `pyproject.toml` 中全局 `follow_imports = "skip"`，按包层启用真实 `mypy` 校验；
   - 修复 `.github/workflows/source-system.yml`（补 `windows-latest` 矩阵、`sparse-checkout` 补 RF `src/` 与 `pyproject.toml`、`paths:` 补 `tools/feedback_loop/**`）；移除 `ci.yml` 中钉死的过时 `filing-fetch@82c74946`。
5. **B-04 真子进程升级（`RC-08`）**：
   - 将 B-04(a) 从临时合成脚本替换为真实 CWP CLI + `LocalLoopbackStub`；补齐真实双 OS 进程并发轮转（R04）与 Windows `assert_no_new_console_windows`（新增可见窗口 `== 0`）。
6. **运行时业务门禁去除与放松（21 条 → `8 REMOVE` / `9 RELAX` / `4 KEEP`，逐行详表见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#m01-company-wikie9c3cb84d--21-条8-remove--9-relax--4-keep)）**：
   - **彻底去除 8 条 `REMOVE`**：`CWP-G01`（`table_purpose.py` + `narrative_reading.py:259-263` 硬编码词典删分部收入/毛利表与 2M 字符限）、`CWP-G02`（`narrative_reading_admission.py` 语义许可门删定性目录/MD&A/收入确认会计政策）、`CWP-G03`（`local_reconcile.py:136-249` 坏 SEC `meta.json` 置 `blocks_download=True`）、`CWP-G04`（`narrative_batch.py` frozen parser recipe 阻断续跑）、`CWP-G05`（`activation.py`/`runtime_policy.py` 手工 cohort/epoch/stale `policy_hash` 与坏快照阻断稳态）、`CWP-G06`（`narrative_pdf_page_checkpoints.py` `MAX_PAGES=16`/16 KiB 硬限）、`CWP-G07`（`narrative_contracts.py` 等闭集合 `_exact`、3 语言/2 来源类与 256 行 legacy 上限）、`CWP-G08`（`transcript_tool_contract.py`/`transcript_fmp_contract.py` 跨层严格重检）。
   - **大幅放松 9 条 `RELAX`**：`CWP-G09`（`official_discovery.py` 30/8MiB/6 URL 硬限与单 URL 超时中止全页）、`CWP-G10`（`local_read_budget.py` `max_candidates=16`、OneDrive 占位符/坏 sidecar 整目录中止与宽泛 `0x400` reparse 拒收）、`CWP-G11`（`filing_scope_qualification.py` 退市主体、`40-F`/`10-KT`/`6-K`/`8-K`、缺 iXBRL 纯 HTML 10-K）、`CWP-G12`（`official_source_flow.py` 开放市场/语言与 `GB18030` 编码探测）、`CWP-G13`（`catalog_command.py:640-654` 补齐 `--max-download-*` 配置默认值）、`CWP-G14`（`lock.py` 全局 `operation.lock` 细化到 `(company_key/source_id)`）、`CWP-G15`（`pdf_extract_v3.py` 自动归一化 `\r\n`/NFC 并放宽 `scan_confidence`）、`CWP-G16`（`docx_parser.py` 16 MiB / `isolated_ocr.py` 32 MiB 移入可配置 limits）、`CWP-G17`（`assert_no_physical_paths` 仅检存储路径键不扫正文文本）。
   - **必须保留（配反例测试）**：`CWP-G18`（花费/字节/时间/工作预算）、`CWP-G19`（ZIP 穿越/炸弹/根越界）、`CWP-G20`（单一 Owner 源 SHA 一致性与真 CIK 跨公司冲突）、`CWP-G21`（显式 `as_of_date` 防未来泄露）。

## 三、分步施工检查点与必跑验收命令

> **严格按 4 步推进（详见 [p3-runtime-gate-relaxation.md](../p3-runtime-gate-relaxation.md#七旧门禁测试处置铁律4-阶段分步检查点与-runtime_gate_evidencejson-机检协议)）**：**Step 1** 在 `base_sha` 写 `tests/contract/test_runtime_gate_relaxation.py` 冻结 `red_freeze.json`（覆盖 `CWP-G01..G17` RED + `CWP-G18..G21` KEEP GREEN）→ **Step 2** 按 5.2 链 2 Stage 1 与 6.3 实施架构改造并跑下方零残留 `git grep` → **Step 3** 按 7.1 原地反转旧门禁测试（附映射表）并产出 `runtime_gate_evidence.json` → **Step 4** 独立审查员冷复跑全部命令。

```powershell
# A. 运行时门禁回归 + 零残留机检（必须 0 命中）
pytest -q tests/contract/test_runtime_gate_relaxation.py
git grep -n -E "NO_OPERATING_TABLE_PURPOSE|BATCH_FROZEN_BINDING_INVALID|MAX_PURPOSE_CHARS|MAX_PAGES\s*=\s*16|provider_cache_identity_conflict|provider_cache_byte_binding_conflict" -- src/company_wiki/  # 必须 0 命中

# B. 开发态门禁、静态链、脱敏/轮转与配置卫生
python -m tools.anti_trick_gate_spec verify-manifest --spec-dir tools/anti_trick_gate_spec --expected-version 2.0.0
ruff check src tools/feedback_loop tests
python -m compileall -q src tools/feedback_loop
mypy src/company_wiki
python -m tools.anti_trick_gate_spec scan --root . --pyproject pyproject.toml --source src/company_wiki --source tools/feedback_loop --baseline ratchet_baseline.json --strict --no-slack --zero-rule AT-11 --zero-rule AT-13 --zero-rule AT-14
python -m tools.anti_trick_gate_spec baseline-diff --old <prev_baseline.json> --new ratchet_baseline.json
python -m tools.anti_trick_gate_spec ci-contract --root . --config ci_contract.json
pytest -q tests/contract/test_redaction_compliance.py tests/contract/test_rollover_durability.py tests/contract/test_anti_trick_gates.py
python -m tools.anti_trick_gate_spec coverage --revision <HEAD> --repo-root . --platform linux --platform windows --policy test_policy.json linux_inv.json linux_exec.json win_inv.json win_exec.json
python scripts/config_doctor.py
```

**硬指标**：`baseline_slack == 0`；`AT-11/13/14 == 0`；`32/32` 脱敏 0 泄露；`R01–R05` 全绿；运行时门禁 `removed=8, relaxed=9, kept=4, new_unjustified=0` 且零残留 `git grep == 0`；`config/source_catalog.yaml` 零改动且 `config_doctor.py` exit `0`；Windows 新增可见窗口 `== 0`。

## 四、独立审查与交接

- 独立审查员在冻结 `HEAD` 上冷复跑命令并核验 `IR-01` ~ `IR-12`（重点确认 `CWP-G01/G02` 分部收入表与收入确认会计政策 100% 保留带非阻塞标注、`triage_diagnostic` 保留自定义异常类、无 `follow_imports="skip"`、`source-system.yml` 已补双平台与 RF `src/`）。
- 在 `docs/plans/ecosystem-quality-audit-2026-11-27/review/p3-r02/` 交付 `handoff.md`、`handoff.json`、`runtime_gate_evidence.json`（含 `red_freeze.json`）与经 `review --gate-evidence` 验证为 `0` 的 `review_receipt.json`。
